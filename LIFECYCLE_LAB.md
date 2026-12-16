# WEMATCH Lifecycle Lab

Observed from the user-supplied Elip conversation: external listings cannot reliably be marked applied or permanently rejected across future searches; rejection reasons cannot reliably be persisted; cross-portal identity comparison unavailable. The same transcript also reports that role responsibility exclusions cannot be formal saved filters. These are user-facing observations, not internal architecture findings.

The lab separates source identity (portal + external ID) from a canonical vacancy and candidate-specific application state. Requisition evidence is reviewed; even a matching requisition does not automatically link records. A reviewer can link a newly encountered source to a known vacancy with a reason. Conflicting requisition IDs or provenance cannot be linked. Existing independent records cannot be silently merged or reassigned. Candidate decisions are append-only via this API, scoped by local candidate ID, and guarded by expected revision. Explicit reversal creates a new event. A different candidate remains unaffected. Only reviewed aliases inherit suppression. The output is an API-level suppression decision, not yet wired into the older ranking API. The lab records identity-link reasons in SQLite; only candidate decision history is exposed in this UI.

Duty classifier: optional Ollama structured-output adapter proposes research/technical engineering/nontechnical sales or marketing/mixed/unknown based on listing text. Exact quote validation does not establish entailment; human review is required. Proposals are not automatically saved or used to exclude a job. No actual model inference measured. Fixtures demonstrate sales work under an AI title vs technical work for a marketing company. No external source scraping or live duplicate matching. Candidate ID is a local demonstration namespace, not authentication. Do not expose the unauthenticated app with private data. The databases are excluded from Git. No actual application is submitted by an applied status.

Install after Incident Lab (Timeline Lab can also be installed using the same combined patch):

```
python install_timeline_lab.py
python install_lifecycle_lab.py
python -m pytest -q
python timeline_benchmark.py
python lifecycle_benchmark.py
python -m uvicorn app:app --port 8000
```

Open `/lifecycle-lab` and `/timeline-lab`. Choose the first Demo ML Labs listing and register independently. Enter a reason, set it rejected. Select the second listing (different portal/title, same synthetic requisition), inspect suggestions, enter a linking reason, and approve the link. Both sources are suppressed. Register the third listing with a distinct requisition independently; it stays active. Register the fourth without a requisition independently; it stays active. Reload to inspect persistence and history. Use a new candidate ID to check state isolation. Actual company examples are transcript summaries only; the user's prompts about applying/rejecting were hypothetical. Do not label real jobs as applied or rejected unless those actions were actually taken.
