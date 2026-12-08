"""Silver: typed, cleaned, deduplicated, validated tickets.

1. Load the approved reference tables (reference/*.csv) into silver.ref_*.
2. sql/silver_tickets_base.sql  -> silver.tickets_base + silver.tickets_quarantine
3. Semantic enrichment per description template (agents/classify_agent.py, cached)
4. sql/silver_tickets.sql       -> silver.tickets
5. Data-quality results for every flag -> meta.dq_results
"""
import re

from agents import classify_agent

from .config import REFERENCE_DIR, SQL_DIR
from .db import now, record_lineage, step

JUNK_BUILDINGS = {"", "???", "unknown", "test building", "null", "n/a"}


def load_reference_tables(con) -> list[str]:
    names = []
    for path in sorted(REFERENCE_DIR.glob("*.csv")):
        name = f"silver.ref_{path.stem}"
        con.execute(f"CREATE OR REPLACE TABLE {name} AS "
                    f"SELECT * FROM read_csv(?, header=true, all_varchar=true)", [str(path)])
        names.append(name)
    # Booleans/ints in the maps are typed here so the CSVs stay human-editable.
    con.execute("CREATE OR REPLACE TABLE silver.ref_status_map AS SELECT raw_value, status_std, "
                "is_closed::BOOLEAN AS is_closed FROM silver.ref_status_map")
    con.execute("CREATE OR REPLACE TABLE silver.ref_priority_map AS SELECT raw_value, priority_std, "
                "priority_rank::INTEGER AS priority_rank FROM silver.ref_priority_map")
    # Building master: the distinct real building names seen in bronze (R05).
    con.execute("""CREATE OR REPLACE TABLE silver.ref_building AS
        SELECT trim(building) AS building, count(*) AS n FROM bronze.raw_tickets
        WHERE lower(trim(building)) NOT IN ({}) GROUP BY 1 HAVING count(*) >= 5""".format(
        ", ".join(f"'{b}'" for b in JUNK_BUILDINGS)))
    names.append("silver.ref_building")
    return names


def building_pattern(con) -> str:
    names = [r[0].lower() for r in con.execute(
        "SELECT building FROM silver.ref_building ORDER BY length(building) DESC").fetchall()]
    return "|".join(re.escape(n) for n in names) or "^$"


def run_sql_file(con, name: str, **fmt) -> None:
    sql = (SQL_DIR / name).read_text()
    if fmt:
        sql = sql.format(**fmt)
    for statement in [s for s in sql.split(";\n") if s.strip()]:
        con.execute(statement)


DQ_FLAGS = {
    "dq_created_unparsed":        "R03 created_at missing or unparseable",
    "dq_resolved_unparsed":       "R03 resolved_at present but unparseable",
    "dq_resolved_before_created": "R03 resolved_at earlier than created_at (duration unusable)",
    "dq_status_date_conflict":    "R14 status and resolved_at disagree",
    "dq_cost_invalid":            "R09 cost present but not a valid non-negative amount",
    "dq_category_swapped":        "R06 category and description swapped at source",
    "dq_category_conflict":       "R15 source category disagrees with description",
}


def record_dq(con, run_id: str) -> dict:
    total = con.execute("SELECT count(*) FROM silver.tickets").fetchone()[0]
    out = {}
    for flag, desc in DQ_FLAGS.items():
        n = con.execute(f"SELECT count(*) FILTER (WHERE {flag}) FROM silver.tickets").fetchone()[0]
        con.execute("INSERT INTO meta.dq_results VALUES (?, ?, 'silver', ?, ?, ?, 'flag', ?)",
                    [run_id, flag, desc, n, total, now()])
        out[flag] = n
    for col in ["created_at", "priority", "status", "building", "category_std", "cost_usd",
                "sla_hours", "resolution_hours"]:
        n = con.execute(f"SELECT count(*) FILTER (WHERE {col} IS NULL) FROM silver.tickets").fetchone()[0]
        con.execute("INSERT INTO meta.dq_results VALUES (?, ?, 'silver', ?, ?, ?, 'null_rate', ?)",
                    [run_id, f"null:{col}", f"{col} is null", n, total, now()])
    return out


def run(con, run_id: str, agent_mode: str = "cache") -> None:
    with step(con, run_id, "silver_reference") as info:
        info["rows_out"] = len(load_reference_tables(con))

    with step(con, run_id, "silver_base") as info:
        info["rows_in"] = con.execute("SELECT count(*) FROM bronze.raw_tickets").fetchone()[0]
        run_sql_file(con, "silver_tickets_base.sql", building_pattern=building_pattern(con))
        q = con.execute("SELECT reject_reason, count(*) FROM silver.tickets_quarantine "
                        "GROUP BY 1").fetchall()
        info["details"]["quarantined"] = dict(q)
        info["details"]["superseded_versions"] = info["rows_in"] - sum(n for _, n in q) - \
            con.execute("SELECT count(*) FROM silver.tickets_base").fetchone()[0]
        info["rows_out"] = record_lineage(
            con, run_id, "silver.tickets_base", ["bronze.raw_tickets", "silver.ref_*"],
            "rules R01-R14: type, standardise, dedup latest-version-wins",
            ["sql/silver_tickets_base.sql", "pipeline/silver.py"])
        record_lineage(con, run_id, "silver.tickets_quarantine", ["bronze.raw_tickets"],
                       "rules R01, R10", ["sql/silver_tickets_base.sql"])

    with step(con, run_id, "silver_enrichment") as info:
        info["details"] = classify_agent.enrich(con, run_id, mode=agent_mode)
        info["rows_out"] = record_lineage(
            con, run_id, "silver.description_enrichment", ["silver.tickets_base"],
            f"semantic classification per description template (mode={agent_mode})",
            ["agents/classify_agent.py", "agents/prompts.py"])

    with step(con, run_id, "silver_tickets") as info:
        info["rows_in"] = con.execute("SELECT count(*) FROM silver.tickets_base").fetchone()[0]
        sql = (SQL_DIR / "silver_tickets.sql").read_text()
        con.execute(sql, {"run_id": run_id})
        info["rows_out"] = record_lineage(
            con, run_id, "silver.tickets",
            ["silver.tickets_base", "silver.description_enrichment"],
            "join enrichment, R13 duplicate confirmation, R15 category resolution, SLA met",
            ["sql/silver_tickets.sql"])
        info["details"]["dq_flags"] = record_dq(con, run_id)
