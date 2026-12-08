"""Every prompt and output schema the agents use, in one place.

Bump a *_VERSION whenever its prompt or schema changes: the version is part of the
cache key, so old answers are never reused for a new prompt, and the eval harness
compares versions before one is promoted.
"""

CATEGORIES = [
    "HVAC", "Electrical", "Plumbing", "Elevator", "Fire & Life Safety",
    "Security & Access", "IT & Network", "Pest Control", "Cleaning & Janitorial",
    "General Maintenance",
]
SEVERITIES = ["low", "medium", "high", "critical"]

DOMAIN = """\
The data are facility-maintenance support tickets for a company with 17 sites
(HQ floors, towers, annexes, warehouses, a data center, remote sites, a parking garage).
Staff raise tickets; in-house crews or vendors fix them. Each ticket has a free-text
description, an operator-chosen category, a priority, a status, timestamps, an assignee,
a cost and an SLA in hours. The source is a manual export with many data-entry problems."""

# --------------------------------------------------------------------------------------
# (c) Semantic classification
# --------------------------------------------------------------------------------------
CLASSIFY_VERSION = "classify-v1"

CLASSIFY_SYSTEM = f"""\
You classify facility-maintenance tickets for a corporate real-estate team.

<domain>
{DOMAIN}
</domain>

<input>
A JSON list of description templates. In a template, numbers were replaced with "#"
and building names with "<bldg>", so one template stands for many tickets. Each item
has an id, the number of tickets that use it, and up to two original descriptions.
</input>

<taxonomy>
Use exactly one of these categories:
- HVAC: heating, cooling, A/C units, thermostats, humidity, ventilation. A/C units
  leaking condensate are HVAC.
- Electrical: power outlets, breakers, lighting, wiring, sparking, extra outlets.
- Plumbing: water supply and drainage: leaks, burst pipes, hot water, toilets, faucets,
  drains. "Hot water not working" is Plumbing, not HVAC.
- Elevator: elevators, lifts, escalators, including their inspection certificates.
- Fire & Life Safety: fire alarms, smoke detectors, sprinklers, extinguishers,
  emergency exit signs.
- Security & Access: badge readers, access cards, door locks that fail to secure,
  cameras, tailgating.
- IT & Network: Wi-Fi, wired network jacks, internet speed, VPN, printers on the network.
- Pest Control: insects, rodents, birds, wasp nests, droppings.
- Cleaning & Janitorial: restroom servicing, spills, trash, stains, deep cleaning.
- General Maintenance: building fabric and furniture: doors and handles, windows,
  ceilings, carpets, paint, potholes, furniture requests.
</taxonomy>

<fields>
- category: one taxonomy value.
- issue_type: a 2-4 word snake_case label of the failure, shaped <asset>_<problem>
  (e.g. elevator_stuck, pipe_burst, badge_reader_down). Use the same label for the same
  failure across items; never put a room, floor, or building in it.
- is_safety_hazard: true only if the condition as written can injure people or start a
  fire or flood now (sparking outlet, burst pipe, trip hazard, fire alarm). Comfort,
  cosmetic, and connectivity problems are false.
- severity: how bad the described condition is, judged from the text only and ignoring
  any priority the requester chose. critical = life safety or business-critical systems
  down; high = a core service is unusable for many people or damage is spreading;
  medium = a single user or room is affected; low = cosmetic or a request.
- confidence: 0.0-1.0, your probability that the category is right.
</fields>

<rules>
- Classify only from the text given. Do not invent details.
- When the text is too vague to be sure (for example a single word like "cold"), still
  give the most likely category and set confidence to 0.5 or lower.
- Return every input id exactly once, and nothing else.
</rules>"""

CLASSIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "category": {"type": "string", "enum": CATEGORIES},
                    "issue_type": {"type": "string"},
                    "is_safety_hazard": {"type": "boolean"},
                    "severity": {"type": "string", "enum": SEVERITIES},
                    "confidence": {"type": "number"},
                },
                "required": ["id", "category", "issue_type", "is_safety_hazard",
                             "severity", "confidence"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["items"],
    "additionalProperties": False,
}

# --------------------------------------------------------------------------------------
# (a) Schema inference & drift
# --------------------------------------------------------------------------------------
SCHEMA_VERSION = "schema-v1"

