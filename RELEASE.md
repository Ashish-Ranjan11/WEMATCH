# WEMATCH — Elip engineering case study

Run `python -m pip install -r requirements.txt`, `python -m pytest -q`, then `python -m uvicorn app:app --port 8000`. Open `/demo` for the unified replay. Existing labs remain accessible. The demo uses isolated temporary databases and recorded proposals; it does not contact Elip or an LLM. The individual labs support local Ollama adapters, which require separate live validation. No live vacancy ingestion, monitoring scheduler, authenticated multi-user deployment or production integration is claimed.

## Evidence and limitations
Eight listings are structured from the candidate's conversation with Elip, not independently verified. Historical changes, aliases and role feedback examples are synthetic. The demo replays the remote/onsite explanation issue and reported limitations concerning durable filters, vacancy exclusions, source conflicts and historical changes. The integrated replay is a demonstration endpoint, not a replacement for the main ranking endpoint. Ninety automated tests passed in the build environment. Browser interactions were tested using offline replay of actual API responses; live navigation was blocked.

## Demo walkthrough
1. Eligibility: change the software stipend floor and rerun. Unknown open status is never a confirmed match.
2. Explanation repair: inspect the out-of-scope onsite condition.
3. Vacancy identity: observe reviewed aliases sharing a rejection without suppressing a different requisition.
4. Feedback rules: inspect the persisted, approved role-level exclusion and event history.
5. Change history: compare five constructed changes.
6. Source conflict: retain both claims for review.

Do not publish private candidate data or expose the unauthenticated lab endpoints on a public service. Use a read-only isolated demo deployment or add authentication first.
