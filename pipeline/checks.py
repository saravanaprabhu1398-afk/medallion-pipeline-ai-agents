"""Post-run checks: reconciliation, thresholds, approved DQ rules, agent spend.

A breach is logged as WARNING and stored in meta.pipeline_runs; reconciliation
failures raise. Point an alert at meta.pipeline_runs where step='checks'.
"""
import json

from .config import CONTRACTS_DIR, THRESHOLDS
from .db import log, now, step


def _scalar(con, sql, params=None):
    return con.execute(sql, params or []).fetchone()[0]


def run(con, run_id: str) -> list[str]:
    warnings = []
    with step(con, run_id, "checks") as info:
        bronze = _scalar(con, "SELECT count(*) FROM bronze.raw_tickets")
        quarantined = _scalar(con, "SELECT count(*) FROM silver.tickets_quarantine")
        silver = _scalar(con, "SELECT count(*) FROM silver.tickets")
        versions = _scalar(con, "SELECT count(*) - count(DISTINCT trim(ticket_id)) FROM "
                                "bronze.raw_tickets b ANTI JOIN silver.tickets_quarantine q "
                                "USING (_source_file, _source_line)")
        # Reconciliation: every bronze row is in silver, in quarantine, or an older version.
        if bronze != silver + quarantined + versions:
            raise RuntimeError(f"reconciliation failed: bronze={bronze} silver={silver} "
                               f"quarantined={quarantined} superseded={versions}")

        q_rate = quarantined / bronze
        if q_rate > THRESHOLDS["quarantine_rate_max"]:
            warnings.append(f"quarantine rate {q_rate:.2%} > {THRESHOLDS['quarantine_rate_max']:.0%}")

        unclassified = _scalar(con, "SELECT avg((category_std IS NULL)::INT) FROM silver.tickets")
        if unclassified > THRESHOLDS["unclassified_rate_max"]:
            warnings.append(f"unclassified rate {unclassified:.2%} > "
                            f"{THRESHOLDS['unclassified_rate_max']:.0%}")

        # Null-rate drift against the previous run.
        prev = con.execute("""
            SELECT rule_id, failed_rows / total_rows FROM meta.dq_results
            WHERE action = 'null_rate' AND run_id = (
                SELECT max(run_id) FROM meta.dq_results WHERE run_id < ? AND action = 'null_rate')
        """, [run_id]).fetchall()
        cur = dict(con.execute("SELECT rule_id, failed_rows / total_rows FROM meta.dq_results "
                               "WHERE action = 'null_rate' AND run_id = ?", [run_id]).fetchall())
        for rule_id, before in prev:
            delta = cur.get(rule_id, before) - before
            if abs(delta) > THRESHOLDS["null_rate_delta_max"]:
                warnings.append(f"{rule_id} moved {delta:+.1%} since the previous run")

        # Approved agent-proposed DQ rules run on every load, against bronze.
        rules_path = CONTRACTS_DIR / "dq_rules.json"
        for r in json.loads(rules_path.read_text()) if rules_path.exists() else []:
            try:
                n = _scalar(con, f"SELECT count(*) FILTER (WHERE {r['violation_sql']}) "
                                 "FROM bronze.raw_tickets")
            except Exception as exc:
                warnings.append(f"{r['rule_id']} failed to run: {exc}")
                continue
            con.execute("INSERT INTO meta.dq_results VALUES (?, ?, 'bronze', ?, ?, ?, ?, ?)",
                        [run_id, r["rule_id"], r["title"], n, bronze, r["action"], now()])

        spend = con.execute("SELECT coalesce(sum(cost_usd), 0), count(*) FILTER (WHERE status <> 'ok'), "
                            "count(*), count(*) FILTER (WHERE cache_hit) FROM meta.agent_calls "
                            "WHERE run_id = ?", [run_id]).fetchone()
        info["details"] = {"bronze": bronze, "silver": silver, "quarantined": quarantined,
                           "superseded_versions": versions,
                           "agent_cost_usd": round(spend[0], 4), "agent_failures": spend[1],
                           "agent_calls": spend[2], "agent_cache_hits": spend[3],
                           "warnings": warnings}
        info["rows_in"], info["rows_out"] = bronze, silver
    for w in warnings:
        log.warning("CHECK: %s", w)
    return warnings