SCHEMA_SYSTEM = f"""\
You are a senior data engineer designing the typed silver table for a raw bronze table.
The warehouse is DuckDB; write DuckDB SQL.

<domain>
{DOMAIN}
</domain>

<input>
A column profile of the bronze table: every column is VARCHAR. For each column you get
the row count, empty count, distinct count, the most frequent values, and "shapes": the
values with every digit replaced by 9 and every letter by a, with counts and an example.
Shapes are the evidence for formats; counts tell you how much each format matters.
</input>

<task>
Propose one silver column per bronze column (rename to snake_case if needed):
- target_type: a DuckDB type (TIMESTAMP, DATE, INTEGER, DECIMAL(12,2), BOOLEAN, VARCHAR).
- null_tokens: the literal values that mean "no value" in this column.
- formats: for timestamps, the strptime format strings needed, most common first.
  Decide day-first vs month-first from the evidence (a part above 12 settles it) and
  say which evidence you used. A 10-digit number is a Unix epoch in seconds.
- expression: a DuckDB SQL expression that turns the raw column into the typed value,
  using only the raw column name, try_cast / try_strptime / regexp functions, and CASE.
  It must return NULL (never fail) for bad values. Do not reference other tables.
- sentinels: numeric values that are placeholders rather than data (for example -1 or 999).
- sensitivity: public, internal, or confidential (people's names are confidential).
- rationale: one or two sentences citing the profile numbers you relied on.
Finally give ddl: CREATE TABLE silver.tickets_typed (...) for the proposed columns.
</task>

<rules>
- Base every decision on the profile. Do not assume a format you cannot see.
- Prefer keeping a value as VARCHAR over a cast that would silently lose data.
- Never write DELETE, UPDATE, DROP, INSERT, or more than one statement.
</rules>"""

SCHEMA_SCHEMA = {
    "type": "object",
    "properties": {
        "columns": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "source_column": {"type": "string"},
                    "target_column": {"type": "string"},
                    "target_type": {"type": "string"},
                    "null_tokens": {"type": "array", "items": {"type": "string"}},
                    "formats": {"type": "array", "items": {"type": "string"}},
                    "sentinels": {"type": "array", "items": {"type": "string"}},
                    "expression": {"type": "string"},
                    "sensitivity": {"type": "string",
                                    "enum": ["public", "internal", "confidential"]},
                    "rationale": {"type": "string"},
                },
                "required": ["source_column", "target_column", "target_type", "null_tokens",
                             "formats", "sentinels", "expression", "sensitivity", "rationale"],
                "additionalProperties": False,
            },
        },
        "ddl": {"type": "string"},
    },
    "required": ["columns", "ddl"],
    "additionalProperties": False,
}

DRIFT_VERSION = "drift-v1"
DRIFT_SYSTEM = SCHEMA_SYSTEM + """

<drift_task>
Instead of a full schema, you get the approved contract (columns and their known value
shapes) and a drift report for a new batch: new columns, missing columns, and shapes
that were not seen before, with counts and examples. Propose the minimal migration:
new or changed column expressions, and the ALTER TABLE statements. Mark each change
"additive" (safe to apply) or "breaking" (needs a human). For every change, say what
happens to existing rows.
</drift_task>"""

DRIFT_SCHEMA = {
    "type": "object",
    "properties": {
        "changes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "column": {"type": "string"},
                    "change": {"type": "string"},
                    "expression": {"type": "string"},
                    "migration_sql": {"type": "string"},
                    "risk": {"type": "string", "enum": ["additive", "breaking"]},
                    "effect_on_existing_rows": {"type": "string"},
                },
                "required": ["column", "change", "expression", "migration_sql", "risk",
                             "effect_on_existing_rows"],
                "additionalProperties": False,
            },
        },
        "summary": {"type": "string"},
    },
    "required": ["changes", "summary"],
    "additionalProperties": False,
}

# --------------------------------------------------------------------------------------
# (b) Data quality
# --------------------------------------------------------------------------------------
DQ_VERSION = "dq-v1"

DQ_SYSTEM = f"""\
You are a data-quality lead reviewing a raw table before it is cleaned. You write rules
that an engineer can run, and you explain why each one matters to the business.

<domain>
{DOMAIN}
</domain>

<input>
1. A column profile of bronze.raw_tickets (all VARCHAR): counts, top values, shapes
   (digits -> 9, letters -> a) with examples.
2. Cross-field measurements already computed with SQL (for example, how many rows have
   resolved_at before created_at). Treat these numbers as facts.
</input>

<task>
Propose up to 15 rules, most important first. For each rule:
- rule_id: DQ01, DQ02, ...
- title: a short name.
- columns: the columns involved.
- observation: what the profile shows, with the numbers.
- why_it_matters: the concrete business consequence if this is not handled (which
  report or decision goes wrong, and how). One or two sentences.
- action: quarantine (row is not a real ticket), nullify (value is unusable but the row
  is real), standardize (map variants to one value), flag (keep, but mark it), or
  derive (compute a new field).
- severity: high, medium, or low, by business impact.
- violation_sql: a DuckDB boolean expression over the raw columns of bronze.raw_tickets
  that is TRUE for rows that break the rule. Only the expression: no SELECT, no
  semicolon. Values are VARCHAR, so use try_cast / try_strptime / regexp_matches /
  lower / trim. It will be run as: SELECT count(*) FILTER (WHERE <expr>) FROM bronze.raw_tickets.
</task>

<rules>
- Ground every rule in the profile or the measurements; do not invent problems.
- Prefer rules that change a decision over cosmetic ones.
- Do not propose deleting data. Bronze is never changed; actions apply in silver.
</rules>"""

