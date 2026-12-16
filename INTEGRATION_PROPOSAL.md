# WEMATCH — Proposed Elip recommendation reliability integration

Independent engineering prototype; no access to Elip's source code, private APIs or production metrics. The observations below come from candidate-supplied product conversations. These are product capability gaps and observed explanation weaknesses, not security vulnerabilities.

## Integration boundary

Elip retains candidate experience, job ingestion, retrieval, host ranking and delivery. After retrieval, its proposed integration sends candidate ID and ranked source IDs, scores and original reasons to `POST /api/integration/review`. WEMATCH reads its reviewed evidence registry and approved candidate policy, returns `send`, `verify`, `exclude` or `suppress` for each pick, preserves host scores and order, and provides an evidence-linked reason. Unknown sources are routed to verification, never added as matches. Host order and scores are not changed at this boundary; the API now returns optional bounded heuristic soft-feedback score advice. The host chooses whether to apply it. In a pilot, the host would need to supply normalized identities, source evidence, candidate consent and policy updates. No vendor connection is required for the local replay.

## Coverage and limitations

| Candidate-facing issue | Prototype mechanism | Remaining limitation |
|---|---|---|
| Rejected external opportunities may recur; reasons cannot be guaranteed to persist | SQLite candidate–canonical-vacancy state and reasons; suppression on subsequent requests | Identity resolution depends on reviewed aliases; no live host data |
| Technical role exclusions not available as formal filters | Reviewed responsibility classification and approved role-level exclusion | Local compact classifier scored 6/8 on development cases; no autonomous enforcement of unreviewed labels |
| Distinct stipend rules cannot become separate formal filters | Approved per-role pay floors; numeric comparison; unknown or disputed pay routes to verification | Bounded natural-language parser; unknown role or exchange rate needs review |
| No change history or automatic alerts | Versioned snapshots, registered Greenhouse polling, persistent review inbox and ranking invalidation | Mocked network integration verified; running worker and registered sources required; no external push/email alerts |
| Cannot compare multiple external portals | Reviewed canonical identity links and conflict handling | No automatic cross-portal discovery or validated entity-resolution accuracy |
| Rejection feedback cannot become durable ranking preference | Approved hard/soft feedback rules, recorded provenance, local operational reranking | Heuristic scores, not learned personalization; host review API retains host scores and returns advisory score adjustments |
| Onsite timing mentioned in remote explanation | Separate track evaluation, replacement delivery reason and preserved original host reason | Observed explanation weakness, not proof that Elip ranked incorrectly; overseas discovery not implemented |
| Incomplete preference audit history | Original approved messages, revision IDs and recorded timestamps | Not a full migration of historical host preferences |
| Listing accessibility is not application-open evidence | Explicit evidence and coverage checks; verification state | Independent live application-status verification not demonstrated |

## Reproduce the proposed integration

```bash
python -m pip install -r requirements.txt
python -m pytest -q
python integration_replay.py
```

The replay runs with fresh temporary SQLite stores and six ranked synthetic host picks. It applies an approved salary rule and sales exclusion, reopens the database, then records an application. Results in `data/integration_replay.json` contain the original host picks, unchanged scores, decision reasons, evidence, counts and all ten assertions. Additional underlying workflows demonstrate pay policy, separate availability tracks and a mocked listing update.

| Delivery state | Before new rules | After rules | After application |
|---|---:|---:|---:|
| Send | 4 | 2 | 1 |
| Verify | 1 | 1 | 1 |
| Exclude | 0 | 1 | 1 |
| Suppress | 1 | 2 | 3 |

Baseline already uses WEMATCH with initial policies; it is not measured Elip production behavior. In this replay the approved policy prevents two additional deliveries, and recording an application suppresses its recognized aliases. The genuinely technical opportunity at the same employer is retained. The repair removes the unrelated June restriction from the passing remote explanation. Ten of ten assertions passed. The full software suite passed 196 tests in the build environment. These results demonstrate specified behavior, not real-world precision or recall.

## LLM experiments

User-reported live Qwen 2.5 3B measurements, same 24 synthetic semantic development cases: exact matches 4/24 → 13/24; valid outputs 16/24 → 23/24; responsibility classification 0/8 → 6/8. The eight explicit fact cases went from 0/8 original LLM exact to 1/8 grounded LLM and 8/8 bounded deterministic control. The deterministic parser was developed with knowledge of those cases. A further 16-case stress suite exposed four false eligibility decisions; a conservative review guard reduced these to zero on that development set, retaining only one of two eligible roles. Raw local inference reports have not been supplied. Approval remains essential. See ENGINEERING_REPORT.md for details.

## Production pilot and hiring alignment

Week 1: replay real, consented wrong-match or weak-reason reports, begin with independent track explanation repair. Day 30: own durable rejection or conditional preference feature; validate candidate isolation and measure recurrence, false suppression and recall. Day 60: integrate the gate in shadow mode after existing retrieval, compare policy violations, eligible recall, duplicate suppression, review workload, latency and cost using independently labelled samples before shipping. Day 90: route candidate feedback to regression cases and weekly release checks; preserve exact evidence and version history. Scale, authentication, tenancy authorization, data retention/deletion, external alerts, live source reliability and production metrics remain pilot requirements. Do not expose the editable local app publicly. No claim of completed production integration or security audit.

## Interactive delivery replay

Run `python -m uvicorn public_demo:app --port 8002` for the isolated, configurable host-batch replay. See DELIVERY_DEMO.md for scope, actual results and new tests. The current build passes 199 software tests.
