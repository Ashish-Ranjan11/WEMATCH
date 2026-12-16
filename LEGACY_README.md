# WEMATCH

An independent, candidate-side recommendation audit prototype inspired by Elip's public job description. It is not affiliated with Elip and does not access or claim to improve its internal systems. It ranks jobs for a job seeker, not people for an employer.

## Run locally

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python benchmark.py
python -m pytest -q
uvicorn app:app --reload
```

Open http://127.0.0.1:8000 for the interactive audit or http://127.0.0.1:8000/docs for the API. Python 3.10+.

## Workbench

The responsive interface supports a configurable test profile, lexical/constraint-aware top-five comparison, filtered decision ledger, pinned-run comparison, requested-versus-observed constraint evidence, and JSON report export. Select India remote, pin the run, then choose US remote to see the geography-dependent recommendations change. The flexible-mode preset merely disables the remote-only filter; it does not check onsite work authorization. The three initial recommendable fixtures are not real vacancies.

The UI smoke test uses real API responses for three profiles but substitutes them into an offline browser; it does not verify a live deployment. To run it locally:

```sh
pip install playwright
python -m playwright install chromium
python scripts/ui_smoke.py
```

## Technical approach

- Token-count cosine similarity is the lexical baseline. The prototype combines this with explicit skill overlap (55% similarity / 45% overlap).
- Hard preference checks use three states: pass, conflict, unknown. Known conflicts are excluded; missing evidence is routed to a verification queue, rather than silently accepted.
- Each check emits requested and observed values. Matched skills are derived from the provided structured listing; the system does not invent qualifications.
- Only constraint-eligible jobs scoring at least 0.15 are marked recommendable. This floor and the weights are provisional, not learned or calibrated.
- API input uses structured preferences and ISO date validation. Ranking is deterministic and stateless; editing a preference recomputes all results.

## Controlled benchmark

15 hand-constructed synthetic listings, including geographical restrictions, missing data, unpaid jobs, graduation mismatches, early start dates and an unrelated sales role. Run `python benchmark.py` for reproducible output in `data/benchmark_results.json`.

| Metric | Lexical baseline | Constraint-aware order |
|---|---:|---:|
| Known conflicts in top 5 | 4 | 0 |
| Unknown constraints in top 5 | 1 | 1 |
| Constraint-eligible in top 5 | 0 | 4 |

The audit ordering includes all jobs, even if irrelevant or unverified; only the recommendable subset is for automatic recommendation. Three jobs qualify in this fixture. All 15 expected eligibility decisions match, and nine backend/API tests pass in the development environment. These are regression results on deliberately constructed cases; they do not establish accuracy or ranking improvement on real users, or comparison with Elip. No external data or LLM calls are used.

## Next engineering milestone

Create an independently labeled holdout of public listings with provenance, add a typed extraction layer for raw job descriptions and conversational preference changes, compare BM25 and semantic retrieval, measure ranking utility (nDCG, Recall@k), false exclusions, unknown rate and latency. Calibrate relevance weights and floor on development data; keep the final test set separate. Add API contract and deployment tests. Never treat an unknown geographic restriction as permission to work from a country.

## Public deployment

A Dockerfile is included. Build with `docker build -t wematch .` and run `docker run --rm -p 8000:8000 wematch`. The demo does not need secrets. A live hosting URL and GitHub publication are not included. Verify deployment and avoid sending any real personal data to the demo.

Public context: https://tryelip.ai/ and https://www.ycombinator.com/companies/elip-ai/jobs/Z3IDeCh-software-engineer-intern-6-months-ppo-opportunity

## Expanded QA workbench

`python audit_benchmark.py` executes 432 combinations of remote mode, geographic permission, compensation, graduation year and start date. Expected decisions are declared by axis, not sampled from the production system. It also computes nDCG@5 and Recall@5 on three manually assigned relevant synthetic jobs. The fixture intentionally contains difficult conflicts; the resulting perfect audited scores are not generalizable. The four source-linked public listings are manually structured, not an independent holdout or live feed. Source notes distinguish conditional remote work from unconditional remote work.

- `POST /api/audit`: accepts a ranked list with structured factual claims and checks it against the selected snapshot and profile. Unknown, unsupported, contradicted, duplicate and missing-listing findings block the configured gate. Exact structured equality is not natural-language entailment. The gate does not certify ranking quality, fairness or production readiness.
- `POST /api/preferences`: applies explicit typed preference changes without deleting untouched constraints. This is not natural-language preference extraction or persistent agent memory.
- `POST /api/public-rank`: evaluates four public YC listing snapshots, with source URLs and notes. The interface includes a source-linked pilot and an editable external-output JSON audit.
- GitHub Actions workflow runs tests and both benchmarks on push and pull request; not yet executed on GitHub.

Limitations: no real Elip outputs, LLM calls, embeddings, independently annotated holdout, production throughput tests, fairness audit, or hosted deployment. A conditional remote role is routed for verification; onsite authorization is not checked. The current relevance floor and weights are heuristic. Use the audit as a candidate-side developer test harness, not automated hiring screening. The browser test replays API responses offline.
