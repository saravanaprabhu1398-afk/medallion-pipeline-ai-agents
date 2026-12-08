"""Human-in-the-loop gate for agent output.

Agents never change the pipeline directly. Anything that changes history or structure
(a category mapping, a schema change, a DQ rule, a gold model) is written to
proposals/<id>.json with status "pending". A person reviews the file (edit it if
needed), then approves it; only then is it applied to the version-controlled
reference tables, contracts or SQL. Git history of those files is the audit trail.

  python -m agents.approvals list [--all]
  python -m agents.approvals show <id>
  python -m agents.approvals approve <id> --by "<name>" [--note "..."]
  python -m agents.approvals reject  <id> --by "<name>" [--note "..."]
"""
import argparse
import csv
import hashlib
import json
from datetime import datetime, timezone

from pipeline.config import CONTRACTS_DIR, PROPOSALS_DIR, REFERENCE_DIR, SQL_DIR


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_proposal(agent: str, kind: str, risk: str, summary: str, payload, dedupe=False,
                   evidence=None):
    PROPOSALS_DIR.mkdir(exist_ok=True)
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()[:8]
    if dedupe and any(PROPOSALS_DIR.glob(f"*-{agent}-{kind}-{digest}.json")):
        return None  # the same suggestion is already waiting for review
    pid = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S}-{agent}-{kind}-{digest}"
    doc = {"id": pid, "agent": agent, "kind": kind, "risk": risk, "status": "pending",
           "summary": summary, "created_at": _now(), "evidence": evidence,
           "payload": payload, "review": None}
    path = PROPOSALS_DIR / f"{pid}.json"
    path.write_text(json.dumps(doc, indent=2, default=str))
    return path


def _load(pid: str):
    path = PROPOSALS_DIR / f"{pid}.json"
    return path, json.loads(path.read_text())


def _append_csv(path, fieldnames, rows):
    new = not path.exists()
    with path.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        if new:
            w.writeheader()
        w.writerows(rows)


# --- what "apply" means for each kind of proposal ----------------------------------------
def _apply_description_override(p):
    rows = []
    for item in p["payload"]:
        # A reviewer confirms the LLM answer as-is, or adds a "correction" object.
        a = {**item.get("llm_answer", {}), **item.get("correction", {})}
        rows.append({"description_template": item["description_template"],
                     "category_std": a["category"], "issue_type": a.get("issue_type", ""),
                     "is_safety_hazard": str(a.get("is_safety_hazard", False)).lower(),
                     "severity": a.get("severity", "")})
    _append_csv(REFERENCE_DIR / "description_overrides.csv",
                ["description_template", "category_std", "issue_type", "is_safety_hazard",
                 "severity"], rows)


def _apply_dq_rules(p):
    path = CONTRACTS_DIR / "dq_rules.json"
    rules = json.loads(path.read_text()) if path.exists() else []
    known = {r["rule_id"] for r in rules}
    rules += [r for r in p["payload"] if r.get("valid", True) and r["rule_id"] not in known]
    CONTRACTS_DIR.mkdir(exist_ok=True)
    path.write_text(json.dumps(rules, indent=2))


def _apply_gold_model(p):
    for m in p["payload"]:
        path = SQL_DIR / "gold" / f"90_{m['name']}.sql"
        path.write_text(f"-- Agent-proposed model, approved in {p['id']}\n"
                        f"-- {m['business_question']}\n"
                        f"CREATE OR REPLACE TABLE gold.{m['name']} AS\n{m['sql'].rstrip(';')};\n")


def _apply_manual(p):
    # Schema changes are applied by an engineer (they touch SQL and history); approval
    # records the decision and parks the spec in contracts/.
    CONTRACTS_DIR.mkdir(exist_ok=True)
    (CONTRACTS_DIR / f"approved_{p['kind']}_{p['id']}.json").write_text(
        json.dumps(p["payload"], indent=2))


APPLY = {"description_override": _apply_description_override,
         "dq_rules": _apply_dq_rules, "gold_model": _apply_gold_model,
         "silver_schema": _apply_manual, "schema_migration": _apply_manual}


def decide(pid: str, approve: bool, by: str, note: str = "") -> dict:
    path, p = _load(pid)
    if p["status"] != "pending":
        raise SystemExit(f"{pid} is already {p['status']}")
    if approve:
        APPLY[p["kind"]](p)
    p["status"] = "approved" if approve else "rejected"
    p["review"] = {"by": by, "at": _now(), "note": note}
    path.write_text(json.dumps(p, indent=2, default=str))
    return p


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    ls = sub.add_parser("list")
    ls.add_argument("--all", action="store_true")
    sub.add_parser("show").add_argument("id")
    for name in ("approve", "reject"):
        s = sub.add_parser(name)
        s.add_argument("id")
        s.add_argument("--by", required=True)
        s.add_argument("--note", default="")
    a = ap.parse_args()
    if a.cmd == "list":
        for path in sorted(PROPOSALS_DIR.glob("*.json")):
            p = json.loads(path.read_text())
            if a.all or p["status"] == "pending":
                print(f"{p['status']:9} {p['risk']:6} {p['id']}  {p['summary']}")
    elif a.cmd == "show":
        print(json.dumps(_load(a.id)[1], indent=2))
    else:
        p = decide(a.id, a.cmd == "approve", a.by, a.note)
        print(f"{p['id']}: {p['status']}")


if __name__ == "__main__":
    main()
