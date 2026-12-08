"""End-to-end and unit tests. No network: agents run in 'rules' or 'cache' mode."""
import shutil
from pathlib import Path

import pytest

import agents.approvals as approvals
import pipeline.bronze as bronze
from agents import classify_agent, llm
from agents.sqlguard import check
from pipeline import checks, gold, silver
from pipeline.db import connect, new_run_id

FIXTURES = Path(__file__).parent / "fixtures"


def run_all(con, mode="rules"):
    run_id = new_run_id()
    bronze.run(con, run_id)
    silver.run(con, run_id, agent_mode=mode)
    gold.run(con, run_id)
    return checks.run(con, run_id)


@pytest.fixture()
def con(tmp_path, monkeypatch):
    (tmp_path / "incoming").mkdir()
    monkeypatch.setattr(bronze, "DATA_DIR", tmp_path)            # incoming files live here
    monkeypatch.setattr(approvals, "PROPOSALS_DIR", tmp_path / "proposals")
    monkeypatch.setattr(llm, "CACHE_PATH", tmp_path / "llm_cache.jsonl")   # empty cache
    monkeypatch.setattr(llm, "_cache", None)
    c = connect(tmp_path / "test.duckdb")
    yield c
    c.close()


def test_bronze_is_lossless_and_idempotent(con):
    run_all(con)
    run_all(con)  # second run must not duplicate anything
    assert con.execute("SELECT count(*) FROM bronze.raw_tickets").fetchone()[0] == 10280
    assert con.execute("SELECT count(DISTINCT _row_hash) FROM bronze.raw_tickets").fetchone()[0] == 10280
    # empty strings are preserved as empty strings, not turned into NULL
    assert con.execute("SELECT count(*) FROM bronze.raw_tickets WHERE priority = ''").fetchone()[0] == 1080


def test_silver_reconciles_and_cleans(con):
    run_all(con)
    q = dict(con.execute("SELECT reject_reason, count(*) FROM silver.tickets_quarantine GROUP BY 1").fetchall())
    assert sum(q.values()) == 30
    s = con.execute("""SELECT count(*), count(DISTINCT ticket_id),
                              count(*) FILTER (WHERE created_at IS NULL),
                              count(DISTINCT priority), count(DISTINCT status),
                              count(*) FILTER (WHERE cost_usd < 0),
                              count(*) FILTER (WHERE sla_hours NOT IN (4, 8, 24, 48, 72))
                       FROM silver.tickets""").fetchone()
    assert s[0] == s[1] == 10250          # one row per ticket
    assert s[2] == 0                      # every real ticket has a parsed created_at
    assert s[3] == 4 and s[4] == 6        # canonical priorities and statuses only
    assert s[5] == 0 and s[6] == 0        # sentinels removed


@pytest.mark.parametrize("raw,expected", [
    ("2024-07-25T18:27:44", "2024-07-25 18:27:44"),
    ("02/14/2025 08:16 AM", "2025-02-14 08:16:00"),
    ("12-Feb-2025 03:21", "2025-02-12 03:21:00"),
    ("03-20-2024 20:39:48", "2024-03-20 20:39:48"),
    ("1726547768", "2024-09-17 04:36:08"),
    ("00/00/0000", None), ("asap", None), ("", None),
])
def test_timestamp_parser(con, raw, expected):
    run_all(con)
    got = con.execute("SELECT parse_ts(?)::VARCHAR", [raw]).fetchone()[0]
    assert got == expected


def test_incremental_update_and_drift(con, tmp_path):
    run_all(con)
    shutil.copy(FIXTURES / "drift_batch.csv", tmp_path / "incoming" / "2025-07-01.csv")
    run_all(con)
    # 40 re-sent tickets replace their older versions; 20 are new
    assert con.execute("SELECT count(*) FROM silver.tickets").fetchone()[0] == 10270
    assert con.execute("SELECT count(*) FROM silver.tickets WHERE _source_file = '2025-07-01.csv' "
                       "AND status = 'Closed'").fetchone()[0] == 40
    # the new column is kept in bronze, and the drift is waiting for a human
    cols = [r[0] for r in con.execute("DESCRIBE bronze.raw_tickets").fetchall()]
    assert "requester_email" in cols
    assert len(list((tmp_path / "proposals").glob("*schema_migration*.json"))) == 1


def test_cache_mode_without_api_falls_back_to_rules(con):
    run_all(con, mode="cache")       # no cached answers, no network: must still finish
    src = dict(con.execute("SELECT source, count(*) FROM silver.description_enrichment GROUP BY 1").fetchall())
    assert set(src) == {"rules"}


def test_keyword_baseline():
    assert classify_agent.rule_classify("hot water not working in <bldg>.")["category"] == "Plumbing"
    assert classify_agent.rule_classify("sparking outlet in <bldg>")["is_safety_hazard"] is True


@pytest.mark.parametrize("sql", ["1=1; DROP TABLE x", "COPY t TO 'x.csv'",
                                 "read_csv('/etc/passwd') IS NOT NULL", "ATTACH 'x.db'"])
def test_sqlguard_blocks_side_effects(sql):
    with pytest.raises(ValueError):
        check(sql)


def test_llm_cache_survives_a_warehouse_rebuild(con, tmp_path):
    """The cache is a file, not a table: a --fresh rebuild must not lose paid-for answers."""
    llm.cache_put(con, "k1", "classify", "m", "v1", {"category": "HVAC"})
    llm._cache = None                                   # simulate a new process
    fresh = connect(tmp_path / "rebuilt.duckdb")        # a brand-new warehouse
    assert llm.cache_get(fresh, "k1") == {"category": "HVAC"}
    fresh.close()


def test_eval_gate_is_per_field(tmp_path, monkeypatch):
    """A model that passes on category but fails on safety contributes categories only."""
    import evals.run_evals as ev
    (tmp_path / "history.csv").write_text(
        "at,prompt_version,model,category_acc,safety_acc,baseline_category_acc,format_ok,cost_usd,promoted\n"
        f"x,{classify_agent.CLASSIFY_VERSION},m1,0.98,0.78,0.97,1.0,0,False\n")
    monkeypatch.setattr(ev, "HERE", tmp_path)
    monkeypatch.setattr(llm, "MODEL", "m1")
    assert classify_agent.eval_gate() == {"evaluated": True, "category": True, "safety": False}
    monkeypatch.setattr(llm, "MODEL", "never-evaluated")
    assert classify_agent.eval_gate()["evaluated"] is False
