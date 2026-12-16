# Host decision replay

Run `python -m pip install -r requirements.txt`, `python -m pytest -q`, then `python -m uvicorn public_demo:app --port 8002`. Open http://localhost:8002. This is the founder-facing executable integration demo; `launch.py` remains the local private candidate workspace. The public app does not mount private routes. Its POST `/api/delivery/replay` accepts only five bounded scenario controls, creates temporary synthetic stores, approves selected actions, reopens the stores, and returns actual before/after host review results. No user records or external systems are modified. Do not expose the private app publicly.

## What is shown

- Change the research and software stipend floors independently, and toggle the role-level sales exclusion. Host scores and ordering remain intact.
- Mark the research vacancy applied or rejected; its reviewed aliases are suppressed without removing another distinct vacancy at that employer. Reasons persist across database reopen.
- Prefer model research: the host review now returns optional `feedback_advice` with the approved rule, evidence, revision, bounded heuristic delta (+/-0.15) and clipped suggested score. The host's original score/order remain unchanged. No learned ranking model or claim of improved production relevance.
- Inspect each original reason and source evidence, including the corrected remote explanation; open the full request/output contract and approval history.
- Inspect the simulated monitoring transition (eligible -> verify -> excluded), preserving both snapshots. The additional evidence scenarios are available at `/legacy-replay`.

Default run: six synthetic host picks, initial decisions 4 send / 1 verify / 0 exclude / 1 suppress; revised decisions 2 send / 1 verify / 1 exclude / 2 suppress. A rejection changes the revised send count to 1. Initial decisions already use WEMATCH's initial policy, not Elip production behavior. The actual default response is saved as `data/delivery_replay_results.json`.

Validation: 199 automated software tests passed in the build environment. Chromium desktop/mobile controls exercised using an offline browser-to-FastAPI bridge because ordinary browser navigation is blocked. This checks rendered interaction and actual API responses, not public deployment or live network navigation.

## Open engineering limitations

Live compact LLM exact-match 13/24 (54.17%) on user-reported synthetic development experiments, not production accuracy. The demo uses approved classifications, explicit policy grammar and no live inference. Independent real-listing evaluation, automated cross-portal discovery, live employer monitoring, external alert delivery, host data adapters and production security/scale remain open. The host review endpoint ranks its reviewed registry before extracting the supplied subset; indexing and batch-scoped processing are needed at scale. No private Elip access, integration or permission is claimed.
