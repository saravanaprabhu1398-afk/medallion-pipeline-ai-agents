"""Guardrail for SQL written by an LLM: expressions and SELECTs only, no side effects.

Validation runs these inside a transaction that is always rolled back, so even a
statement that slips past the pattern check cannot persist anything.
"""
import re

FORBIDDEN = re.compile(
    r";|\b(insert|update|delete|drop|create|alter|attach|detach|copy|pragma|install|load|"
    r"export|import|call|checkpoint|vacuum|truncate)\b|read_(csv|parquet|json)|\bglob\s*\(",
    re.IGNORECASE)


def check(sql: str, select: bool = False) -> str:
    sql = sql.strip().rstrip(";").strip()
    if m := FORBIDDEN.search(sql):
        raise ValueError(f"forbidden construct in generated SQL: {m.group(0)!r}")
    if select and not re.match(r"(?is)^\s*(select|with)\b", sql):
        raise ValueError("generated SQL must be a single SELECT")
    return sql


def run_readonly(con, sql: str, params=None):
    con.execute("BEGIN TRANSACTION")
    try:
        return con.execute(sql, params or []).fetchall()
    finally:
        con.execute("ROLLBACK")
