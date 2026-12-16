# WEMATCH reviewer workspace

The `/workspace` page is a local single-user review interface connected to the existing FastAPI app, SQLite vacancy registry, feedback store, evidence history and operational ranking engine. It is not a new ranking implementation and is not mounted by the read-only public demonstration. It uses fictitious example employers for the seed scenario; no real company listings are implied.

## Run from the founder demo build

```bash
unzip -o ~/Downloads/WEMATCH_workspace_patch.zip -d .
python -m pytest -q
DEMO_DIR=$(mktemp -d)
eval "$(python workspace_seed.py "$DEMO_DIR")"
export WEMATCH_SEMANTIC_ADAPTER=compact
python -m uvicorn app:app --host 127.0.0.1 --port 8001
```

Open http://127.0.0.1:8001/workspace. Initial workspace is `demo`; the seed script refuses a nonempty directory. Preserve the printed database directory/environment to reopen the same state. Ollama is optional except for model-assisted classification/feedback.

## Reproducible interaction

1. Preview the prefilled salary message, then approve: the ₹15,000 software role changes to excluded while the ₹15,000 research vacancy remains eligible.
2. Select ML Research Intern, record an application with a reason. Both reviewed aliases are represented by the same vacancy and become suppressed.
3. Enter `Never recommend sales internships.` and request model interpretation, or explicitly select a role-level exclusion in the manual controls. Review before approving. The sales vacancy is suppressed; unrelated engineering remains eligible.
4. Import a supplied source. Extract facts, review the duty class and exact quote, optionally link a reviewed alias, then approve. The new registry entry is evaluated by the same operational engine. Re-importing an existing source is refused; updates use the existing monitoring/capture-review flow.
5. Inspect the source evidence, decision revisions and monitoring inbox. The inbox reads the existing worker's events; it does not itself fetch or start polling.

## Validation and limits

182 automated tests passed in the build environment, including API integration tests for the live local workflow and review gates. Browser controls for policy approval, lifecycle suppression and source import passed through a test bridge to the real ASGI app. Direct HTTP browser navigation was blocked by the execution environment. No live Ollama calls were made in this workspace test; model quality is unchanged from the user's previous benchmark. This is a local, unauthenticated tool: do not expose the private app to the internet. Source import uses bounded explicit-fact parsing and manual duty review, not automatic discovery or independent verification. SQLite stores remain separate; import is not a distributed atomic transaction. The existing monitor worker and track configuration remain available via the engineering endpoints; this page does not replace them. No actual third-party integration, deployment or email was performed.

## Closing the monitoring loop

The workspace now supports review of captures created by the polling worker and manually supplied source updates. Select Platform Engineering Intern, expand its source, click **Capture source update**, replace `25000` with `5000`, and confirm the same-listing observation. The actual ranker changes Eligible → Verify. Click **Review extracted changes**, select Engineering, enter exact duty evidence `Build model deployment software.` and `Requisition s303.` on separate lines, and approve. The ranker changes Verify → Excluded. Repeat with the initial text to restore eligibility. All three source observations remain in the ledger; previous reviews are not overwritten. Unknown fields cannot be made known by inventing evidence in this interface. The synthetic seed has no real employers or live job claims.

The update API checks both the prior observation timestamp and content hash; the review API recomputes the preview fingerprint against the latest capture. Five additional tests cover the transition, stale updates, missing confirmation, invalid quotations, duplicate reviews and public isolation. Full suite: 187 passing in the build environment. The browser smoke script uses real ASGI requests bridged to Chromium, not a deployed network connection. Manual capture does not fetch a real listing or prove authenticity; supplied source text must be verified by the reviewer. Separate SQLite stores do not provide a cross-store transaction; this remains a local single-reviewer prototype. Do not expose the private workspace publicly.
