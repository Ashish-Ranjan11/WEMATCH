# Goal coverage and counterfactual evaluation

## Observed product behavior
In the supplied December 16 conversation, a user requested quantization, GPU inference, distributed training and computer vision. Five displayed recommendations were subsequently acknowledged as unsupported for those goals. An older vaiu.ai AI Engineer role was later mentioned with adjacent inference responsibilities and preferred training/quantization knowledge; this is a lead, not a verified match. No conclusion about internal retrieval or ranking is made. Excerpts are transcript-derived and not independently verified.

## Implementation
- `goal_recovery.py`: bounded capability vocabulary and exact excerpts; distinguishes responsibility evidence, preferred skills, ambiguous/negative statements and adjacent work. Job title does not count as evidence. Supports an ANY-of-requested-capabilities interpretation, not all four required. Unknowns are not promoted.
- `POST /api/integration/goal-audit`: trusted local endpoint reads reviewed registry duties, applies existing integration delivery decisions and excludes previously shown canonical vacancies. Returns recovery source IDs only if relevance is supported and existing delivery policy says send. No profile mutation or host score modification. Current cap is 200 reviewed sources per request. The audit is rule-based, not general-purpose semantic entailment.
- `GET /api/delivery/goal-replay`: isolated public fixture; separate transcript excerpts and synthetic cases.
- `GET /api/delivery/counterfactual`: isolated salary-floor alternatives, each evaluated with unchanged other controls and identical synthetic host batch. No real preference change; no market-wide counts.
- Existing public demo adds two controls for these experiments. No new dashboard.

## Results
Transcript: 5/5 displayed cards lack evidence of the requested capabilities in the supplied excerpts. One older investigation lead; zero confirmed direct recovery matches. Synthetic: 3 supported recovery candidates, 2 leads requiring investigation; one displayed off-target role. These are relevance labels, not all hiring eligibility.
Counterfactual: baseline 2 sendable of 6. Lower research floor 10k -> 8k: still 2. Lower software floor 20k -> 15k: 3. Tests separately verify policy and application-history gate on a registered synthetic GPU inference role.

## Limitations
Bounded regex vocabulary and simple clause heuristics, no independent relevance dataset, no automatic discovery, no current compensation/availability verification of transcript excerpts, no actual hypothetical profile re-ranking, no Elip API integration. The new browser controls were not browser-tested. Local API is not authenticated. Public demo serves only fixtures; not production service. 210 pytest tests passed in the authoring environment, including 11 new tests. Prior live model accuracy remains 13/24 on synthetic development cases.

Run `python -m pytest -q`, `python goal_replay.py`, then `python -m uvicorn public_demo:app --port 8002` and use the two controls under Goal coverage & missed opportunities.
