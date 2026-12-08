"""Paths and settings shared by the pipeline and the agents."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
RAW_FILE = DATA_DIR / "raw_tickets.csv"
WAREHOUSE = Path(os.getenv("WAREHOUSE_PATH", ROOT / "warehouse" / "tickets.duckdb"))
SQL_DIR = ROOT / "sql"
REFERENCE_DIR = ROOT / "reference"     # approved mapping tables (reviewed, version-controlled)
CONTRACTS_DIR = ROOT / "contracts"     # approved schema contract
PROPOSALS_DIR = ROOT / "proposals"     # agent output waiting for human review

# Quality thresholds. A breach logs a warning; a "hard" breach fails the run.
THRESHOLDS = {
    "bronze_row_loss": 0,            # hard: bronze rows must equal file rows
    "quarantine_rate_max": 0.01,     # warn if > 1% of rows quarantined
    "null_rate_delta_max": 0.05,     # warn if a silver column's null rate moves > 5 pts run-over-run
    "unclassified_rate_max": 0.02,   # warn if > 2% of tickets have no canonical category
}
