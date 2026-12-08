"""(b) Data quality agent.

Profiles bronze, adds cross-field measurements computed in SQL, and asks Claude for
cleaning/validation rules: each with the observation, why it matters to the business,
an action, and a SQL expression that finds the violating rows. Every expression is run
against bronze (read-only) and its violation count is attached, so a reviewer sees
"rule + evidence" rather than a claim. Approved rules run on every load (pipeline/checks.py).

  python -m agents.dq_agent [--live]
"""
import argparse
import json
import logging

from pipeline.config import ROOT

from . import llm
from .approvals import write_proposal
from .profiling import profile_table
from .prompts import DQ_SCHEMA, DQ_SYSTEM, DQ_VERSION
from .sqlguard import check, run_readonly

log = logging.getLogger("agents.dq")
REPORTS = ROOT / "reports"

# Cross-field facts a column profile cannot show. Deliberately simple: they describe
# the data, they do not encode the cleaning decisions.
FACTS = {
    "rows": "count(*)",
    "duplicate_ticket_id_values": "count(*) - count(DISTINCT ticket_id)",
    "ticket_id_not_matching_TKT_digits": "count(*) FILTER (WHERE NOT regexp_full_match(ticket_id, 'TKT-[0-9]+'))",
    "iso_rows_resolved_before_created": """count(*) FILTER (WHERE
        try_strptime(left(resolved_at, 10), '%Y-%m-%d') < try_strptime(left(created_at, 10), '%Y-%m-%d'))""",
    "status_closed_or_resolved_but_resolved_at_empty": """count(*) FILTER (WHERE
        lower(status) IN ('closed', 'resolved') AND trim(resolved_at) = '')""",
    "status_open_like_but_resolved_at_present": """count(*) FILTER (WHERE
        lower(status) IN ('open', 'in progress', 'pending vendor', 'escalated') AND trim(resolved_at) <> '')""",
    "category_longer_than_30_chars": "count(*) FILTER (WHERE length(category) > 30)",
    "resolution_notes_claiming_duplicate": "count(*) FILTER (WHERE resolution_notes ILIKE 'duplicate of ticket%')",
    "sla_hours_values": "histogram(sla_hours)",
    "rows_with_any_test_marker": """count(*) FILTER (WHERE lower(submitted_by) IN ('test', 'admin', 'system')
        OR lower(description) IN ('test', 'asdf', 'asdfasdfasdf'))""",
}


def measure(con) -> dict:
    sql = "SELECT " + ", ".join(f"{expr} AS {name}" for name, expr in FACTS.items()) + \
          " FROM bronze.raw_tickets"
    row = con.execute(sql).fetchone()
    return dict(zip(FACTS, row))


# A rule that removes rows (quarantine) should hit a minority of them. One that would
# quarantine a third of the table or more is almost always a misread of the data (e.g. one
# date format assumed where there are 8), so it is marked suspect for the reviewer.
# Standardize / nullify / flag rules are exempt: mapping variants is meant to touch most rows.
SUSPECT_RATE = 0.30


def validate(con, rules: list[dict]) -> list[dict]:
    total = con.execute("SELECT count(*) FROM bronze.raw_tickets").fetchone()[0]
    for r in rules:
        try:
            expr = check(r["violation_sql"])
            n = run_readonly(con, f"SELECT count(*) FILTER (WHERE {expr}) FROM bronze.raw_tickets")[0][0]
            r.update(valid=True, measured_violations=n, measured_rate=round(n / total, 4),
                     suspect=r.get("action") == "quarantine" and n / total >= SUSPECT_RATE)
        except Exception as exc:
            r.update(valid=False, measured_violations=None, suspect=True, error=str(exc)[:200])
    return rules


def propose(con, run_id: str, mode: str) -> dict:
    user = {"profile": profile_table(con, "bronze.raw_tickets"), "measurements": measure(con)}
    out = llm.call_json(con, run_id, agent="dq", prompt_version=DQ_VERSION, system=DQ_SYSTEM,
                        user=json.dumps(user, ensure_ascii=False, default=str),
                        schema=DQ_SCHEMA, mode=mode, effort="high")
    rules = validate(con, out["rules"])
    write_proposal("dq", "dq_rules", risk="medium",
                   summary=f"{sum(r['valid'] for r in rules)}/{len(rules)} runnable DQ rules, "
                           f"{sum(r['suspect'] for r in rules)} suspect",
                   payload=rules, dedupe=True)
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "dq_agent_input.json").write_text(json.dumps(user, indent=2, default=str))
    lines = ["# Data quality agent output", "",
             "| rule | action | severity | violations (measured) | verdict | why it matters |",
             "|---|---|---|---|---|---|"]
    lines += [f"| {r['rule_id']} {r['title']} | {r['action']} | {r['severity']} | "
              f"{r['measured_violations'] if r['valid'] else 'SQL error'} | {_verdict(r)} | "
              f"{r['why_it_matters']} |"
              for r in rules]
    lines += ["", "## Rules in full", ""]
    for r in rules:
        lines += [f"### {r['rule_id']} {r['title']}", f"- columns: {', '.join(r['columns'])}",
                  f"- observation: {r['observation']}", f"- why it matters: {r['why_it_matters']}",
                  f"- check: `{r['violation_sql']}`", ""]
    (REPORTS / f"dq_agent__{llm.model_slug()}.md").write_text("\n".join(lines))
    return {"rules": len(rules), "valid": sum(r["valid"] for r in rules),
            "suspect": sum(r["suspect"] for r in rules)}


def _verdict(r: dict) -> str:
    if not r["valid"]:
        return "SQL error"
    return f"suspect: flags {r['measured_rate']:.0%} of rows" if r["suspect"] else "plausible"


if __name__ == "__main__":
    from pipeline.db import connect, new_run_id

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser()
    p.add_argument("--live", action="store_true")
    a = p.parse_args()
    print(json.dumps(propose(connect(), new_run_id(), "live" if a.live else "cache"), indent=2))
