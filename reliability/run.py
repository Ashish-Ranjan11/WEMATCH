"""Reliability benchmark: a label-trusting job agent vs the same agent with WEMATCH.

Each case is a raw listing (as a job board or aggregator returns it), a
candidate policy, and the decision a careful human reviewer would make. Cases
are modelled on failures documented in public products (see `origin` in
cases.json); they are reconstructions, not live tests of those products.

Baseline = what most agents do today: trust the board's labels (remote tag,
salary field, title keywords), treat anything unstated as fine, and show
whatever passes. WEMATCH gets the same raw listing and goes through
listing_facts.extract + layer.evaluate.

Errors counted, per case:
  harmful   - shown/sent although the reviewer says excluded or suppress
  unflagged - presented as a clean match although a key fact is unknown
  missed    - a job the reviewer would show (send or verify) that the system hid
  downgraded- a reviewer 'send' that the system only marked verify

    python reliability/run.py                    # development cases
    python reliability/run.py heldout.json       # cases written without seeing the code
    python reliability/run.py heldout.json --reader fixture
                                                 # same, with recorded model-reader answers
                                                 # (reliability/reader_fixtures.json)
    python reliability/run.py reader_cases.json --reader fixture
                                                 # cases the rules miss on purpose; not blind

    python reliability/run.py edge_cases.json [--reader fixture]
                                                 # round 1 edge-case failures and the round 2
                                                 # rule fixes; development set, not blind

A case can carry `gold_without_reader` when the right answer depends on the
model reader (a fact only the model can find); that label is used in rules-only
runs and `gold` in fixture runs.

Exits 1 if WEMATCH makes any error, so CI can run it directly.
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import model_reader  # noqa: E402
from layer import CandidatePolicy, EvaluateRequest, evaluate, fingerprint, signatures  # noqa: E402

HERE = Path(__file__).resolve().parent


def wematch_decide(case, policy, reader=None):
    return wematch_result(case, policy, reader)[0]["decision"]


def wematch_result(case, policy, reader=None):
    """The agent passes what it has: its labels plus the listing text.
    Returns (decision row, reader stats)."""
    raw = case["listing"]
    label = raw.get("workplace") or raw.get("workplace_label")
    salary = raw.get("salary_label_monthly")
    seen = raw.get("hours_since_seen_on_employer_board")
    pick = {
        "id": raw["id"], "title": f"{raw['company']} — {raw['title']}",
        "description": raw.get("description", ""),
        "location": raw.get("location"),
        "pay": {"low": salary, "high": salary} if salary else None,
        "remote": True if label == "remote" else False if label in ("onsite", "hybrid") else None,
        "applications": "closed" if raw.get("closed") else ("open" if seen is not None and seen <= 36 else None),
        "source": raw.get("url"),
    }
    if case.get("track"):
        pick["track"] = case["track"]
    out = evaluate(EvaluateRequest(policy=policy, picks=[pick], query=case.get("query", "")), reader=reader)
    return out["decisions"][0], out["reader"]


def baseline_decide(case, policy):
    """Label-trusting agent: filters on tags, unknown = pass, no memory of rejections."""
    raw, q = case["listing"], case.get("query", "").lower()
    title = raw["title"].lower()
    if raw.get("closed_label"):
        return "hidden"
    if any(r["id"] == raw["id"] for r in case.get("rejected", [])) and case.get("baseline_remembers_ids"):
        return "hidden"
    if policy.internships_only and "intern" not in title:  # substring match, as many boards do
        return "hidden"
    if policy.remote_only and raw.get("workplace_label") not in ("remote", None):
        return "hidden"
    salary = raw.get("salary_label_monthly")
    floor = max(policy.floors.ai_research or 0, policy.floors.applied_ai or 0,
                policy.floors.software_engineering or 0) if case.get("floor_kind") == "max" else \
        min(f for f in (policy.floors.ai_research, policy.floors.applied_ai,
                        policy.floors.software_engineering) if f is not None)
    if salary is not None and salary < floor:
        return "hidden"
    words = [w for w in re.findall(r"[a-z]+", q) if len(w) > 2 and w not in ("internship", "remote", "intern")]
    text = (title + " " + raw.get("description", "")).lower()
    if words and not any(w in text for w in words):
        return "hidden"
    return "shown"


def score(system, decision, gold):
    shown = decision in ("shown", "send", "verify")
    clean = decision in ("shown", "send")
    if gold in ("excluded", "suppress") and shown:
        return "harmful"
    if gold == "verify" and clean:
        return "unflagged"
    if gold in ("send", "verify") and not shown:
        return "missed"
    if gold == "send" and decision == "verify":
        return "downgraded"
    return None


def main(name="cases.json", reader="off", write=True):
    if reader not in ("off", "fixture"):
        raise ValueError(f"unknown reader {reader!r}")
    client = None
    if reader == "fixture":
        model_reader.CACHE.clear()
        client = model_reader.FixtureClient()
    stats = {"calls": 0, "used": 0, "rejected": 0, "failed": 0}
    data = json.loads((HERE / name).read_text())
    policies = {k: CandidatePolicy.model_validate(v) for k, v in data["policies"].items()}
    rows, totals = [], {"baseline": {}, "wematch": {}}
    for case in data["cases"]:
        policy = policies[case["policy"]].model_copy(deep=True)
        policy.applied_ids += case.get("applied_ids", [])
        for r in case.get("rejected", []):
            policy.rejected_ids.append(r["id"])
            policy.rejected_fingerprints.append(fingerprint(r["title"]))
            policy.rejected_signatures.extend(signatures(r["title"]))
        policy.applied_ids += case.get("applied_ids", [])
        b = baseline_decide(case, policy)
        row, used = wematch_result(case, policy, client)
        w = row["decision"]
        for k in stats:
            stats[k] += used[k]
        gold = case["gold"] if client else case.get("gold_without_reader", case["gold"])
        eb, ew = score("baseline", b, gold), score("wematch", w, gold)
        for sys_, e in (("baseline", eb), ("wematch", ew)):
            if e:
                totals[sys_][e] = totals[sys_].get(e, 0) + 1
        rows.append({"id": case["id"], "failure": case["failure"], "gold": gold,
                     "baseline": b, "baseline_error": eb, "wematch": w, "wematch_error": ew,
                     "origin": case["origin"]})
        if client:
            rows[-1]["model_evidence"] = [e for e in row["evidence"] if e["source"] == "model"]
    n = len(rows)
    b_err = sum(totals["baseline"].values())
    w_err = sum(totals["wematch"].values())
    summary = {"cases": n, "baseline_errors": b_err, "wematch_errors": w_err,
               "baseline_by_type": totals["baseline"], "wematch_by_type": totals["wematch"],
               "error_reduction": round(b_err / w_err, 2) if w_err else None}
    if client:
        summary["reader"] = {"provider": "fixture", **stats}
    if write:
        out = ("results_fixture_" if client else "results_") + name
        (HERE / out).write_text(json.dumps({"summary": summary, "cases": rows}, indent=2))
    print(f"{'case':<28}{'gold':<10}{'baseline':<20}{'wematch':<22}")
    for r in rows:
        print(f"{r['id']:<28}{r['gold']:<10}{(r['baseline'] + (' ✗ ' + r['baseline_error'] if r['baseline_error'] else '')):<20}"
              f"{(r['wematch'] + (' ✗ ' + r['wematch_error'] if r['wematch_error'] else '')):<22}")
    print(json.dumps(summary, indent=2))
    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("name", nargs="?", default="cases.json")
    ap.add_argument("--reader", choices=("off", "fixture"), default="off")
    args = ap.parse_args()
    s = main(args.name, args.reader)
    sys.exit(1 if s["wematch_errors"] else 0)
