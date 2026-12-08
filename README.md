# Support tickets: medallion pipeline + AI agents

A bronze → silver → gold pipeline over `data/raw_tickets.csv` (10,280 messy facility-maintenance
tickets), plus four LLM agents that help build and run it. Each agent was evaluated on
**Claude Opus 5.5** and on a free local model (**qwen2.5:14b** via Ollama).

Both models' answers are committed (`cache/llm_cache.jsonl`), so everything runs offline with
**no API key**.

**Contents:**
[How to run](#how-to-run) ·
[Architecture](#architecture) ·
[Bronze](#bronze) ·
[Silver](#silver) ·
[Gold](#gold) ·
[Agents](#agents) ·
[Agent assessment](#agent-assessment) ·
[Prompt engineering](#prompt-engineering) ·
[Incremental loads](#incremental-loads-and-drift) ·
[Observability](#observability) ·
[At 100x](#what-changes-at-100x-scale) ·
[Tradeoffs](#tradeoffs) ·
[Requirements checklist](#requirements-checklist)

---

## How to run

```bash
./run.sh
```

It needs only Docker and runs four steps:

1. `docker compose up` runs the pipeline: bronze → silver → gold → checks.
2. The tests run (19).
3. The agent eval runs against the keyword baseline.
4. A sample of each gold table is printed.

`docker-compose up` on its own runs just the pipeline. Output goes to `warehouse/tickets.duckdb`;
open it with `duckdb warehouse/tickets.duckdb`.

| Want to… | Command |
|---|---|
| Use the local model's cached answers | `AGENT_MODEL=ollama/qwen2.5:14b docker-compose up` |
| Run with no LLM at all (rules only) | `docker-compose run --rm pipeline python -m pipeline.run --agents rules` |
| Call Claude live for anything uncached | `ANTHROPIC_API_KEY=... docker-compose run --rm pipeline python -m pipeline.run --agents live` |
| Re-run the eval live | `docker-compose run --rm pipeline python -m evals.run_evals --live` |
| See proposals waiting for approval | `docker-compose run --rm pipeline python -m agents.approvals list` |
| Run without Docker (Python 3.12, `uv`) | `make setup && make run` (see the `Makefile` for more) |
| Run the agents on a local model | `ollama pull qwen2.5:14b && make eval-local run-local agents-local` |

---

## Architecture

```mermaid
flowchart TB
    SRC[("raw CSV files<br/>data/raw_tickets.csv · data/incoming/")]
    B["<b>BRONZE</b> · bronze.raw_tickets<br/>every value as text, exactly as written<br/>+ source file, line, row hash, ingested_at, run id"]
    S["<b>SILVER</b> · silver.tickets<br/>typed, standardised, deduplicated, flagged<br/>bad rows → silver.tickets_quarantine"]
    G["<b>GOLD</b><br/>fct_tickets · sla_compliance_monthly<br/>vendor_scorecard · building_hotspots"]
    M[("<b>META</b><br/>pipeline_runs · lineage · dq_results<br/>column_tags · agent_calls")]

    SRC --> B --> S --> G

    C["<b>Classification agent</b><br/>every run, cached"] -- "category, issue type,<br/>safety flag, severity" --> S

    subgraph D["Design-time agents"]
        A1["Schema + drift"]
        A2["Data quality"]
        A4["Gold design"]
    end

    D -- "proposals/*.json" --> H{{"Human approval"}}
    H -- "reference/ · contracts/" --> S
    H -- "sql/gold/" --> G
    G -. "every step logged" .-> M
```

Agents propose; a human approves. Only the classification agent writes data on its own, and
only for fields that passed its eval gate. Everything else (schema changes, DQ rules, new
marts) becomes a JSON proposal that someone approves before any file changes.

**Design choices:**

- **Storage: DuckDB, one schema per layer** (`bronze`, `silver`, `gold`, `meta`).
  - It's one file with zero setup and real SQL (QUALIFY, regex, macros), and it is fast up to
    about 10M rows on a laptop.
  - The SQL is plain enough to move to Postgres, Databricks or Snowflake.
- **Orchestration: a 60-line Python runner** (`pipeline/run.py`).
  - Each stage is a logged step in `meta.pipeline_runs`.
  - Four stages don't justify Airflow; each step maps to one DAG task if this grows.
- **Idempotent** (tested: two runs give identical tables).
  - Bronze skips any file whose sha256 is already loaded.
  - Silver and gold are rebuilt from bronze.
  - The LLM cache makes re-runs free.

---

## Bronze

Schema-on-read with no data loss. The file is read with
`read_csv(all_varchar=true, nullstr='<<never-null>>', strict_mode=true)`, so every value lands
exactly as written in the file. An empty cell stays `''` instead of becoming NULL, so "the
source sent nothing" can't be confused with "we failed to read it".

| Lineage column | Purpose |
|---|---|
| `_source_file`, `_file_sha256` | which file, and which version of it |
| `_source_line` | line number in the CSV, so anyone can open the file and find the row |
| `_row_hash` | md5 of all source fields, for dedup tracking |
| `_ingested_at`, `_run_id` | when, and by which pipeline run |

- **Reconciled:** the bronze row count is checked against an independent count of CSV
  records. A mismatch fails the run.
- **Additive schema evolution:** a new source column is added with `ALTER TABLE ADD COLUMN`.
  Columns are never dropped or retyped.
- **Auto-tagging at landing:** each column gets sensitivity tags in `meta.column_tags`.
  For example: `submitted_by` → PII, free text → may contain PII, `cost` → financial.

---

## Silver

Silver is cleaned, typed, standardised and deduplicated:

- Bad values become NULL plus a `dq_*` flag; rows are never silently dropped.
- Each rule ID appears in the SQL next to its code, and in `meta.dq_results`.
- Value mappings live in editable CSVs in `reference/`, not in SQL.

| ID | Rule | Why |
|---|---|---|
| R01 | `ticket_id` must match `TKT-<digits>`, else quarantine (26 rows) | `N/A`, `???`, blank and `12` are not tickets |
| R02 | 15 ways of writing "no value" (`''`, `N/A`, `TBD`, `???`, `unknown`, `-`, …) → NULL | One meaning of "no value" |
| R03 | One parser for 8 timestamp formats (ISO, US slash/dash, `07-Mar-2024`, epoch); implausible dates → NULL | Dates are month-first: the first part is never > 12, the second is in 1,863 rows |
| R04 | Priority and status mapped to canonical values with rank and `is_closed` | 11 priority and 6 status spellings (`urgent!!!` → Critical) |
| R05 | Building matched to a master list built from bronze | Case, spacing and abbreviation variants |
| R06 | Category: 43 labels → 10-value taxonomy; swapped category/description fixed (49 rows) | `hvac`, `H.V.A.C`, `climate control`… |
| R07 | Description template: lower-case, building → `<bldg>`, digits → `#` | 10,250 descriptions collapse to **87 templates**, so classification is 87 decisions, not 10k |
| R08 | People and assignees mapped (`Bob` → Robert); in-house vs vendor | 30 name variants → 17 people |
| R09 | Cost: strip `$` and `,`; negatives and text → NULL (192 rows). SLA: only the contract tiers 4/8/24/48/72 h | 0, -1 and 999 are sentinels |
| R10 | Test/junk rows (`TEST`, `DELETE ME`) → quarantine (4 rows) | Not real work |
| R11 | Dedup: one row per `ticket_id`, the latest ingested version wins | A re-sent ticket is an update |
| R12 | Regex entities from the description: floor, room, asset id | Free and deterministic; no LLM needed |
| R13 | "Duplicate of #N" trusted only if N exists and has the same template (10 confirmed) | Unconfirmed claims are kept |
| R14 | Flags: resolved before created (1,866), status vs resolved_at conflict (2,227) | Kept, but excluded from duration and SLA maths |
| R15 | Category: the operator's label wins when it maps; otherwise the description's class is used; disagreements flagged (169) | The operator saw the problem |

**Reconciliation, checked every run:** bronze = silver + quarantined + superseded.
On the base file that is 10,280 = 10,250 + 30 + 0.

---

## Gold

| Table | Grain | Business question |
|---|---|---|
| `fct_tickets` | one row per real ticket (10,240) | Conformed fact for all reporting. It has no PII and no free text; those stay in silver |
| `sla_compliance_monthly` | month × category × priority | Are we meeting SLAs, and where not? It publishes the measurable denominator, so nobody reads 100% off 2 tickets |
| `vendor_scorecard` | assignee | Who closes work fast, within SLA, at what cost? Feeds contract renewals |
| `building_hotspots` | building × category | Where do repeat failures happen, and which open tickets are safety risks right now? |

**Dimensional model.** At this size a full star schema adds joins without adding value, so the
marts are wide on purpose, and `fct_tickets` is the fact table if dimensions are wanted later.
The gold agent's recommended star is in [its report](reports/gold_agent__claude-opus-5-5.md):
`dim_building`, `dim_category`, `dim_assignee`, `dim_priority`, `dim_date` and `dim_status`
around `fct_tickets`.

---

## Agents

All four agents share one client (`agents/llm.py`) that works with Anthropic or Ollama. Every call:

- returns structured output that is validated against a JSON schema;
- is cached in `cache/llm_cache.jsonl`, keyed by (prompt version, model, input);
- is logged to `meta.agent_calls` with tokens, cost, latency and cache hit.

There are three modes: `cache` (the default; never touches the network), `live`, and `rules`
(no LLM).

| Agent | Runs | Output | Safety net |
|---|---|---|---|
| **Classification** (`classify_agent.py`) | every run | category, issue type, safety flag, severity and confidence for each of 87 templates → silver columns | Per-field eval gate; confidence < 0.7 goes to a human review queue |
| **Schema + drift** (`schema_agent.py`) | first load, each new file | typed schema, a parse expression per column, DDL; a migration on drift | Validated by actually parsing the data and comparing with hand-built parsers |
| **Data quality** (`dq_agent.py`) | design time | rules with observation, business reason, SQL check and action | Every rule's SQL is executed; a quarantine rule hitting ≥ 30% of rows is marked suspect |
| **Gold design** (`gold_agent.py`) | design time | mart SQL plus a star-schema recommendation, from silver and a business brief | Must be one SELECT, must run, must have a unique grain and no PII |

Generated SQL first passes `agents/sqlguard.py`, which blocks DDL/DML and runs the SQL inside a
transaction that is always rolled back.

---

## Agent assessment

All outputs are in the repo: [`evals/results/`](evals/results/) and [`reports/`](reports/)
hold one report per agent per model, with each agent's exact input saved next to it.

**Cost:**

- Claude: **$0.85 in total for everything below, about 5 minutes.**
- qwen on this Mac's CPU: free, but about 3 tokens/s, so classification alone took about 50
  minutes.

### 1. Classification agent: worth it

**Input** (one item of a batch of 40):

```json
{"id": 12, "tickets": 191,
 "template": "emergency exit sign burnt out, <bldg> # floor east stairwell.",
 "examples": ["Emergency exit sign burnt out, Annex East 1 floor east stairwell."]}
```

**Output:**

```json
claude-opus-5-5:    {"category": "Fire & Life Safety", "issue_type": "exit_sign_out",
                     "is_safety_hazard": true,  "severity": "high",   "confidence": 0.93}
ollama/qwen2.5:14b: {"category": "Fire & Life Safety", "issue_type": "emergency_exit_sign_burnt_out",
                     "is_safety_hazard": false, "severity": "medium", "confidence": 1.0}
```

**Eval** (87 templates covering 10,250 tickets, plus 30 new held-out descriptions):

| | keyword baseline | qwen2.5:14b | Claude Opus 5.5 |
|---|---|---|---|
| category, in-sample | 0.972 | 0.983 | **1.000** |
| safety flag, in-sample | 0.818 | 0.780 | **0.905** |
| **category, held-out** | **0.433** | 0.900 | 0.900 |
| safety flag, held-out | 0.733 | 0.900 | **1.000** |
| format compliance | n/a | 100% | 100% |
| cost / time (117 items) | $0 | $0 / ~50 min | $0.18 / 52 s |
| promotion gate | | **FAIL** (safety) | **PASS** |

**Verdict: it saved me writing and maintaining a keyword rule for every phrasing.**

- **The held-out set is the evidence.** I wrote the keyword baseline *after* reading this
  data, so in-sample it scores 97%. On 30 unseen descriptions, such as "loo on 3rd flr
  blocked again", it falls to 43%, while both models stay at 90%. New wording in tomorrow's
  file needs no code change.
- **Cost stays flat.** Classifying templates rather than rows means a full run costs $0.18,
  however many tickets there are.
- **Safety is where the models differ, so the gate works per field.**
  - qwen misses real hazards (an expired extinguisher, a fire alarm) at full confidence, and
    86 of its 87 answers report confidence 1.0.
  - With qwen, the pipeline takes the model's category but keeps the keyword rules for the
    safety flag (`enrichment_source = 'llm (safety: rules)'`).
  - Claude passes the gate, so all of its fields are used.

### 2. Schema + drift agent: little gain on the first load, real value on drift

**Input:** a column profile of bronze: empty and distinct counts, top values, and value
"shapes". For example, `resolved_at` has the shape `99/99/9999 99:99 aa` 759 times
(`01/01/2025 01:57 PM`) and `99-aaa-9999 99:99` 413 times.

**Output** ([full report](reports/schema_agent__claude-opus-5-5.md)): for each column, a type,
null tokens, date formats, a DuckDB parse expression and a rationale citing the counts, plus
the DDL:

```text
resolved_at  TIMESTAMP      10 formats (%Y-%m-%dT%H:%M:%S, %m/%d/%Y %I:%M %p, %d-%b-%Y %H:%M, …)
                            agrees with the hand-built parser on 97.8% of values
cost         DECIMAL(12,2)  sentinels -1, -999      agrees 100%
sla_hours    INTEGER        sentinels 999, -1, 0    agrees 100%
```

**Verdict:**

- **First load: more trouble than it was worth.** I had already hand-built the silver types.
  Claude's proposal matched them (100% on created_at, cost and SLA), so run first it would
  have saved most of my date profiling.
- **qwen failed validation.** It invented a function signature, assumed day-first dates, and
  read a profile shape as a literal value.
- **The real value is drift.**
  - A deterministic diff against `contracts/raw_tickets.contract.json` catches a new column,
    date format or code instantly and for free.
  - The LLM only drafts the migration for a human to approve.
  - I'd keep that split: deterministic detection, LLM proposal.

### 3. Data quality agent: useful with Claude, dangerous without the guardrail

**Input:** the same bronze profile plus cross-field statistics, for example how often
resolved_at comes before created_at, or how status compares with resolved_at.

**Output** (one of 15 rules; [full report](reports/dq_agent__claude-opus-5-5.md)):

```text
DQ05  resolved_at earlier than created_at      action: flag   severity: high
      measured violations: 1,683
      why it matters: negative resolution times pull down average time-to-resolve and make
      SLA compliance look better than it is, which can hide a failing vendor.
      check: coalesce(try_strptime(resolved_at, <7 formats>)) < coalesce(try_strptime(created_at, …))
```

**Verdict:**

- **Claude: 15 rules, 0 suspect.** They cover everything I found by hand, plus one I hadn't
  written: ambiguous day/month dates (1,641 rows).
- **qwen: 15 rules, 8 suspect.**
  - It checks one date format on a column that has eight.
  - Its allow-lists, built from a few sample values, reject 71–96% of real rows.
  - Approved blindly, those rules would have quarantined most of the table.
- **The guardrail caught all 8.** It runs every rule and attaches the real violation count
  before a human sees it.

### 4. Gold design agent: a strong first draft, not the final model

**Input:** the silver schema (types, null rates, value sets) plus a plain-English brief, for
example: "The director reviews SLA compliance monthly and must explain misses to the COO…
vendor management renews contracts yearly…".

**Output** ([full report](reports/gold_agent__claude-opus-5-5.md)):

- 5 marts, each with SQL, grain, business question and caveats, all passing validation.
- A star schema around `fct_tickets`.
- An `fct_open_safety_risk_tickets` worklist that I liked.
- For comparison, qwen's 4 marts were valid but shallow: no denominators and no safety split.

**When I'd trust it and when I'd override it:**

- **Trust:** the SQL mechanics (grain, filters, denominators, caveats). They were correct, and
  validation checks them anyway.
- **Override:** what to measure. Which questions matter, and definitions such as "met SLA",
  are business decisions for the data owner.
- **Never unreviewed:** a proposal becomes a gold table only after a human approves it into
  `sql/gold/`.

### Eval harness

`evals/run_evals.py` scores the cached answers and the keyword baseline:

- **Test set:** 62 hand-labelled patterns (ticket-weighted) and 30 held-out descriptions.
- **Metrics:** accuracy, format compliance, cost and latency.
- **Records:** live runs write `evals/results/<prompt_version>__<model>.md` and append a row to
  `evals/history.csv`.
- **Promotion gate:** category ≥ 0.97 and no lower than the last promoted run; safety ≥ 0.90;
  format 100%. The script exits non-zero when the gate fails, so a prompt or model change can
  be gated in CI.

---

## Prompt engineering

All prompts and output schemas live in `agents/prompts.py`.

- **Context:**
  - a shared domain description (17 sites, how tickets flow);
  - an explanation of the exact input format (e.g. "a shape replaces digits with 9");
  - real counts and examples, not raw dumps.
- **Output constraints:**
  - a JSON schema with enums for category and severity, enforced by structured outputs;
  - "return every input id exactly once";
  - snake_case issue types with a fixed shape.
- **Decision rules in the prompt:**
  - taxonomy edge cases ("hot water not working is Plumbing, not HVAC");
  - a tight definition of a safety hazard;
  - "a part above 12 settles day vs month";
  - "if vague, give the most likely class with confidence ≤ 0.5".
- **Guardrails outside the prompt:**
  - the SQL guard, with rollback-only execution;
  - every output checked against the real data;
  - per-field eval gates;
  - human approval for anything that changes rules.
- **Versioning:** the prompt version is part of the cache key, so a changed prompt never reuses
  old answers, and the eval compares versions before one is promoted.

---

## Incremental loads and drift

```bash
make demo-drift   # copies tests/fixtures/drift_batch.csv into data/incoming/
```

The demo batch contains:

- 40 updates to open tickets (now Closed, with a new date format);
- 20 new tickets with `P1`–`P3` priorities and a "Gas Leak" category;
- a new `requester_email` column.

What happens:

1. Bronze appends the 60 rows, adds `requester_email`, and tags it as PII.
2. The drift check reports the new column, the new date shape and the unseen values. It logs
   a warning and writes a `schema_migration` proposal. Nothing breaks: unknown values become
   NULL plus a flag.
3. Silver keeps the latest version of each ticket (40 superseded), and reconciliation still
   holds.

**Late records and backfill:**

- Drop a corrected or late file into `data/incoming/`. It has a new hash, so it loads.
- Because silver keeps the latest version, nothing is double-counted.
- `make run` (`--fresh`) rebuilds everything deterministically from the raw files.

---

## Observability

| Table | What it records | Alerting |
|---|---|---|
| `meta.pipeline_runs` | every step: status, duration, rows in/out, run id | a failed step is logged and stops the run |
| `meta.lineage` | per run: target ← sources, transform, row count, hash of the code that built it | |
| `meta.dq_results` | every flag count and every column's null rate | warns if a null rate moves > 5 points from the last run, quarantine > 1%, or > 2% unclassified |
| `meta.agent_calls` | every LLM call: tokens, cost, latency, cache hit, failure | eval gate failure |

---

## What changes at 100x scale

**What doesn't change is agent cost.** Classification runs per template, not per row. A
million tickets in this domain are still a few hundred templates, so the daily LLM bill
covers only the genuinely new phrasings.

What does change:

1. **Storage and compute.** DuckDB handles 1M rows but not concurrent writers. I'd move to
   Delta or Iceberg tables on object storage with Spark or Databricks SQL; the SQL ports
   almost directly.
2. **Incremental, not rebuild.** `MERGE` only the new rows into silver on `ticket_id`, and
   rebuild only the affected gold months.
3. **Partitioning.** Bronze by ingest date and silver by created month, so a daily load
   touches one partition.
4. **LLM at volume.**
   - Send new templates through the Message Batches API (50% cheaper).
   - Send the long tail to a cheaper model first, and escalate to Opus on low confidence.
   - The eval harness proves whether the cheaper model is good enough.
5. **Orchestration.** One daily DAG (Airflow, Dagster or Databricks Jobs) with retries and
   alerts. The approval gate becomes a PR against `reference/` and `contracts/`.
6. **Data contracts.** Agree the contract with the source system and enforce it at landing:
   quarantine the file rather than only warning.
7. **Reference data.** The CSV mappings become owned tables, and the low-confidence queue
   becomes a data-stewardship workflow.

---

## Tradeoffs

- **Cache-first agents.** Runs are reproducible and re-runs are free, but answers can go
  stale. Bumping the prompt version or the model re-classifies.
- **Flag, don't guess.** A pipeline that invents a resolved date is worse than one that says
  it doesn't know.
- **Human approval for rule changes.** It's slower, but anything that changes reported numbers
  needs an owner.
- **Wide marts, no full star schema yet.** At this size, dimension tables add joins without
  adding value.

**About the data:**

- The messiness is realistic, but SLA tier, priority and vendor look randomly assigned (one
  pest-control vendor handles every category, elevators included). The marts are correct,
  but their numbers are mostly noise, and I'd say so in a report.
- Issues worth raising with the data owner:
  - 18% of tickets were resolved before they were created;
  - 2,227 statuses contradict the resolved date;
  - 49 rows have category and description swapped, which points to a broken export.

---

## Requirements checklist

| Requirement | Where |
|---|---|
| Bronze: schema-on-read, no data loss, source file, `ingested_at`, row hash | [Bronze](#bronze), `pipeline/bronze.py` |
| Silver: cleaned, deduplicated, typed, validated; rules documented | [Silver](#silver), `sql/silver_tickets_base.sql` |
| Gold: 2–3 models, justified | [Gold](#gold), `sql/gold/` |
| Clear, explained layer separation | one DuckDB schema per layer ([Architecture](#architecture)) |
| Idempotent, logged, no manual intervention | sha256 skip + rebuild, `meta.pipeline_runs`, tests |
| At least 2 agents | 4: schema + drift (a), data quality (b), classification (c), gold design (d) |
| Architecture diagram | [Architecture](#architecture) |
| Agent assessment: sample input/output and an honest verdict | [Agent assessment](#agent-assessment) |
| What changes at 100x | [At 100x](#what-changes-at-100x-scale) |
| Single command to run | `./run.sh` |
| *Good to have:* lineage | lineage columns, `meta.lineage` |
| *Good to have:* auto-tagging at landing | `meta.column_tags` |
| *Good to have:* reconciliation + dimensional model | bronze = silver + quarantine + superseded; the gold agent's star schema |
| *Good to have:* eval harness | `evals/` (gates and history) |
| *Good to have:* human approval gates | `agents/approvals.py`, `proposals/` |
| *Good to have:* incremental + backfill | [Incremental loads](#incremental-loads-and-drift) |
| *Good to have:* observability + alert thresholds | [Observability](#observability) |

## Layout

```
pipeline/   bronze.py silver.py gold.py checks.py run.py db.py config.py
sql/        silver_tickets_base.sql silver_tickets.sql gold/*.sql
agents/     llm.py prompts.py classify_agent.py schema_agent.py dq_agent.py gold_agent.py
            approvals.py sqlguard.py profiling.py
reference/  editable value mappings
contracts/  source shape contract (drift detection)
cache/      every agent answer from both models (replayed with no API key)
reports/    each agent's output and exact input, per model
proposals/  agent proposals waiting for approval
evals/      golden labels, held-out set, run_evals.py, results/
tests/      test_pipeline.py, fixtures/drift_batch.csv
```
