#!/usr/bin/env bash
# One command: build the image, run the pipeline, the tests and the agent eval, and show
# the gold tables. Needs only Docker. No API key: agents replay committed answers.
#
#   ./run.sh                                  # Claude's cached answers (default)
#   AGENT_MODEL=ollama/qwen2.5:14b ./run.sh   # the local model's cached answers
set -euo pipefail
cd "$(dirname "$0")"

run() { docker compose run --rm -T pipeline "$@"; }

echo "==> 1/4 build image and run the pipeline (bronze -> silver -> gold -> checks)"
docker compose up --build --abort-on-container-exit

echo "==> 2/4 tests"
run python -m pytest -q

echo "==> 3/4 agent eval (cached answers vs keyword baseline)"
run python -m evals.run_evals || echo "(eval gate failed for this model; see evals/results/)"

echo "==> 4/4 gold tables"
run python - <<'EOF'
import duckdb
con = duckdb.connect("warehouse/tickets.duckdb", read_only=True)
for t in ["fct_tickets", "sla_compliance_monthly", "vendor_scorecard", "building_hotspots"]:
    n = con.execute(f"SELECT count(*) FROM gold.{t}").fetchall()[0][0]
    print(f"\ngold.{t}: {n} rows")
    con.sql(f"SELECT * FROM gold.{t} LIMIT 3").show()
EOF

echo
echo "Done. Warehouse: warehouse/tickets.duckdb   Eval: evals/results/   Agent reports: reports/"
