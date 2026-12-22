"""Collect listings from every board in data/sources.json and store them.

    python ingest.py                 # all boards
    python ingest.py --only lever    # one source type

Runs on a schedule in GitHub Actions (see .github/workflows/collect.yml).
A board that fails is logged and skipped; its listings are left alone rather
than being marked closed, so one bad request can't wipe a company.
"""
import argparse
import json
import sys
import time
from pathlib import Path

from collectors import FETCHERS
from listing_facts import extract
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


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=sorted(FETCHERS))
    args = ap.parse_args()
    result = run(args.only)
    sys.exit(1 if result["boards_ok"] == 0 else 0)
