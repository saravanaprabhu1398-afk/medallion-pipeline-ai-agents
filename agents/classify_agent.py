"""(c) Semantic classification agent.

Enriches every ticket with category, issue_type, is_safety_hazard and severity, read
from the free-text description. How it stays cheap at scale:

1. Classify templates, not rows. Numbers and building names are masked in silver
   (R07), so 10,250 descriptions collapse to 87 templates. Volume grows with the
   variety of issues, not with the row count.
2. Cache per template (cache/llm_cache.jsonl), keyed on template + prompt version + model.
   Daily loads only pay for templates never seen before.
3. Batch 40 templates per request (8 on a local model); the system prompt is prompt-cached.
4. Guardrails: schema-constrained output, every id must come back exactly once,
   low-confidence answers are applied but queued for human review, and human
   overrides (reference/description_overrides.csv) always win.
5. If the API is unavailable the run still completes with the keyword baseline.

Modes: rules (baseline only), cache (cached answers + baseline for misses), live.
"""
import csv
import json
import os
import logging

from pipeline.config import REFERENCE_DIR

from . import llm
from .approvals import write_proposal
from .prompts import CLASSIFY_SCHEMA, CLASSIFY_SYSTEM, CLASSIFY_VERSION

log = logging.getLogger("agents.classify")
# 40 templates per request on Claude; small batches for a local model on a laptop, where
# one long generation can run for many minutes. Override with CLASSIFY_BATCH.
BATCH_SIZE = int(os.getenv("CLASSIFY_BATCH", 8 if llm.MODEL.startswith("ollama/") else 40))
MIN_CONFIDENCE = 0.7

# --- keyword baseline: what you'd write by hand in an hour ----------------------------
KEYWORDS = [  # first match wins, so specific phrases come before generic words
    ("Plumbing", ["hot water", "pipe", "toilet", "faucet", "drain", "water leak",
                  "water everywhere", "sink", "plumb"]),
    ("Fire & Life Safety", ["smoke", "fire", "sprinkler", "extinguisher", "exit sign"]),
    ("Elevator", ["elevator", "lift", "escalator"]),
    ("HVAC", ["hvac", "a/c", "ac unit", "thermostat", "heating", "temperature", "humidity",
              "cooling", "cold", "hot", "coils"]),
    ("Electrical", ["outlet", "breaker", "power", "light", "electric", "wiring"]),
    ("Security & Access", ["badge", "access card", "camera", "tailgating", "lock", "security"]),
    ("IT & Network", ["wifi", "network", "internet", "vpn", "printer"]),
    ("Pest Control", ["pest", "bugs", "mice", "rat", "cockroach", "ant ", "wasp", "bird"]),
    ("Cleaning & Janitorial", ["clean", "restroom", "trash", "spill", "stain", "serviced"]),
    ("General Maintenance", ["door", "window", "ceiling", "carpet", "paint", "pothole",
                             "furniture", "chairs"]),
]
SAFETY_WORDS = ["spark", "fire", "smoke", "burst", "overflow", "hazard", "trip", "falling",
                "stuck", "slip", "water everywhere", "leak", "tailgating"]


def rule_classify(template: str) -> dict:
    t = f" {template} "
    category = next((cat for cat, words in KEYWORDS if any(w in t for w in words)), None)
    return {"category": category, "issue_type": None,
            "is_safety_hazard": any(w in t for w in SAFETY_WORDS),
            "severity": None, "confidence": 0.6 if category else 0.0}


# --- template inventory ------------------------------------------------------------------
def load_templates(con) -> list[dict]:
    rows = con.execute("""
        SELECT description_template, count(*) n, list(DISTINCT description ORDER BY description)[1:2]
        FROM silver.tickets_base WHERE description_template IS NOT NULL
        GROUP BY 1 ORDER BY n DESC, 1""").fetchall()
    return [{"template": t, "tickets": n, "examples": ex} for t, n, ex in rows]


def load_overrides() -> dict:
    path = REFERENCE_DIR / "description_overrides.csv"
    if not path.exists():
        return {}
    with path.open(newline="") as f:
        return {r["description_template"]: r for r in csv.DictReader(f)}


def _item_key(template: str) -> str:
    return llm.cache_key("classify-item", CLASSIFY_VERSION, llm.MODEL, CLASSIFY_SYSTEM, template)


