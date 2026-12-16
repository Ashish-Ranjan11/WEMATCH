# WEMATCH — release candidate

This cumulative patch is for the existing WEMATCH_EVALUATION/wematch directory. It includes the grounded extraction, deterministic control and robustness patches, plus the operational evidence gate and a separate read-only public demo. Existing live benchmark reports are not overwritten.

## Run

```sh
unzip -o ~/Downloads/WEMATCH_release_candidate_patch.zip -d .
python -m pytest -q
python -m uvicorn public_demo:app --host 127.0.0.1 --port 8002
```

Open http://localhost:8002 and click Run engineering replay. The replay computes the original six synthetic vacancy decisions, then introduces a previously unreviewed closure statement and runs the same operational ranking engine again. No Ollama service or external API is needed for this reviewed-data demo. The cached result is generated once per process from a temporary isolated database. The demo does not expose the private workbench routes, write methods or interactive API docs. The private workbench is still unauthenticated and must not be exposed publicly.

Deploy only `public_demo:app` (or build with `docker build -f Dockerfile.public -t wematch-demo .` from a clean checkout; ensure local reports, databases, secrets and virtual environments are excluded). Public demo uses synthetic data only and no live Elip API. No automated source crawling or notification delivery. The evidence guard checks explicit contradictions and coverage of reviewed quotations, not semantic entailment. It may abstain unnecessarily, and cannot guarantee accuracy of a reviewer or an LLM. Live Qwen semantic performance is still poor. No production readiness or Elip A/B improvement claim is supported.
