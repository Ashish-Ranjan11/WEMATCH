# WEMATCH: founder demonstration

Run `python -m pytest -q`, then `python -m uvicorn public_demo:app --host 127.0.0.1 --port 8002`. The public app is read-only and uses disposable synthetic SQLite registries; it exposes no operational write routes. Click Run engineering replay. The API caches one replay per process. Every outcome is computed by the same operational ranker, not hardcoded in the browser. Demo-specific expected labels are used solely for evaluation.

## Reproduction and claims

- Six existing vacancy lifecycle and feedback scenarios.
- Two salary policy scenarios (same INR 15,000 stipend, different role thresholds).
- Four separate availability scenarios (remote immediate, onsite June, onsite July, unknown authorization).
- One mocked Greenhouse monitoring and review transition (eligible → verify → excluded).
- One uncovered closure statement (eligible → verify).
- 180 Python tests passed in the development environment. Desktop and mobile Chromium rendering and interaction tested with the actual TestClient API payload injected as a fetch fixture; live browser localhost navigation is blocked in this environment. This is not a deployed browser end-to-end test.
- `data/founder_replay_results.json` is a captured backend response. `GET /api/replay` calculates the actual response on the first request.

## Limitations

Independent prototype, not affiliated with Elip. Observed limitations are from conversations and are not proof of internal implementation. Synthetic vacancies and mocked monitoring are not real job listings. No live job discovery, external push/email notifications, or public multi-user write access. The public replay uses reviewed evidence, not live LLM proposals. Developer-reported local Qwen benchmark improved semantic exact matches from 4/24 to 13/24, still insufficient for autonomous preference changes. The individual local inference reports have not been received; do not claim independently verified model accuracy. The deterministic parser matched 8/8 original development cases but requires review for unfamiliar language. Production scale and live source transport remain unverified. 

For the original engineering workbench, run `python -m uvicorn app:app --host 127.0.0.1 --port 8001`. Do not expose this unauthenticated private interface to the internet. Use `Dockerfile.public` for a read-only demonstration deployment. Keep your actual local benchmark JSON reports and candidate databases outside the public deployment. 
