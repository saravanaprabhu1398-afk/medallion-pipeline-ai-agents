"""Score the classification agent against hand labels, next to the keyword baseline.

  python -m evals.run_evals            # re-score cached answers (free; writes nothing)
  python -m evals.run_evals --live     # classify uncached templates first (costs tokens)

Rubric (a prompt or model change is promoted only if all pass):
  - category accuracy, ticket-weighted  >= 0.97 and not below the last promoted run
  - safety-flag accuracy, ticket-weighted >= 0.90 (labels are partly judgment calls)
  - format compliance = 100%: every id returned, enums valid, no failed calls
  - cost and latency are reported, not gated
Results: evals/results/<prompt_version>__<model>.md and a row in evals/history.csv.
"""
import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from agents import classify_agent, llm
from agents.prompts import CATEGORIES, CLASSIFY_VERSION
from pipeline.db import connect, new_run_id

HERE = Path(__file__).parent
GATES = {"category_acc": 0.97, "safety_acc": 0.90, "format_ok": 1.0}


def golden() -> list[dict]:
    with (HERE / "golden_labels.csv").open(newline="") as f:
        return list(csv.DictReader(f))


def label_for(template: str, labels: list[dict]):
    # Longest matching prefix wins, so specific patterns beat generic ones.
    hits = [g for g in labels if template.startswith(g["pattern"])]
    return max(hits, key=lambda g: len(g["pattern"])) if hits else None


