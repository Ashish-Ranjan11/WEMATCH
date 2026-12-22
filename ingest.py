"""Collect listings from every board in data/sources.json and store them.

    python ingest.py                 # all boards
    python ingest.py --only lever    # one source type
    python ingest.py --model-pass    # read stored listings the rules couldn't settle
                                     # with the model reader (needs WEMATCH_READER)

Runs on a schedule in GitHub Actions (see .github/workflows/collect.yml).
A board that fails is logged and skipped; its listings are left alone rather
than being marked closed, so one bad request can't wipe a company.
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

from collectors import FETCHERS
import model_reader
from listing_facts import extract
from security import scrub_surrogates
from store import Store

SOURCES = Path(__file__).resolve().parent / "data" / "sources.json"


def run(only=None, store=None, sources=None, fetchers=FETCHERS):
    store = store or Store()
    sources = sources if sources is not None else json.loads(SOURCES.read_text())
    totals = {"boards_ok": 0, "boards_failed": 0, "new": 0, "changed": 0,
              "unchanged": 0, "closed": 0, "reopened": 0}
    for src in sources:
        if only and src["source"] != only:
            continue
        label = f'{src["source"]}/{src["board"]}'
        try:
            items = fetchers[src["source"]](src["board"], src["company"])
            # a feed with a broken \ud800 escape must not break the database write
            items = scrub_surrogates(items)
        except Exception as exc:  # network, 404, bad JSON
            store.board_failed(src["source"], src["board"], exc)
            totals["boards_failed"] += 1
            print(f"{label}: failed ({exc})", file=sys.stderr)
            continue
        counts = store.upsert_board(src["source"], src["board"], items, extract)
        totals["boards_ok"] += 1
        for k, v in counts.items():
            totals[k] += v
        print(f"{label}: {len(items)} listings {counts}")
        time.sleep(1)  # be polite to the job board APIs
    print(json.dumps(totals))
    return totals


# the reader is asked about every field a strict candidate could care about
# (a floor on every track, so pay always matters)
STRICT = {"candidate_id": "model-pass", "remote_only": True, "internships_only": True,
          "floors": {"ai_research": 1, "applied_ai": 1, "software_engineering": 1, "other": 1}}


KEY_FOR = {"groq": "GROQ_API_KEY", "gemini": "GEMINI_API_KEY"}


def _no_reader_message() -> str:
    name = os.environ.get("WEMATCH_READER", "").strip().lower()
    if name in KEY_FOR and not os.environ.get(KEY_FOR[name]):
        return f"model pass: WEMATCH_READER is {name} but {KEY_FOR[name]} is not set"
    if name and name != "off":
        return f"model pass: unknown WEMATCH_READER {name!r}; use groq, gemini or fixture"
    return "model pass needs WEMATCH_READER set to groq, gemini or fixture"


def model_pass(store=None, client=None, limit=200):
    """Run the model reader over open listings where the rules left a field
    unknown, and save the verified facts under facts["model"].

    Listings that already have a model reading are skipped; a changed listing
    gets fresh rule facts on its next collection, which drops the old reading.
    """
    from layer import CandidatePolicy, Opportunity, apply_model_facts, listing_to_pick, _read_listing

    store = store or Store()
    client = client or model_reader.client_from_env()
    if client is None:
        raise SystemExit(_no_reader_message())
    session = model_reader.ReaderSession(client, limit=limit)
    policy = CandidatePolicy(**STRICT)
    totals = {"checked": 0, "asked": 0, "saved": 0}
    for row in store.open_listings():
        facts = row["facts"]
        if "model" in facts or not row.get("description"):
            continue
        totals["checked"] += 1
        pick = listing_to_pick(row)
        o, notes, info, rule_facts = _read_listing(Opportunity.model_validate(pick))
        asked = model_reader.fields_to_read(o, rule_facts, policy)
        if not asked:
            continue
        if session.stats["calls"] >= session.limit:
            break
        totals["asked"] += 1
        found = session.facts_for(o.title, o.description, asked)
        _, evidence, reasons, _ = apply_model_facts(o, found, asked, rule_facts, notes, info)
        session.stats["used"] += len(reasons)
        filled = {e["field"]: e["value"] for e in evidence if e["field"] in asked}
        if not filled:
            continue
        facts["model"] = {**filled, "evidence": [e for e in evidence if e["field"] in filled],
                          "model": session.model}
        with store.tx() as db:
            db.execute("UPDATE listings SET facts=? WHERE id=?", (json.dumps(facts), row["id"]))
        totals["saved"] += 1
    totals.update(session.stats)
    print(json.dumps(totals))
    if totals["calls"]:
        print(f"model pass: {totals['calls']} model calls, {totals['failed']} failed, "
              f"{totals['saved']} listings saved", file=sys.stderr)
    return totals


def all_calls_failed(totals: dict) -> bool:
    return totals.get("calls", 0) > 0 and totals.get("failed", 0) >= totals["calls"]


if __name__ == "__main__":
    import envfile
    envfile.load()
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=sorted(FETCHERS), help="collect from one source type only")
    ap.add_argument("--model-pass", action="store_true", help="run the model reader over stored listings")
    ap.add_argument("--limit", type=int, default=200, help="most model calls in one --model-pass")
    args = ap.parse_args()
    if args.model_pass:
        totals = model_pass(limit=args.limit)
        # every call failing is a bad key or a dead provider, not "nothing to do"
        sys.exit(1 if all_calls_failed(totals) else 0)
    result = run(args.only)
    sys.exit(1 if result["boards_ok"] == 0 else 0)
