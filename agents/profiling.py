"""Column profiles computed in SQL.

Agents get a profile, not raw rows: a few KB that summarise any number of rows
(counts, top values, value "shapes"), so prompt size does not grow with the data.
At 10M+ rows, pass sample_rows to profile a reservoir sample instead of a full scan.
"""


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def profile_table(con, table: str, columns=None, top: int = 8, sample_rows: int | None = None,
                  max_len: int = 80) -> dict:
    src = f"(SELECT * FROM {table} USING SAMPLE {sample_rows} ROWS)" if sample_rows else table
    cols = columns or [r[0] for r in con.execute(f"DESCRIBE {table}").fetchall()
                       if not r[0].startswith("_")]
    total = con.execute(f"SELECT count(*) FROM {src}").fetchone()[0]
    out = {"table": table, "rows": total, "sampled": bool(sample_rows), "columns": {}}
    for c in cols:
        qc = _q(c)
        empty, distinct = con.execute(
            f"SELECT count(*) FILTER (WHERE {qc} IS NULL OR trim({qc}::VARCHAR) = ''), "
            f"approx_count_distinct({qc}) FROM {src}").fetchone()
        top_values = con.execute(
            f"SELECT left({qc}::VARCHAR, {max_len}), count(*) n FROM {src} "
            f"GROUP BY 1 ORDER BY n DESC, 1 LIMIT {top}").fetchall()
        shapes = con.execute(f"""
            SELECT shape, count(*) n, left(min(v), {max_len}) example FROM (
                SELECT {qc}::VARCHAR v,
                       left(regexp_replace(regexp_replace({qc}::VARCHAR, '[0-9]', '9', 'g'),
                                           '[A-Za-z]', 'a', 'g'), 40) shape
                FROM {src}) GROUP BY shape ORDER BY n DESC, shape LIMIT {top}""").fetchall()
        out["columns"][c] = {
            "empty": empty, "distinct_approx": distinct,
            "top_values": [[v, n] for v, n in top_values],
            # Shapes are only informative for short, structured values.
            "shapes": [[s, n, e] for s, n, e in shapes] if distinct < total * 0.5
                      else "free text (too many shapes)",
        }
    return out