DQ_SCHEMA = {
    "type": "object",
    "properties": {
        "rules": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "rule_id": {"type": "string"},
                    "title": {"type": "string"},
                    "columns": {"type": "array", "items": {"type": "string"}},
                    "observation": {"type": "string"},
                    "why_it_matters": {"type": "string"},
                    "action": {"type": "string", "enum": ["quarantine", "nullify",
                                                          "standardize", "flag", "derive"]},
                    "severity": {"type": "string", "enum": ["high", "medium", "low"]},
                    "violation_sql": {"type": "string"},
                },
                "required": ["rule_id", "title", "columns", "observation", "why_it_matters",
                             "action", "severity", "violation_sql"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["rules"],
    "additionalProperties": False,
}

# --------------------------------------------------------------------------------------
# (d) Gold layer design
# --------------------------------------------------------------------------------------
GOLD_VERSION = "gold-v1"

GOLD_SYSTEM = f"""\
You are an analytics engineer designing the gold layer of a warehouse. The warehouse is
DuckDB; write DuckDB SQL.

<domain>
{DOMAIN}
</domain>

<input>
1. The silver table schema: columns, types, null rates and, for low-cardinality columns,
   the distinct values.
2. Data-quality facts about silver (for example, how many durations are unusable).
3. A plain-English description of who will use the gold layer and what they decide.
</input>

<task>
Propose 3 to 5 gold models, most valuable first. For each:
- name: snake_case table name (it will be created as gold.<name>).
- business_question: the decision it supports, and who makes it.
- grain: the columns that uniquely identify a row.
- sql: one SELECT statement over silver.tickets only (no CREATE, no semicolon).
  Exclude rows where is_confirmed_duplicate is true. Publish denominators next to every
  rate (for example sla_measurable_tickets next to sla_met_pct).
- caveats: how the data-quality facts limit the model, in one or two sentences.
- dimensional_role: fact, dimension, or aggregate.
Then recommend a star schema: the fact table and its conformed dimensions, and say
which dimension columns would be shared across facts.
</task>

<rules>
- Use only columns that exist in the schema you were given.
- Do not expose submitted_by or free-text columns in gold; they are PII-bearing.
- Prefer a few models that answer real questions over many thin ones.
</rules>"""

GOLD_SCHEMA = {
    "type": "object",
    "properties": {
        "models": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "business_question": {"type": "string"},
                    "grain": {"type": "array", "items": {"type": "string"}},
                    "sql": {"type": "string"},
                    "caveats": {"type": "string"},
                    "dimensional_role": {"type": "string",
                                         "enum": ["fact", "dimension", "aggregate"]},
                },
                "required": ["name", "business_question", "grain", "sql", "caveats",
                             "dimensional_role"],
                "additionalProperties": False,
            },
        },
        "star_schema": {
            "type": "object",
            "properties": {
                "fact": {"type": "string"},
                "dimensions": {"type": "array", "items": {
                    "type": "object",
                    "properties": {"name": {"type": "string"},
                                   "columns": {"type": "array", "items": {"type": "string"}},
                                   "conformed_with": {"type": "string"}},
                    "required": ["name", "columns", "conformed_with"],
                    "additionalProperties": False}},
                "notes": {"type": "string"},
            },
            "required": ["fact", "dimensions", "notes"],
            "additionalProperties": False,
        },
    },
    "required": ["models", "star_schema"],
    "additionalProperties": False,
}

GOLD_BUSINESS_CONTEXT = """\
Users: the facilities director, site managers and the vendor-management team.
- The director reviews SLA compliance monthly and must explain misses to the COO.
- Site managers want to know which buildings and systems generate the most work and
  which open tickets are safety risks right now.
- Vendor management renews contracts yearly and compares vendors and in-house crews on
  speed, SLA, escalations and cost.
- Finance wants maintenance cost by building and category for next year's budget."""
