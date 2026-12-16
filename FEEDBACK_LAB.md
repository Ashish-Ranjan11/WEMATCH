# WEMATCH: feedback and provenance

## Observed product limitation
The supplied Elip conversation reports that rejection reasons and ranking preferences cannot be saved as permanent filters, source conflicts cannot be guaranteed to persist, and there is no complete timestamped preference audit trail. This is black-box transcript evidence, not an inspection of Elip internals.

## Proposed extension
A local structured LLM proposal or a manual proposal is previewed with its exact user quote. Explicit confirmation saves an append-only rule event in SQLite with candidate identifier, revision, server-recorded UTC time, full message and proposed rule. A revision check prevents stale writes. Clear events remove a rule from active state without losing history. A pure ranking adapter applies reviewed duty classifications, preserves role-level scope, and uses a fixed +/-0.15 soft score adjustment. Source comparison retains both supplied facts and quotations in its response; disagreements are never resolved automatically.

## Run
Install previous patches through Lifecycle & Timeline. Unzip this patch in the existing project, then run `python install_feedback_lab.py`, `python -m pytest -q`, and `python -m uvicorn app:app --port 8000`. Open `/feedback-lab`. Manual preview requires no additional model. For live extraction, start Ollama with `qwen2.5:3b` (or set WEMATCH_OLLAMA_MODEL). Review every proposal before approving.

## API
- GET /api/feedback/{candidate}: active rules and history
- POST /api/feedback/preview: candidate, revision, message, optional manual proposal
- POST /api/feedback/confirm: same proposal, token and approved=true
- POST /api/feedback/rerank: candidate and structured, reviewed ranking items
- POST /api/feedback/sources: two snapshots and reviewed same-vacancy confirmation

## Validation and limitations
85 tests passed on the assembled project (75 prior + 10 new). Tests use synthetic listings and manual proposals. Actual LLM inference and browser end-to-end behavior have not been verified. The quote check establishes provenance, not entailment. The ranking adapter is not wired into the main recommendation endpoint and relies on caller-supplied lifecycle status and reviewed classification. The role categories are coarse; they do not yet separately represent API-only vs model engineering within technical engineering. Soft weights are heuristic, not learned. The source comparison returns evidence but does not itself save new snapshots; use the existing timeline ledger for capture. No scheduler, automatic alerts, real cross-portal ingestion, authentication, multi-tenant security, or Elip integration exists. Use local demo identifiers only. The revision token guards accidental stale/changed previews, not authorization. Timestamp is when WEMATCH saves the rule, not when a historical conversation originally occurred.
