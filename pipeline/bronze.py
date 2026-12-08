"""Bronze: land every source file as-is.

- Schema-on-read: every column is VARCHAR, empty strings stay empty strings.
- Lineage on every row: source file, file hash, line number, ingested_at, run_id.
- _row_hash = md5 of the raw values, used for dedup tracking downstream.
- Idempotent: a file whose SHA-256 is already in bronze is skipped.
- Additive schema evolution: new source columns are added, nothing is dropped.
"""
import csv
import hashlib
import re
from pathlib import Path

from agents import schema_agent

from .config import DATA_DIR, RAW_FILE
from .db import log, now, record_lineage, step

TABLE = "bronze.raw_tickets"


def source_files() -> list[Path]:
    """The original extract first, then any incremental drops in data/incoming/."""
    return [RAW_FILE, *sorted((DATA_DIR / "incoming").glob("*.csv"))]


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def count_csv_records(path: Path) -> int:
    with path.open(newline="", encoding="utf-8") as f:
        return sum(1 for _ in csv.reader(f)) - 1   # minus header


def bronze_exists(con) -> bool:
    return bool(con.execute(
        "SELECT count(*) FROM information_schema.tables "
        "WHERE table_schema='bronze' AND table_name='raw_tickets'").fetchone()[0])


def ingest_file(con, run_id: str, path: Path) -> dict:
    sha = file_sha256(path)
    exists = bronze_exists(con)
    if exists and con.execute(f"SELECT count(*) FROM {TABLE} WHERE _file_sha256=?",
                              [sha]).fetchone()[0]:
        return {"file": path.name, "status": "skipped (already ingested)", "rows": 0}

    # Read everything as text. nullstr is set to a value that never occurs so that
    # empty fields land as '' rather than NULL: bronze keeps exactly what was sent.
    con.execute("""
        CREATE OR REPLACE TEMP TABLE _landing AS
        SELECT * FROM read_csv(?, all_varchar=true, header=true,
                               nullstr='<<never-null>>', strict_mode=true)""",
                [str(path)])
    src_cols = [r[0] for r in con.execute("DESCRIBE _landing").fetchall()]
    # Drift check against the approved contract: deterministic, free, never blocks
    # landing (bronze keeps everything); drift becomes a pending proposal for a human.
    drift = schema_agent.check_incoming(con, "_landing", path.name) if exists else None
    hash_expr = "md5(concat_ws(chr(31), " + ", ".join(f'"{c}"' for c in src_cols) + "))"

    if not exists:
        cols = ", ".join(f'"{c}" VARCHAR' for c in src_cols)
        con.execute(f"""CREATE TABLE {TABLE} ({cols}, _source_file VARCHAR,
            _file_sha256 VARCHAR, _source_line BIGINT, _row_hash VARCHAR,
            _ingested_at TIMESTAMP, _run_id VARCHAR)""")
    else:  # additive schema evolution
        known = {r[0] for r in con.execute(f"DESCRIBE {TABLE}").fetchall()}
        for c in src_cols:
            if c not in known:
                log.warning("bronze: new source column %r in %s, adding it", c, path.name)
                con.execute(f'ALTER TABLE {TABLE} ADD COLUMN "{c}" VARCHAR')

    # rowid of the temp table follows file order, so line = rowid + 2 (header is line 1).
    con.execute(f"""
        INSERT INTO {TABLE} BY NAME
        SELECT *, ? AS _source_file, ? AS _file_sha256, rowid + 2 AS _source_line,
               {hash_expr} AS _row_hash, ? AS _ingested_at, ? AS _run_id
        FROM _landing""", [path.name, sha, now(), run_id])
    landed = con.execute("SELECT count(*) FROM _landing").fetchone()[0]

    # Reconciliation: the file's CSV record count must equal the rows landed.
    expected = count_csv_records(path)
    if landed != expected:
        raise RuntimeError(f"bronze row loss in {path.name}: file={expected} landed={landed}")
    tag_columns(con, src_cols)
    return {"file": path.name, "status": "ingested", "rows": landed, "sha256": sha[:12],
            "schema_drift": bool(drift and drift["has_drift"])}


# --- metadata auto-tagging at landing (deterministic heuristics) ---------------
NAME_RE = r"^[A-Za-z]+\.? [A-Za-z]+$"


def tag_columns(con, columns):
    """Tag each bronze column with sensitivity / domain / PII hints.

    Cheap rules over the column name and a value sample: good enough to route
    columns to the right access policy before anyone looks at them."""
    for c in columns:
        stats = con.execute(f"""
            SELECT avg(length("{c}")),
                   avg(CASE WHEN regexp_matches("{c}", '{NAME_RE}') THEN 1 ELSE 0 END),
                   avg(CASE WHEN regexp_matches("{c}", '^\\$?-?[0-9,]+(\\.[0-9]+)?$')
                       THEN 1 ELSE 0 END)
            FROM _landing WHERE "{c}" <> ''""").fetchone()
        avg_len, name_share, money_share = (s or 0 for s in stats)
        name = c.lower()
        if name_share > 0.6 and re.search(r"submit|by$|name|requester|contact", name):
            tag = ("confidential", "people", "PII: person name")
        elif avg_len > 30:
            tag = ("internal", "operations", "free text: may contain names or contact details")
        elif re.search(r"cost|amount|price", name) or (money_share > 0.8 and "hour" not in name):
            tag = ("confidential", "finance", None)
        elif re.search(r"_at$|date|time", name):
            tag = ("internal", "temporal", None)
        else:
            tag = ("internal", "operations", None)
        con.execute("DELETE FROM meta.column_tags WHERE table_name=? AND column_name=?",
                    [TABLE, c])
        con.execute("INSERT INTO meta.column_tags VALUES (?, ?, ?, ?, ?, 'rules@landing', ?)",
                    [TABLE, c, *tag, now()])


def run(con, run_id: str) -> None:
    with step(con, run_id, "bronze") as info:
        results = [ingest_file(con, run_id, p) for p in source_files()]
        info["rows_in"] = sum(r["rows"] for r in results)
        info["rows_out"] = record_lineage(con, run_id, TABLE,
                                          [p.name for p in source_files()],
                                          "land as-is (all VARCHAR) + lineage columns",
                                          ["pipeline/bronze.py"])
        info["details"]["files"] = results
