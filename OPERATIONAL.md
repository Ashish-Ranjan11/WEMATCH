# Registry-backed recommendation gate

The previous unified replay used temporary stores and did not affect a candidate's next ranking. `/api/operational/rank/{candidate}` now reads stored candidate configuration, latest reviewed per-source snapshots, canonical vacancy links and confirmed role feedback on every request. The old `/api/rank` remains a backward-compatible synthetic baseline; it has not been replaced. This path handles remote India only. All data in the seeded scenario is synthetic; it is not an A/B test against Elip.

## Quick start (local only)

```sh
python -m pip install -r requirements.txt
python -m pytest -q
python operational_benchmark.py
python seed_operational_demo.py /tmp/wematch-demo-1
export WEMATCH_LIFECYCLE_DB=/tmp/wematch-demo-1/identity.sqlite
export WEMATCH_FEEDBACK_DB=/tmp/wematch-demo-1/feedback.sqlite
export WEMATCH_HISTORY_DB=/tmp/wematch-demo-1/history.sqlite
export WEMATCH_OPERATIONAL_DB=/tmp/wematch-demo-1/reviews.sqlite
python -m uvicorn app:app --host 127.0.0.1 --port 8001
```

Open http://localhost:8001/operational; candidate `demo`. Swagger at `/docs` exposes approval and update APIs. Seed script refuses nonempty directories. The demo records the before/after states in `results.json`; the UI reads the current persisted after-state, not that JSON. To repeat with fresh timestamps use a new empty directory. To reverse an application state or role rule use the existing lifecycle or feedback APIs with current revision, explicit reason and approval. Ranking is recomputed on the next request.

## Data contracts

1. Register a source with `/api/lifecycle/register`, optionally link a reviewed alias to its canonical vacancy. Get the deterministic portal/external-ID key through `/api/operational/source-key`.
2. Approve a candidate config with `/api/operational/config` (intent, role-specific pay floors, evidence freshness budget; revision and approval required).
3. Use `/api/timeline/extract` or `/api/lifecycle/duties` to propose facts/classification using the optional local Ollama model. Review them before saving with `/api/operational/evidence`: snapshot ID must match the source key, source and origin must match registration, exact quotes must be present. Current duties must be approved again with a new snapshot. Exact quote presence is not proof of factual entailment.
4. Use feedback and lifecycle APIs for candidate-approved changes. GET `/api/operational/rank/{candidate}` returns distinct canonical vacancies, a decision trace and an eligible-only recommendation array. Disputed fresh evidence stays in verification; stale or unreviewed facts do not establish eligibility.

## Limitations

Remote India gate only, no onsite integration, no full start-date/graduation/authorization checks, no semantic embedding integration, lexical relevance score only, no autonomous monitoring, no live portal ingestion, no live LLM evaluation. Current snapshots are manually approved, not independently verified. Registry APIs have no authentication; run on localhost with synthetic data only. Separate SQLite stores do not provide cross-store atomic transactions; concurrency, large-scale retrieval, audit security and transactional consistency need further work. Source precedence is conservative: conflicting evidence is held for review, not automatically resolved. The freshness budget measures observation age, not guaranteed job availability. `eligible` means pass of implemented checks only. Browser page has HTTP route testing, not a browser interaction test in this release.
