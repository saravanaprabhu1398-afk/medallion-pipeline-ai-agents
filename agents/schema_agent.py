"""(a) Schema inference & drift agent.

propose   Profile bronze, ask Claude for a typed silver schema (types, null tokens,
          date formats, sentinels, a DuckDB expression per column, DDL). Every
          expression is executed against bronze and, where a hand-built silver column
          exists, compared value by value with it. Result: a pending proposal.
snapshot  Save the approved shape contract of bronze (contracts/raw_tickets.contract.json).
drift     Compare a new file with the contract: new/missing columns, unseen value
          shapes, unseen categorical values. Detection is deterministic and free and
          runs on every incoming file (pipeline/bronze.py); Claude is only asked for a
          migration when drift is found and --live is given.

  python -m agents.schema_agent propose [--live]
  python -m agents.schema_agent snapshot
  python -m agents.schema_agent drift data/incoming/<file>.csv [--live]
"""
import argparse
import json
import logging

from pipeline.config import CONTRACTS_DIR, ROOT

from . import llm
from .approvals import write_proposal
from .profiling import profile_table
from .prompts import (DRIFT_SCHEMA, DRIFT_SYSTEM, DRIFT_VERSION, SCHEMA_SCHEMA, SCHEMA_SYSTEM,
                      SCHEMA_VERSION)
from .sqlguard import check, run_readonly

log = logging.getLogger("agents.schema")
CONTRACT = CONTRACTS_DIR / "raw_tickets.contract.json"
REPORTS = ROOT / "reports"
# Hand-built silver columns the agent's typed columns can be checked against.
HAND_BUILT = {"created_at": "created_at", "resolved_at": "resolved_at",
              "cost": "cost_usd", "sla_hours": "sla_hours"}


def _q(c):
    return '"' + c + '"'


# --- propose --------------------------------------------------------------------------
def validate(con, proposal: dict) -> list[dict]:
    results = []
    for col in proposal["columns"]:
        src, expr = col["source_column"], col["expression"]
        r = {"column": src, "type": col["target_type"]}
        try:
            check(expr)
            # parse rate = typed values among non-empty raw values (empties don't count either way)
            filled, typed = run_readonly(con, f"""
                SELECT count(*) FILTER (WHERE trim({_q(src)}) <> ''),
                       count(*) FILTER (WHERE trim({_q(src)}) <> '' AND ({expr}) IS NOT NULL)
                FROM bronze.raw_tickets""")[0]
            r.update(non_empty_raw=filled, typed_non_null=typed,
                     parse_rate=round(typed / filled, 4) if filled else None)
            if src in HAND_BUILT:
                same, total = run_readonly(con, f"""
                    SELECT count(*) FILTER (WHERE x.v::VARCHAR IS NOT DISTINCT FROM
                                                  s.{HAND_BUILT[src]}::VARCHAR), count(*)
                    FROM (SELECT _source_file, _source_line, ({expr}) AS v
                          FROM bronze.raw_tickets) x      -- expression sees bronze columns only
                    JOIN silver.tickets_base s
                      ON s._source_file = x._source_file AND s._source_line = x._source_line""")[0]
                r["agrees_with_hand_built"] = round(same / total, 4)
            r["status"] = "ok"
        except Exception as exc:
            r.update(status="error", error=str(exc)[:200])
        results.append(r)
    return results


def propose(con, run_id: str, mode: str) -> dict:
    profile = profile_table(con, "bronze.raw_tickets")
    out = llm.call_json(con, run_id, agent="schema", prompt_version=SCHEMA_VERSION,
                        system=SCHEMA_SYSTEM, user=json.dumps(profile, ensure_ascii=False),
                        schema=SCHEMA_SCHEMA, mode=mode, effort="high")
    evidence = validate(con, out)
    write_proposal("schema", "silver_schema", risk="high",
                   summary=f"typed silver schema for {len(out['columns'])} columns",
                   payload=out, evidence=evidence, dedupe=True)
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "schema_agent_input.json").write_text(json.dumps(profile, indent=2))
    lines = ["# Schema agent output", "",
             "| column | type | formats / sentinels | parse rate | agrees with hand-built | status |",
             "|---|---|---|---|---|---|"]
    by_col = {e["column"]: e for e in evidence}
    for c in out["columns"]:
        e = by_col[c["source_column"]]
        fs = ", ".join(c["formats"] + [f"sentinel {s}" for s in c["sentinels"]])
        lines.append(f"| {c['source_column']} | {c['target_type']} | {fs} | {e.get('parse_rate')} "
                     f"| {e.get('agrees_with_hand_built', '')} | {e['status']} |")
    lines += ["", "## Rationale", ""] + [f"- **{c['source_column']}**: {c['rationale']}"
                                         for c in out["columns"]]
    lines += ["", "## DDL", "", "```sql", out["ddl"], "```"]
    (REPORTS / f"schema_agent__{llm.model_slug()}.md").write_text("\n".join(lines))
    return {"columns": len(out["columns"]), "evidence": evidence}


