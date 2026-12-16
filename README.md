# Wematch

A conversation-led recommendation reliability prototype. Candidate requirements become approved, persistent rules; opportunities are re-evaluated using recorded source evidence, candidate decisions and listing history.

## Start here

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q
python launch.py
```

Open http://127.0.0.1:8001. The launcher creates a synthetic demo registry on first run, under `~/.wematch/demo`, and preserves it on restart. For a fresh isolated demonstration, run `python launch.py --data-dir "$(mktemp -d)"`. No model download is required for the two explicit example commands. For broader feedback interpretation, run Ollama with `qwen2.5:3b` already installed. Model proposals require approval and may be wrong.

## One demonstration

1. Send: `For AI research internships I require at least ₹10,000 per month, but for software engineering internships I require ₹20,000 per month.` Approve. The ₹15,000 research role remains eligible; the ₹15,000 engineering role is excluded.
2. Send: `Never recommend sales internships.` Approve. A misleading AI title is suppressed based on reviewed duties, not its company.
3. Select ML Research Intern and mark it applied with a reason. Its two reviewed source aliases are suppressed as one vacancy.
4. Open Intelligence to inspect the stored preference revisions and original messages. Refresh or restart; the decisions persist.
5. For a listing change, open Source review tools and select Platform Engineering Intern. Capture an updated version of the same synthetic source, replacing `25000` with `5000`. Review the extracted change and supporting duties, then return to Conversation and refresh. The role moves from eligible to verify to excluded after review.

The main experience is Conversation, Opportunities and Intelligence. The previous lab screens remain internal debugging utilities. See [ENGINEERING_REPORT.md](ENGINEERING_REPORT.md) for problem evidence, experiments and limitations. See [WORKSPACE.md](WORKSPACE.md) for detailed source review and [RELIABILITY.md](RELIABILITY.md) for monitoring where present; [TRACK_POLICY.md](TRACK_POLICY.md) documents independent availability tracks.

## Deployment boundary

`launch.py` is local-only. The editable application lacks production authentication; do not expose it to the internet. The existing separate `public_demo:app` is a read-only controlled replay suitable for a public demonstration after deployment testing. It does not offer live job discovery or candidate write endpoints. This is an independent prototype, not an integration with an existing employer's production system.

## Existing-agent integration proposal

See [INTEGRATION_PROPOSAL.md](INTEGRATION_PROPOSAL.md). Run `python integration_replay.py` to reproduce the proposed post-retrieval policy gate on a supplied synthetic host match batch. The local API endpoint is `POST /api/integration/review`; see `data/integration_replay.json` for a complete example request and response. This preserves existing host ranking rather than replacing it. The editable local app is not authenticated and must not be deployed publicly.

## Founder-facing integration demonstration

`python -m uvicorn public_demo:app --port 8002` opens the configurable, isolated host decision replay. See [DELIVERY_DEMO.md](DELIVERY_DEMO.md) and [INTEGRATION_PROPOSAL.md](INTEGRATION_PROPOSAL.md). The local conversation workspace remains available via `python launch.py`.

## Public founder case study

Run `python -m uvicorn pitch_app:app --host 127.0.0.1 --port 8003` for one seven-question case study with recorded conversation excerpts, manually reviewed job evidence and live deterministic backend outcomes. The separate decision replay is at `/presentation`. Public routes are intentionally isolated from editable local state. The local Qwen tool workspace is available with `python -m uvicorn comparison_app:app --port 8004` after installing optional semantic dependencies and starting Ollama. No public cloud Qwen server or live market-wide job search is provided.

```bash
python -m pip install -r requirements-semantic.txt
ollama pull qwen2.5:3b
python -m uvicorn comparison_app:app --port 8004
```

The hosted demo uses bounded, manually reviewed captures (December 2026), lexical ranking and deterministic policies. The conversation is a replay, not an official Elip integration, and synthetic regression scenarios are labeled separately.
