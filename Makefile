PY ?= .venv/bin/python

LOCAL_MODEL ?= ollama/qwen2.5:14b

.PHONY: setup run run-live run-rules run-local test eval eval-live eval-local agents agents-local proposals demo-drift clean

setup:            ## local venv (Python 3.12)
	uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt

run:              ## full pipeline, agents from cache (no API key needed)
	$(PY) -m pipeline.run --fresh

run-live:         ## full pipeline, Claude classifies anything not cached
	$(PY) -m pipeline.run --fresh --agents live

run-local:        ## full pipeline on a free local model (needs `ollama pull qwen2.5:14b`)
	AGENT_MODEL=$(LOCAL_MODEL) $(PY) -m pipeline.run --fresh --agents live

run-rules:        ## no LLM at all
	$(PY) -m pipeline.run --fresh --agents rules

test:
	$(PY) -m pytest -q

eval:             ## baseline vs cached LLM answers
	$(PY) -m evals.run_evals

eval-live:
	$(PY) -m evals.run_evals --live

eval-local:
	AGENT_MODEL=$(LOCAL_MODEL) $(PY) -m evals.run_evals --live

agents:           ## design-time agents: each writes a proposal + report, nothing is applied
	$(PY) -m agents.schema_agent propose --live
	$(PY) -m agents.dq_agent --live
	$(PY) -m agents.gold_agent --live

agents-local:
	AGENT_MODEL=$(LOCAL_MODEL) $(PY) -m agents.schema_agent propose --live
	AGENT_MODEL=$(LOCAL_MODEL) $(PY) -m agents.dq_agent --live
	AGENT_MODEL=$(LOCAL_MODEL) $(PY) -m agents.gold_agent --live

proposals:
	$(PY) -m agents.approvals list

demo-drift:       ## land a drifted batch and run incrementally (no --fresh)
	cp tests/fixtures/drift_batch.csv data/incoming/2025-07-01_tickets.csv
	$(PY) -m pipeline.run
	$(PY) -m agents.approvals list

clean:
	rm -f warehouse/*.duckdb* data/incoming/*.csv proposals/*.json