# --- contract and drift ------------------------------------------------------------------
def shape_contract(con, table: str) -> dict:
    """Known value shapes (digits->9, letters->a) per structured column, and the known
    values of low-cardinality columns. Free-text columns are skipped."""
    total = con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    cols = [r[0] for r in con.execute(f"DESCRIBE {table}").fetchall() if not r[0].startswith("_")]
    contract = {"columns": {}, "rows": total}
    for c in cols:
        shapes = con.execute(f"""
            SELECT regexp_replace(regexp_replace({_q(c)}, '[0-9]', '9', 'g'), '[A-Za-z]', 'a', 'g') s
            FROM {table} GROUP BY 1 HAVING count(*) >= 2""").fetchall()
        if len(shapes) > 50:            # free text: shapes carry no format information
            contract["columns"][c] = {"kind": "free_text"}
            continue
        entry = {"kind": "structured", "shapes": sorted(s for (s,) in shapes)}
        distinct = con.execute(f"SELECT count(DISTINCT {_q(c)}) FROM {table}").fetchone()[0]
        if distinct <= 150:
            entry["values"] = sorted(r[0] for r in con.execute(
                f"SELECT DISTINCT {_q(c)} FROM {table}").fetchall())
        contract["columns"][c] = entry
    return contract


def snapshot(con) -> None:
    CONTRACTS_DIR.mkdir(exist_ok=True)
    CONTRACT.write_text(json.dumps(shape_contract(con, "bronze.raw_tickets"), indent=1))


def drift_report(con, table: str, contract: dict) -> dict:
    total = con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    cols = [r[0] for r in con.execute(f"DESCRIBE {table}").fetchall() if not r[0].startswith("_")]
    known = contract["columns"]
    min_n = max(2, int(0.005 * total))
    report = {"rows": total, "new_columns": [c for c in cols if c not in known],
              "missing_columns": [c for c in known if c not in cols],
              "new_shapes": {}, "new_values": {}}
    for c in cols:
        spec = known.get(c)
        if not spec or spec["kind"] != "structured":
            continue
        rows = con.execute(f"""
            SELECT regexp_replace(regexp_replace({_q(c)}, '[0-9]', '9', 'g'), '[A-Za-z]', 'a', 'g') s,
                   count(*) n, any_value({_q(c)})
            FROM {table} GROUP BY 1 HAVING count(*) >= ?""", [min_n]).fetchall()
        new = [[s, n, ex] for s, n, ex in rows if s not in set(spec["shapes"])]
        if new:
            report["new_shapes"][c] = new
        if "values" in spec:
            vals = con.execute(f"SELECT {_q(c)}, count(*) FROM {table} GROUP BY 1 "
                               "HAVING count(*) >= ?", [min_n]).fetchall()
            unseen = [[v, n] for v, n in vals if v not in set(spec["values"])]
            if unseen:
                report["new_values"][c] = unseen
    report["has_drift"] = any([report["new_columns"], report["missing_columns"],
                               report["new_shapes"], report["new_values"]])
    return report


def check_incoming(con, table: str, source_name: str) -> dict | None:
    """Called by bronze for every new file. Free: no LLM. Drift -> pending proposal."""
    if not CONTRACT.exists():
        return None
    report = drift_report(con, table, json.loads(CONTRACT.read_text()))
    if report["has_drift"]:
        log.warning("schema drift in %s: new columns %s, new shapes in %s, new values in %s",
                    source_name, report["new_columns"], list(report["new_shapes"]),
                    list(report["new_values"]))
        write_proposal("schema", "schema_migration", risk="high",
                       summary=f"drift in {source_name}: run `python -m agents.schema_agent "
                               f"drift data/incoming/{source_name} --live` for a migration",
                       payload={"source": source_name, "drift": report, "migration": None},
                       dedupe=True)
    return report


def propose_migration(con, run_id: str, path: str, mode: str) -> dict:
    con.execute("CREATE OR REPLACE TEMP TABLE _drift AS SELECT * FROM read_csv(?, "
                "all_varchar=true, header=true, nullstr='<<never-null>>')", [path])
    contract = json.loads(CONTRACT.read_text())
    report = drift_report(con, "_drift", contract)
    if not report["has_drift"]:
        return {"drift": report}
    user = json.dumps({"contract": contract, "drift_report": report}, ensure_ascii=False)
    out = llm.call_json(con, run_id, agent="schema_drift", prompt_version=DRIFT_VERSION,
                        system=DRIFT_SYSTEM, user=user, schema=DRIFT_SCHEMA, mode=mode,
                        effort="high")
    write_proposal("schema", "schema_migration", risk="high",
                   summary=f"migration for drift in {path}: {out['summary'][:80]}",
                   payload={"source": path, "drift": report, "migration": out})
    return {"drift": report, "migration": out}


if __name__ == "__main__":
    from pipeline.db import connect, new_run_id

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["propose", "snapshot", "drift"])
    p.add_argument("path", nargs="?")
    p.add_argument("--live", action="store_true")
    a = p.parse_args()
    con, run_id, mode = connect(), new_run_id(), "live" if a.live else "cache"
    if a.command == "propose":
        print(json.dumps(propose(con, run_id, mode), indent=2))
    elif a.command == "snapshot":
        snapshot(con)
        print(f"wrote {CONTRACT}")
    else:
        print(json.dumps(propose_migration(con, run_id, a.path, mode), indent=2, default=str))
