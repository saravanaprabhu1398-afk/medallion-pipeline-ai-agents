"""(d) Gold layer design agent.

Gives Claude the silver schema (types, null rates, low-cardinality values), the silver
data-quality facts, and a plain-English description of the users and their decisions;
gets back 3-5 gold models with SQL plus a star-schema recommendation. Each model is
checked before a human sees it: the SQL must be a single SELECT, it must run, its
declared grain must really be unique, and it must not expose PII columns.

  python -m agents.gold_agent [--live]
"""
import argparse
import json
import logging

from pipeline.config import ROOT

from . import llm
from .approvals import write_proposal
from .prompts import GOLD_BUSINESS_CONTEXT, GOLD_SCHEMA, GOLD_SYSTEM, GOLD_VERSION
from .sqlguard import check, run_readonly

log = logging.getLogger("agents.gold")
REPORTS = ROOT / "reports"
PII_COLUMNS = {"submitted_by", "description", "resolution_notes"}


def silver_summary(con) -> dict:
    total = con.execute("SELECT count(*) FROM silver.tickets").fetchone()[0]
    cols = []
    for name, typ, *_ in con.execute("DESCRIBE silver.tickets").fetchall():
        if name.startswith("_"):
            continue
        nulls, distinct = con.execute(
            f'SELECT count(*) FILTER (WHERE "{name}" IS NULL), count(DISTINCT "{name}") '
            "FROM silver.tickets").fetchone()
        col = {"name": name, "type": typ, "null_rate": round(nulls / total, 3)}
        if distinct <= 12:
            col["values"] = [r[0] for r in con.execute(
                f'SELECT DISTINCT "{name}" FROM silver.tickets ORDER BY 1').fetchall()]
        cols.append(col)
    dq = con.execute("""SELECT rule_id, description, failed_rows, total_rows FROM meta.dq_results
                        WHERE layer = 'silver' AND run_id = (SELECT max(run_id) FROM meta.dq_results)
                        ORDER BY rule_id""").fetchall()
    return {"table": "silver.tickets", "rows": total, "columns": cols,
            "dq_facts": [{"check": d, "rows_affected": f, "of": t} for _, d, f, t in dq]}


def validate(con, models: list[dict]) -> list[dict]:
    for m in models:
        try:
            sql = check(m["sql"], select=True)
            cols = [r[0] for r in run_readonly(con, f"DESCRIBE ({sql})")]
            leaked = sorted(PII_COLUMNS & set(cols))
            missing = [g for g in m["grain"] if g not in cols]
            rows = run_readonly(con, f"SELECT count(*) FROM ({sql})")[0][0]
            dupes = None if missing else run_readonly(con, (
                f"SELECT count(*) - count(DISTINCT ({', '.join(m['grain'])})) FROM ({sql})"))[0][0]
            m.update(valid=not leaked and not missing and dupes == 0, rows=rows,
                     grain_duplicates=dupes, missing_grain_columns=missing, pii_columns=leaked)
        except Exception as exc:
            m.update(valid=False, error=str(exc)[:200])
    return models


def propose(con, run_id: str, mode: str) -> dict:
    user = {"silver": silver_summary(con), "business_context": GOLD_BUSINESS_CONTEXT}
    out = llm.call_json(con, run_id, agent="gold", prompt_version=GOLD_VERSION,
                        system=GOLD_SYSTEM, user=json.dumps(user, ensure_ascii=False, default=str),
                        schema=GOLD_SCHEMA, mode=mode, effort="high")
    models = validate(con, out["models"])
    write_proposal("gold", "gold_model", risk="medium",
                   summary=f"{sum(m['valid'] for m in models)}/{len(models)} gold models passed checks",
                   payload=[m for m in models if m["valid"]],
                   evidence={"all_models": models, "star_schema": out["star_schema"]}, dedupe=True)
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "gold_agent_input.json").write_text(json.dumps(user, indent=2, default=str))
    lines = ["# Gold design agent output", "",
             "| model | role | grain | rows | checks | business question |", "|---|---|---|---|---|---|"]
    for m in models:
        status = "pass" if m["valid"] else (m.get("error") or
                 f"grain dupes={m.get('grain_duplicates')} pii={m.get('pii_columns')}")
        lines.append(f"| {m['name']} | {m['dimensional_role']} | {', '.join(m['grain'])} | "
                     f"{m.get('rows')} | {status} | {m['business_question']} |")
    s = out["star_schema"]
    lines += ["", "## Star schema recommendation", "", f"Fact: **{s['fact']}**", ""]
    lines += [f"- {d['name']}: {', '.join(d['columns'])} (conformed with: {d['conformed_with']})"
              for d in s["dimensions"]]
    lines += ["", s["notes"], "", "## SQL", ""]
    for m in models:
        lines += [f"### {m['name']}", f"_Caveats: {m['caveats']}_", "", "```sql", m["sql"], "```", ""]
    (REPORTS / f"gold_agent__{llm.model_slug()}.md").write_text("\n".join(lines))
    return {"models": len(models), "valid": sum(m["valid"] for m in models)}


if __name__ == "__main__":
    from pipeline.db import connect, new_run_id

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser()
    p.add_argument("--live", action="store_true")
    a = p.parse_args()
    print(json.dumps(propose(connect(), new_run_id(), "live" if a.live else "cache"), indent=2))