def score(rows, labels, answer_of) -> dict:
    n = t = cat = cat_w = safe_w = 0
    misses = []
    for r in rows:
        g = label_for(r["template"], labels)
        if not g:
            continue
        a = answer_of(r)
        if a is None:
            continue
        n += 1
        t += r["tickets"]
        ok_cat = a["category"] == g["category"]
        ok_safe = bool(a["is_safety_hazard"]) == (g["is_safety_hazard"] == "true")
        cat += ok_cat
        cat_w += ok_cat * r["tickets"]
        safe_w += ok_safe * r["tickets"]
        if not (ok_cat and ok_safe):
            misses.append((r["template"], r["tickets"], a["category"], a["is_safety_hazard"],
                           g["category"], g["is_safety_hazard"], g["note"]))
    return {"templates_scored": n, "tickets_scored": t,
            "category_acc": round(cat_w / t, 4) if t else None,
            "category_acc_templates": round(cat / n, 4) if n else None,
            "safety_acc": round(safe_w / t, 4) if t else None, "misses": misses}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true")
    args = ap.parse_args()
    con = connect()
    run_id = new_run_id()
    labels = golden()
    rows = classify_agent.load_templates(con)
    unlabeled = [r["template"] for r in rows if not label_for(r["template"], labels)]

    baseline = score(rows, labels, lambda r: classify_agent.rule_classify(r["template"]))
    answers, stats = classify_agent.classify_llm(con, run_id, rows, "live" if args.live else "cache")
    agent = score(rows, labels, lambda r: answers.get(r["template"]))

    # Held-out set: realistic descriptions that appear nowhere in the data and were not
    # seen while writing the keyword rules. This is the honest generalisation test.
    with (HERE / "holdout_descriptions.csv").open(newline="") as f:
        hold = list(csv.DictReader(f))
    hold_rows = [{"template": h["description"].lower(), "tickets": 1,
                  "examples": [h["description"]]} for h in hold]
    hold_labels = [{"pattern": h["description"].lower(), "category": h["category"],
                    "is_safety_hazard": h["is_safety_hazard"], "note": "holdout"} for h in hold]
    hold_answers, _ = classify_agent.classify_llm(con, run_id, hold_rows,
                                                  "live" if args.live else "cache")
    hold_base = score(hold_rows, hold_labels, lambda r: classify_agent.rule_classify(r["template"]))
    hold_agent = score(hold_rows, hold_labels, lambda r: hold_answers.get(r["template"]))

    valid = all(a["category"] in CATEGORIES for a in answers.values())
    calls = con.execute("""SELECT count(*), count(*) FILTER (WHERE status <> 'ok'),
                                  coalesce(sum(cost_usd), 0), coalesce(avg(latency_ms), 0),
                                  coalesce(sum(input_tokens), 0), coalesce(sum(output_tokens), 0)
                           FROM meta.agent_calls WHERE agent = 'classify' AND NOT cache_hit
                             AND prompt_version = ? AND model = ?""",
                        [CLASSIFY_VERSION, llm.MODEL]).fetchone()
    coverage = len(answers) / len(rows) if rows else 0
    format_ok = 1.0 if valid and calls[1] == 0 and coverage == 1.0 else 0.0

    prev = []
    hist = HERE / "history.csv"
    if hist.exists():
        with hist.open() as f:
            prev = [r for r in csv.DictReader(f) if r["promoted"] == "True"]
    floor = max([float(r["category_acc"]) for r in prev] or [0])
    passed = bool(answers) and agent["category_acc"] is not None \
        and agent["category_acc"] >= max(GATES["category_acc"], floor) \
        and agent["safety_acc"] >= GATES["safety_acc"] and format_ok == 1.0

    out_dir = HERE / "results"
    out_dir.mkdir(exist_ok=True)
    lines = [f"# Classification eval: {CLASSIFY_VERSION} on {llm.MODEL}",
             f"_{datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC; {len(rows)} templates, "
             f"{len(labels)} golden patterns, {len(unlabeled)} templates without a label_", "",
             "| | keyword baseline | LLM agent |", "|---|---|---|",
             f"| category accuracy (ticket-weighted) | {baseline['category_acc']} | {agent['category_acc']} |",
             f"| category accuracy (per template) | {baseline['category_acc_templates']} | {agent['category_acc_templates']} |",
             f"| safety-flag accuracy (ticket-weighted) | {baseline['safety_acc']} | {agent['safety_acc']} |",
             f"| templates answered | {len(rows)} | {len(answers)} |",
             f"| format compliance | n/a | {format_ok:.0%} |",
             f"| API calls / failed | 0 | {calls[0]} / {calls[1]} |",
             f"| tokens in / out | 0 | {calls[4]:,} / {calls[5]:,} |",
             f"| cost (USD) | 0 | {calls[2]:.4f} |",
             f"| mean latency per call | 0 | {calls[3] / 1000:.1f}s |",
             f"| **held-out** category accuracy ({len(hold)} unseen descriptions) | "
             f"{hold_base['category_acc']} | {hold_agent['category_acc']} |",
             f"| **held-out** safety-flag accuracy | {hold_base['safety_acc']} | "
             f"{hold_agent['safety_acc']} |", "",
             f"**Promotion gate: {'PASS' if passed else 'FAIL'}** "
             f"(category >= {max(GATES['category_acc'], floor)}, safety >= {GATES['safety_acc']}, "
             "format 100%)", ""]
    for name, res in (("Keyword baseline", baseline), ("LLM agent", agent),
                      ("Keyword baseline, held-out", hold_base), ("LLM agent, held-out", hold_agent)):
        lines += [f"## {name}: disagreements with the golden labels", "",
                  "| template | tickets | predicted | safety | golden | safety | note |",
                  "|---|---|---|---|---|---|---|"]
        lines += [f"| {m[0]} | {m[1]} | {m[2]} | {m[3]} | {m[4]} | {m[5]} | {m[6]} |"
                  for m in sorted(res["misses"], key=lambda m: -m[1])] or ["| none | | | | | | |"]
        lines.append("")
    report = out_dir / f"{CLASSIFY_VERSION}__{llm.model_slug()}.md"
    print("\n".join(lines[:next(i for i, l in enumerate(lines) if l.startswith("**Promotion")) + 1]))
    print(json.dumps({"unlabeled_templates": unlabeled[:10], **stats}, indent=2))
    if not args.live:   # a cache replay re-scores; it doesn't overwrite the recorded live run
        print(f"\nreplayed from cache; recorded live results: {report.relative_to(HERE.parent)}")
        sys.exit(0 if passed else 1)
    report.write_text("\n".join(lines))

    new = not hist.exists()
    with hist.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["at", "prompt_version", "model", "category_acc", "safety_acc",
                        "baseline_category_acc", "format_ok", "cost_usd", "promoted"])
        w.writerow([datetime.now(timezone.utc).isoformat(timespec="seconds"), CLASSIFY_VERSION,
                    llm.MODEL, agent["category_acc"], agent["safety_acc"],
                    baseline["category_acc"], format_ok, round(calls[2], 4), passed])
    print(f"\nfull report: {report.relative_to(HERE.parent)}")
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
