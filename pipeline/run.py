"""Run the whole pipeline: bronze -> silver -> gold -> checks.

  python -m pipeline.run                  # agents from cache (no API key needed)
  python -m pipeline.run --agents live    # call Claude for anything not cached
  python -m pipeline.run --agents rules   # no LLM at all: keyword baseline
  python -m pipeline.run --fresh          # delete the warehouse first

Safe to re-run: bronze skips files it has already loaded, silver and gold are rebuilt
from bronze, and the LLM cache means a re-run costs nothing.
"""
import argparse
import logging

from . import bronze, checks, gold, silver
from .config import WAREHOUSE
from .db import connect, new_run_id


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--agents", choices=["cache", "live", "rules"], default="cache")
    ap.add_argument("--fresh", action="store_true", help="delete the warehouse before running")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s",
                        datefmt="%H:%M:%S")
    log = logging.getLogger("pipeline")

    if args.fresh and WAREHOUSE.exists():
        WAREHOUSE.unlink()
        log.info("deleted %s", WAREHOUSE)
    con = connect()
    run_id = new_run_id()
    log.info("run %s (agents=%s) -> %s", run_id, args.agents, WAREHOUSE)

    bronze.run(con, run_id)
    silver.run(con, run_id, agent_mode=args.agents)
    gold.run(con, run_id)
    warnings = checks.run(con, run_id)

    print("\nRun", run_id, "finished" + (f" with {len(warnings)} warning(s)" if warnings else ""))
    print(con.sql("SELECT target, row_count FROM meta.lineage WHERE run_id = ? ORDER BY built_at",
                  params=[run_id]))
    con.close()


if __name__ == "__main__":
    main()
