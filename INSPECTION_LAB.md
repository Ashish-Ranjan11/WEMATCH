# WEMATCH / Incident Lab

## Problem and scope
Elip's public internship description emphasizes reproducing wrong matches, weak reasons, and candidate memory failures. The supplied transcript states conditional compensation rules cannot be saved as a formal filter (EL-001). It also mentions an onsite June start restriction when explaining a remote role (EL-002); this is a contextual warning, not a proven ranking defect. Elip's treatment of uncertain compensation is a positive control (EL-004). No access to Elip internals or verified source postings. Do not claim production improvement, a newly discovered security vulnerability, or a live Elip integration.

## Architecture
- `inspection_engine.py`: strict schemas for typed preference edits and eligibility claims; Ollama structured-output adapter; exact quote provenance checks; revision hash plus explicit confirmation; branch-specific deterministic claim audit and proposed reason.
- `inspection_routes.py`: compile, confirm, audit, fixtures endpoints.
- `static/inspection.*`: reviewable edit proposal, branch audit, JSON regression packet download.
- `data/inspection_cases.json`: four transcript-derived cases and five constructed cases. Expectations are authored development labels, not an independent holdout.
- `inspection_benchmark.py`: fixture and live extraction evaluation, with per-case errors and timings.

## Run
Install the preceding WEMATCH Policy Lab before this patch. From the project root containing app.py:

```sh
unzip -o ~/Downloads/WEMATCH_inspection_patch.zip -d .
python install_inspection_lab.py
python -m pytest -q
python inspection_benchmark.py
python -m uvicorn app:app --port 8000
```

Visit http://127.0.0.1:8000/inspection-lab. Fixture mode only supports the unedited recorded texts. Live mode uses local Ollama (no paid API key). Install Ollama if necessary, then `ollama pull qwen2.5:3b`. With Ollama serving locally, run:

```sh
export WEMATCH_OLLAMA_MODEL=qwen2.5:3b
python inspection_benchmark.py --provider ollama
```

The server must be restarted with the same environment variable for the UI. A failed model call produces an error rather than silently switching to fixtures. Local model runtime not exercised in the build environment. No dependency additions required.

## What the test proves
55 total project tests passed in the assembled project. 9/9 recorded replay cases passed; this checks the policy and audit plumbing using supplied extractions. The actual model must be evaluated separately. Quotation validation verifies the excerpt exists, not that a model's interpretation is correct. Claims are checked only against supplied structured facts. Missing claims do not establish correctness; repair is a deterministic draft limited to configured policy checks, not a verified job recommendation. Policy confirmation is session-local, not a server-side account store. The regression export is a draft packet; human reviewers must assign or confirm the expected outcomes before CI integration. API routes tested; browser UI has not been exercised end-to-end. No live data gathering or external integration included.

## Suggested next real product probes
With the user's own account and ordinary permitted product use, test new-session persistence, correction/revocation, mixed remote/onsite compensation rules, re-evaluation without prompting, and explanation traceability. Compare with transcript-derived inputs at the same point in time. Do not call a defect reproducible until you can demonstrate an expected-vs-actual difference under identical conditions. Do not scrape private endpoints or test other users' accounts.
