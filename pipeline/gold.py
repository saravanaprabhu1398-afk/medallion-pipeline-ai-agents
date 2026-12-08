"""Gold: business-ready models, rebuilt in full from silver on every run.

Each sql/gold/NN_name.sql creates gold.<name>. Full rebuilds keep gold trivially
idempotent at this size; the README covers the incremental design for 100x.
"""
from .config import SQL_DIR
from .db import record_lineage, step


def run(con, run_id: str) -> None:
    for path in sorted((SQL_DIR / "gold").glob("*.sql")):
        table = "gold." + path.stem.split("_", 1)[1]
        with step(con, run_id, f"gold:{table}") as info:
            con.execute(path.read_text())
            source = "silver.tickets" if table == "gold.fct_tickets" else "gold.fct_tickets"
            info["rows_out"] = record_lineage(con, run_id, table, [source],
                                              path.name, [f"sql/gold/{path.name}"])