def classify_llm(con, run_id: str, templates: list[dict], mode: str) -> tuple[dict, dict]:
    """Return {template: answer} for every template the LLM (or its cache) can answer."""
    answers, stats = {}, {"cache_hits": 0, "llm_calls": 0, "llm_templates": 0, "errors": 0}
    misses = []
    for t in templates:
        cached = llm.cache_get(con, _item_key(t["template"]))
        if cached:
            answers[t["template"]] = cached
            stats["cache_hits"] += 1
        else:
            misses.append(t)
    if mode != "live" or not misses:
        return answers, stats

    for i in range(0, len(misses), BATCH_SIZE):
        batch = misses[i:i + BATCH_SIZE]
        payload = [{"id": j, "template": t["template"], "tickets": t["tickets"],
                    "examples": t["examples"]} for j, t in enumerate(batch)]
        try:
            out = llm.call_json(
                con, run_id, agent="classify", prompt_version=CLASSIFY_VERSION,
                system=CLASSIFY_SYSTEM, user=json.dumps(payload, ensure_ascii=False),
                schema=CLASSIFY_SCHEMA, mode=mode, effort="low", use_cache=False)
        except Exception as exc:  # a failed batch falls back to the baseline; the run continues
            log.warning("classify batch %d failed: %s", i // BATCH_SIZE, exc)
            stats["errors"] += 1
            continue
        stats["llm_calls"] += 1
        by_id = {item["id"]: item for item in out["items"]}
        if sorted(by_id) != list(range(len(batch))):
            log.warning("classify batch %d: ids returned do not match ids sent", i // BATCH_SIZE)
        for j, t in enumerate(batch):
            if j in by_id:
                item = {k: v for k, v in by_id[j].items() if k != "id"}
                item["confidence"] = max(0.0, min(1.0, float(item["confidence"])))
                llm.cache_put(con, _item_key(t["template"]), "classify", llm.MODEL,
                              CLASSIFY_VERSION, item)
                answers[t["template"]] = item
                stats["llm_templates"] += 1
    return answers, stats


def eval_gate() -> dict:
    """What the latest eval of this prompt version + model allows into silver.

    The pipeline uses an LLM field only if that model passed the eval gate for it:
    category (with format compliance) and safety are gated separately, so a model that is
    good at categories but poor at safety contributes categories only. A model with no
    eval yet is used, with a warning."""
    import csv
    from evals.run_evals import GATES, HERE
    hist = HERE / "history.csv"
    rows = []
    if hist.exists():
        with hist.open(newline="") as f:
            rows = [r for r in csv.DictReader(f)
                    if r["prompt_version"] == CLASSIFY_VERSION and r["model"] == llm.MODEL]
    if not rows:
        log.warning("classify: %s has no eval for %s; run `python -m evals.run_evals`",
                    llm.MODEL, CLASSIFY_VERSION)
        return {"evaluated": False, "category": True, "safety": True}
    last = rows[-1]
    fmt = float(last["format_ok"]) >= GATES["format_ok"]
    gate = {"evaluated": True,
            "category": fmt and float(last["category_acc"]) >= GATES["category_acc"],
            "safety": fmt and float(last["safety_acc"]) >= GATES["safety_acc"]}
    for field in ("category", "safety"):
        if not gate[field]:
            log.warning("classify: %s failed the %s eval gate; using keyword rules for %s",
                        llm.MODEL, field, field)
    return gate


def enrich(con, run_id: str, mode: str = "cache") -> dict:
    templates = load_templates(con)
    overrides = load_overrides()
    answers, stats = ({}, {}) if mode == "rules" else classify_llm(con, run_id, templates, mode)
    gate = eval_gate() if answers else {}
    if answers and not gate["category"]:
        answers = {}                     # the model isn't trusted at all: rules everywhere

    rows, review = [], []
    for t in templates:
        key = t["template"]
        if key in overrides:
            o = overrides[key]
            row = (o["category_std"], o["issue_type"], o["is_safety_hazard"] == "true",
                   o["severity"], 1.0, "human", None)
        elif key in answers:
            a = answers[key]
            safety, source = a["is_safety_hazard"], "llm"
            if not gate["safety"]:
                safety, source = rule_classify(key)["is_safety_hazard"], "llm (safety: rules)"
            row = (a["category"], a["issue_type"], safety, a["severity"],
                   a["confidence"], source, llm.MODEL)
            if a["confidence"] < MIN_CONFIDENCE:
                review.append({"description_template": key, "tickets": t["tickets"],
                               "examples": t["examples"], "llm_answer": a})
        else:
            r = rule_classify(key)
            row = (r["category"], r["issue_type"], r["is_safety_hazard"], r["severity"],
                   r["confidence"], "rules", None)
        rows.append((key, *row, CLASSIFY_VERSION if row[6] else None))

    con.execute("""CREATE OR REPLACE TABLE silver.description_enrichment (
        description_template VARCHAR PRIMARY KEY, category_std VARCHAR, issue_type VARCHAR,
        is_safety_hazard BOOLEAN, severity VARCHAR, confidence DOUBLE, source VARCHAR,
        model VARCHAR, prompt_version VARCHAR)""")
    if rows:
        con.executemany("INSERT INTO silver.description_enrichment VALUES (?,?,?,?,?,?,?,?,?)",
                        rows)
    if review:
        write_proposal("classify", "description_override", risk="medium",
                       summary=f"{len(review)} low-confidence classifications to confirm "
                               "or correct (edit, then approve)",
                       payload=review, dedupe=True)
    by_source = dict(con.execute(
        "SELECT source, count(*) FROM silver.description_enrichment GROUP BY 1").fetchall())
    return {"mode": mode, "templates": len(templates), "by_source": by_source, "eval_gate": gate,
            "low_confidence_for_review": len(review), **stats}
