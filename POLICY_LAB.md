# WEMATCH Policy Lab

A narrow, independent contribution inspired by a user-supplied Elip transcript: the agent said it could not save a conditional research-versus-industry compensation rule as a formal search filter. This does not establish an internal architectural deficiency. The proposed policy gate is an executable, portable alternative to remembering that rule solely in conversation.

## Install
Extract this additive patch at the existing project root (the folder containing `app.py`). Run `python install_policy_lab.py`, `python -m pytest -q`, `python policy_benchmark.py`, then restart `python -m uvicorn app:app --port 8000`. Visit `/policy-lab`. No new dependencies. The installer appends a route registration only if absent. Review `git diff` before committing.

## Policy
The two tracks are alternatives (OR), not cumulative requirements (AND). Remote is available from India at any start date/duration; overseas onsite requires June 2027, 12 months, and confirmed authorization. Industry roles require compensation. Unpaid research is a manual-review exception, not an automatic pass. Missing or insufficient evidence remains unknown. Explicit amount requirement is configurable. Policy settings survive refresh via browser localStorage, and the API accepts structured policies and up to 500 structured jobs. Export includes policy and decision traces. The engine does not fetch or parse live postings; the supplied structured pay and location facts must be verified upstream. No graduation-year, freshness, relevance, or general hiring eligibility claim is made by this narrow gate; keep existing checks upstream/downstream. The UI and policy are not connected to Elip.

## Evaluation
Eight transcript-derived records, using the user-supplied agent responses as secondary evidence, not independently verified job descriptions; eight separate synthetic counterfactual cases. Tests are regression checks, not estimates of production accuracy. No live LLM is used in this deterministic policy layer. The earlier optional memory agent remains separate. Do not publish the raw conversation or candidate identifiers.
