# WEMATCH — Conversation Memory & Match Regression Lab

## Scope
Independent feature prototype inspired by Elip's publicly described engineering internship: correct poor matches, own a feature, write an eval. It does not use Elip's code, conversations, private data or production output. No claim is made that Elip lacks these capabilities.

## Run
Apply this patch at the inner WEMATCH project directory containing `app.py`, `matcher.py`, `data/jobs.json` and `requirements.txt`. It replaces `app.py` and `static/index.html` from the original QA release to register the new router and link; inspect any local changes before replacing. Other files are additive. Compatible with the previously supplied semantic patch, which remains separate.

```sh
python -m pytest -q
python memory_benchmark.py
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Visit `http://127.0.0.1:8000/memory-lab`. Select **Scripted demo (no LLM)**, load each example, propose an edit, review the quote, then confirm or reject. Export the event history and decision trace. No new Python dependencies are needed.

## Real local LLM mode (optional)
Install Ollama for macOS from https://ollama.com/download. Make sure its local server is running. The default model tag is `qwen2.5:3b` (download required); another locally installed chat model can be selected with `WEMATCH_OLLAMA_MODEL`. Model size, performance and hardware compatibility vary.

```sh
ollama pull qwen2.5:3b
export WEMATCH_OLLAMA_MODEL=qwen2.5:3b
python memory_benchmark.py --provider ollama
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Choose Local Ollama in the memory lab. The server calls localhost:11434/api/chat with a Pydantic JSON schema; proposals must have exact message evidence and typed values. The model cannot call tools or write preferences directly. Confirmed edits are replayed deterministically. See https://docs.ollama.com/api/chat and https://docs.ollama.com/capabilities/structured-outputs.

## Evaluation interpretation
Eight authored conversation turns (not independent or representative), 18 manually specified decision assertions. Scripted proposals are gold fixtures, not LLM predictions. The stale baseline is the previous automatic shortlist re-evaluated under the current profile, not Elip. A zero refreshed conflict count follows configured hard constraints; it says nothing about recall, extraction accuracy, or production quality. The Ollama benchmark shadow-replays unconfirmed proposals to measure extraction separately; inspect each turn and the results file. Real model inference was not run by the authoring environment; transport tested against a mocked response. Evidence substring presence alone does not establish semantic faithfulness.

## Architecture and limits
Stateless demo API; confirmed event log lives in the page's memory and may be exported, but is not persisted across refresh. Revision hash catches a stale proposal against the supplied client state, not cross-client database concurrency. Confirmation is explicit in the UI, not authenticated server-side approval. Not production hardened; no auth, persistent storage, live feed or multitenancy. Conditional preferences such as distinct remote/onsite start dates are unsupported and should trigger a clarification. Local model may still misunderstand input: review every edit. The UI does not integrate semantic ranking; it uses the existing deterministic matcher. Separate semantic benchmark remains available.

## Browser smoke
Optional: install playwright and Chromium separately. Run `python scripts/memory_smoke.py`; set `CHROMIUM_PATH` if needed. Test loads HTML offline and bridges actual FastAPI TestClient responses, including proposal confirmation, rejection, undo, export and mobile overflow. This is not a hosted browser test.
