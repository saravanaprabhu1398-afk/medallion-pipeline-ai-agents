"""DuckDB connection, metadata tables and run logging."""
import hashlib
import json
import logging
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

import duckdb

from .config import ROOT, WAREHOUSE

log = logging.getLogger("pipeline")

META_DDL = """
CREATE SCHEMA IF NOT EXISTS bronze;
CREATE SCHEMA IF NOT EXISTS silver;
CREATE SCHEMA IF NOT EXISTS gold;
CREATE SCHEMA IF NOT EXISTS meta;

CREATE TABLE IF NOT EXISTS meta.pipeline_runs (
    run_id VARCHAR, step VARCHAR, status VARCHAR,
    started_at TIMESTAMP, finished_at TIMESTAMP,
    rows_in BIGINT, rows_out BIGINT, details JSON);

-- Table-level lineage: what built each table, from what, with which code version.
CREATE TABLE IF NOT EXISTS meta.lineage (
    run_id VARCHAR, target VARCHAR, sources VARCHAR[], transform VARCHAR,
    code_sha VARCHAR, row_count BIGINT, built_at TIMESTAMP);

CREATE TABLE IF NOT EXISTS meta.dq_results (
    run_id VARCHAR, rule_id VARCHAR, layer VARCHAR, description VARCHAR,
    failed_rows BIGINT, total_rows BIGINT, action VARCHAR, checked_at TIMESTAMP);

CREATE TABLE IF NOT EXISTS meta.column_tags (
    table_name VARCHAR, column_name VARCHAR, sensitivity VARCHAR,
    domain VARCHAR, pii_hint VARCHAR, tagged_by VARCHAR, tagged_at TIMESTAMP);

-- Every LLM call: tokens, cost, latency, and whether the answer came from cache.
CREATE TABLE IF NOT EXISTS meta.agent_calls (
    run_id VARCHAR, agent VARCHAR, model VARCHAR, prompt_version VARCHAR,
    cache_key VARCHAR, cache_hit BOOLEAN, input_tokens BIGINT, output_tokens BIGINT,
    cache_read_tokens BIGINT, latency_ms BIGINT, cost_usd DOUBLE, status VARCHAR,
    called_at TIMESTAMP);

-- The LLM response cache is cache/llm_cache.jsonl (see agents/llm.py), not a table.
"""


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_run_id() -> str:
    return now().strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6]


def connect(path=WAREHOUSE) -> duckdb.DuckDBPyConnection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path))
    con.execute("SET TimeZone='UTC'")
    con.execute(META_DDL)
    return con


def code_sha(*relative_paths: str) -> str:
    """Short hash of the code that produced a table, for lineage."""
    h = hashlib.sha256()
    for p in relative_paths:
        h.update((ROOT / p).read_bytes())
    return h.hexdigest()[:12]


def record_lineage(con, run_id, target, sources, transform, code_files):
    rows = con.execute(f"SELECT count(*) FROM {target}").fetchone()[0]
    con.execute(
        "INSERT INTO meta.lineage VALUES (?, ?, ?, ?, ?, ?, ?)",
        [run_id, target, sources, transform, code_sha(*code_files), rows, now()],
    )
    return rows


@contextmanager
def step(con, run_id, name):
    """Time a pipeline step and write one row to meta.pipeline_runs.

    The body fills `info` with rows_in / rows_out and any extra details."""
    info = {"rows_in": None, "rows_out": None, "details": {}}
    started, t0 = now(), time.perf_counter()
    log.info("[%s] start", name)
    status = "failed"
    try:
        yield info
        status = "success"
    except Exception as exc:
        info["details"]["error"] = repr(exc)
        raise
    finally:
        con.execute(
            "INSERT INTO meta.pipeline_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [run_id, name, status, started, now(), info["rows_in"], info["rows_out"],
             json.dumps(info["details"], default=str)],
        )
        log.info("[%s] %s in %.2fs rows_in=%s rows_out=%s %s", name, status,
                 time.perf_counter() - t0, info["rows_in"], info["rows_out"],
                 info["details"] or "")
