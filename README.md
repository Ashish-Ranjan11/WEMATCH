# WEMATCH

A decision layer for AI job agents. The agent finds the listings; WEMATCH decides which ones are actually safe to show a candidate, says why, and tells the agent what to check next when it can't decide.

[Live demo](https://wematch-3cpm.onrender.com) · [API docs](https://wematch-3cpm.onrender.com/docs) · [Case study](https://wematch-3cpm.onrender.com/case-study)

## Why I built this

I spent a few weeks using AI career agents for my own internship search. They were good at finding listings and bad at keeping what I told them. Roles I had rejected came back. Missing stipends were treated as fine. Separate pay expectations for research and engineering roles couldn't be saved at all, and a remote role got explained with an onsite June start date.

None of that is a retrieval problem. It's a memory and policy problem, so I pulled it out into its own layer that any agent can call before it shows a pick.

## What's new

- **Rectify.** `POST /v1/audit` takes what an agent already showed, applied to or hid, what it told the candidate, and the chat, and returns each mistake with the fix and, where there is one, the listing line behind it. Constraints the candidate said in chat but that never reached the saved policy come back as suggestions, never applied automatically. Details in [docs/rectify.md](docs/rectify.md).
- **Guard for open job sources.** `POST /v1/guard/search` searches unemployment.center and runs the results through the layer; `POST /v1/guard/rows` does the same for rows you already have from JobSpy or unemployment.center. A complete row can come back `send`; the missing job-board check is listed as a reason instead of blocking it.
- **Optional model reader.** Where the rules leave a fact unknown, a model can read the listing. A fact is only used if its quote is really in the listing and code can get the same value back out of the quote. Off by default; see [docs/reliability.md](docs/reliability.md#model-reader-not-blind).
- **API keys, tenants and rate limits** for `/v1` and `/mcp`. No key still works, as tenant `public`. See [docs/integration.md](docs/integration.md#keys-and-tenants).

## How it decides

Every pick gets one of four outcomes:

| Decision | When |
| --- | --- |
| `send` | Every rule the candidate set is met by a stated fact, from the listing text or from the pick's own fields (`pay`, `remote`, `location`, `applications`), and nothing it needs is missing. With no `description`, the pick's fields are all the layer has to go on, so `send` is only as good as what the agent sent |
| `verify` | Nothing conflicts, but a fact is missing. It is never guessed |
| `excluded` | A hard rule is broken: pay below the floor, onsite for a remote-only candidate, applications closed, work the candidate ruled out |
| `suppress` | The candidate already rejected it or applied. That role, and reposts of it, stay out of later batches |

A few rules about what counts as stated:

- **Remote.** A `remote: true` pick is only open to India when the `location` or the description says so. The location is read even when there's no description. Nothing about India means verify; a location like "Remote - US" or "Remote, United States" means `excluded` ("Remote only for people outside India").
- **Pay with only a maximum.** `pay: {"high": 25000}` reads as "up to ₹25,000". Below the floor it's `excluded`; otherwise it's verify with "Pays up to ₹25,000 a month; minimum not stated". The ceiling is never used as the stipend.
- **Open applications.** By default (`require_board_seen: true`) a pick with no `applications` value has to have been seen on the employer's own job board to be `send`; otherwise it's verify with "Not seen on the company's own job board recently". If your agent sends `applications: "open"`, that value is taken as stated, with either setting, but the decision's `freshness` is `"agent_reported"` and a reason says "Applications open according to the agent; not checked on the employer's job board". So only send `"open"` when your agent actually checked the employer's page. `freshness: "open"` is for listings this server saw on the employer's board itself (`/v1/search`). `"closed"` always excludes. With `require_board_seen: false` and no `applications`, the missing check is listed as a reason and doesn't hold the pick back. Details in [docs/integration.md](docs/integration.md#open-applications).

A `verify` isn't a dead end. The layer groups everything still unknown about a pick into a short plan: one drafted message to the employer covering all the open questions, a re-check of the source listing (which can run automatically), or a single question for the candidate that settles a rule for several picks at once. Plans are ordered by how well the pick fits.

Fit is scored separately from eligibility. Skills and job duties are mapped onto a small topic ontology (ML, research, data, agents, web, backend, DevOps), so "PyTorch" counts toward ML and a line like "no ML-specific duties" doesn't. MiniLM similarity can be switched on, but the hosted version leaves it off to stay small.

## Using it

### REST

```bash
curl -X POST https://wematch-3cpm.onrender.com/v1/evaluate \
  -H 'content-type: application/json' -d '{
  "policy": {"candidate_id": "c42", "remote_only": true,
             "floors": {"applied_ai": 15000},
             "interests": ["ml"], "skills": ["pytorch"],
             "excluded_topics": ["devops"]},
  "picks": [{"id": "job-7", "title": "Acme — ML Intern",
             "description": "Model training in PyTorch",
             "pay": {"low": 20000, "high": 25000}, "remote": null}]
}'
```

"ML Intern" lands in the `applied_ai` track (see below), so that's the floor the example sets. Titles work best as `Company — Role`: the layer reads the company from the part before the dash, which is how the drafted employer message gets to say "Hi Acme team".

| Endpoint | What it does |
| --- | --- |
| `POST /v1/evaluate` | Decisions, fit reasons and `next_actions` for a batch of picks |
| `POST /v1/explain/{id}` | One decision in plain language |
| `GET`/`PUT /v1/candidates/{id}/policy` | Read or save a candidate's requirements. GET adds `floor_sources`, so default floors show as defaults. PUT never touches the feedback lists (see below) |
| `POST /v1/feedback` | `rejected`, `applied`, `saved`, `skipped`, `opened`. A rejected or applied pick is suppressed from then on, along with reposts of the same role |
| `POST /v1/search` | Test feed: a plain keyword agent over the listings WEMATCH collects, with every pick run through the layer. If none of the query's words match a listing, `decisions` and `deliver` come back empty |
| `GET /v1/listings/stats` | How many listings are stored and when they were last collected |
| `GET /v1/sample` | A ready-made request using the five demo listings |
| `POST /v1/audit` | Audit an agent's past answer: per-item corrections, policy gaps from the chat, and the list it should have shown |
| `GET /v1/audit/sample` | A ready-made audit request with every kind of mistake in it |
| `POST /v1/guard/search` | Search unemployment.center (`query`, `location`, `limit` up to 50) and run the results through the layer |
| `POST /v1/guard/rows` | Run up to 100 rows you already have (`format`: `jobspy` or `unemployment_center`) through the layer |
| `GET /health` | `ok`, which database (`sqlite`/`postgres`), whether the model reader is on, listing count and last collection |

All `/v1` routes take an optional `X-API-Key` header. Without one the request runs as tenant `public`, limited to 120 requests a minute per client IP. With a key, policies and feedback belong to that key's tenant, and the limit is 600 a minute per tenant (keys of the same tenant share it). Over the limit you get `429 {"detail": "Too many requests, try again in N seconds"}` with a matching `Retry-After` header; bodies over 1 MB get 413. A 422 lists at most 20 errors in about 7.5 KB and echoes at most 200 characters of each bad input, so a huge request doesn't come straight back at you.

Picks can carry extra fields (`company`, `url`, anything your agent keeps); the layer ignores what it doesn't use. The nested `pay` object is still strict.

#### Tracks and default floors

Each pick is put in one of four tracks, and each track has its own stipend floor:

| Track | What lands there | Default floor |
| --- | --- | --- |
| `ai_research` | "Research" in the role title ("AI Research Intern", "ML Research Intern (LLMs)"), or research duties in the description | ₹10,000 |
| `applied_ai` | ML, AI or agent work that isn't research: "ML Intern", "Machine Learning Engineer Intern", "DS/ML Intern", and data science, MLOps, applied scientist and ML platform titles ("Data Science Intern", "Data Scientist", "MLOps Intern", "Applied Scientist Intern", "ML Platform Engineer"), Hindi AI/ML titles included | ₹10,000 |
| `software_engineering` | Software, SDE, backend, frontend, full stack, web, mobile, DevOps or platform titles, and anything with no ML or research signal | ₹20,000 |
| `other` | Only when the agent sends `"track": "other"` itself | none |

How a title lands: a `track` on the pick always wins. Otherwise the layer reads the role part of the title (after `Company — `) up to the first dash, bracket, comma or `|`, so "Software Engineering Intern – ML Platform" is `software_engineering` and "Applied AI Intern – Backend" is `applied_ai`. It checks for "research" first, then the data science, MLOps, applied scientist and ML platform titles, then software titles, then ML or agent words. "Data Science Research Intern" is still `ai_research`, and "Backend Engineer (MLOps)" is still `software_engineering` because the bracket isn't part of the main role. If the title says none of those, it falls back to the description, and then to `software_engineering`. Each decision returns the `track` it used.

A default floor is marked `floor_source: "default"` in the evaluate output (a top-level `floors` map and on each decision), in `floor_sources` on GET policy, and in explanations. A floor the candidate saved is `"saved"`. A pick in `other` with no floor set goes to verify with "No minimum stipend set for this kind of role". Details in [docs/integration.md](docs/integration.md#default-floors).

#### Saving a policy doesn't reset feedback

`PUT /v1/candidates/{id}/policy` (and `set_candidate_policy`) saves the floors, `remote_only`, `internships_only`, interests, skills and `excluded_topics`. It never touches the four feedback lists: `rejected_ids`, `rejected_fingerprints`, `rejected_signatures` and `applied_ids`. If a PUT body has them they're ignored and the stored ones are kept. They only change through `POST /v1/feedback`, so you can PUT the whole policy again every time the candidate changes something. Each list keeps its 500 most recent entries, without repeats; older ones drop off.

What suppression covers: the same id, the same role reposted under a new id (matched on the normalised title), and a repost with the same company and the same kind of work. A different role at the same company is not suppressed; it gets evaluated like any other pick.

The host's own order is kept in `host_rank`, so nothing is lost if the agent only wants the decisions.

### MCP

Agents that speak MCP get eight tools:

- `set_candidate_policy(candidate_id, policy)`: same as `PUT /v1/candidates/{id}/policy`. The arguments are `{"candidate_id": "c42", "policy": {"floors": {"applied_ai": 15000}, "remote_only": true}}`: the policy fields go inside `policy`, not next to `candidate_id`. A flat call fails with `policy: Field required`.
- `get_candidate_policy(candidate_id)`: the saved policy with `floor_sources`, plus the feedback history.
- `evaluate_recommendations(candidate_id, picks, query="")`: same as `POST /v1/evaluate`, using the saved policy.
- `search_listings(candidate_id, query="", limit=10)`: same as `POST /v1/search`.
- `explain_decision(candidate_id, picks, opportunity_id)`: one decision in plain language.
- `record_feedback(candidate_id, opportunity_id, signal, reason="", title="")`: same as `POST /v1/feedback`.
- `audit_agent_output(candidate_id, items, transcript=None)`: same as `POST /v1/audit`.
- `guard_upstream_results(candidate_id, format, rows)`: same as `POST /v1/guard/rows`. Put it next to a job-search MCP server (a JobSpy one, unemployment.center) and the server's instructions tell the model to pass results through it before showing them.

```json
{"mcpServers": {"wematch": {"type": "http", "url": "https://wematch-3cpm.onrender.com/mcp/",
                            "headers": {"X-API-Key": "wm_..."}}}}
```

The header is optional, same as for REST. The URL works with or without the trailing slash. The server is stateless and answers in JSON only, so a `GET` that asks for an event stream gets `405` with `Allow: POST`.

A tool call with bad arguments fails with the same field and message a REST 422 would give, as one line: for example `Invalid arguments: policy: Field required` for a missing argument, or `Invalid arguments: picks.0.pay.amount: Extra inputs are not permitted` for a bad nested field.

For a local client over stdio: `python mcp_server.py`. Over stdio there's no header to carry a key, so it always runs as tenant `public`. Policies saved under a keyed tenant aren't visible there; use the HTTP endpoint with the key for those.

## Listings

WEMATCH isn't a job agent, but a layer needs real listings to prove itself on, so it collects internships from the public job boards of Indian startups on Greenhouse, Lever and Ashby (`data/sources.json`). `ingest.py` runs every 6 hours in GitHub Actions, stores each listing with the facts pulled out of it and the sentence each fact came from, and keeps a version every time a posting changes. A listing that drops off its employer's board is marked closed. Being on the employer's own board in the last 36 hours is what counts as "applications open".

Adding a company is one line in `data/sources.json`.

## Running it

```bash
git clone https://github.com/Ashish-Ranjan11/WEMATCH.git
cd WEMATCH
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m pytest -q                # 500+ tests (the exact number depends on optional numpy), no network or keys needed
uvicorn pitch_app:app --reload    # site, /v1, /mcp and /docs on :8000
```

`python layer.py` prints a full evaluation of the demo batch without starting a server.

Environment variables. All are optional. At startup `pitch_app.py`, `mcp_server.py` and `ingest.py` read a `.env` file next to them if there is one (`cp .env.example .env`); variables already set in the environment win, so Render's dashboard values are never overridden.

- `DATABASE_URL`: Postgres connection string (I use Neon). Without it everything goes to a local SQLite file
- `WEMATCH_DB`: path of that SQLite file (default `/tmp/wematch_layer.db`)
- `WEMATCH_COLLECT`: `1` (default) collects listings in the background while the server is up; `0` turns that off
- `WEMATCH_API_KEYS`: `tenant:sha256hex` pairs, comma separated. `python scripts/new_key.py <tenant>` makes a key and prints the line. Empty means every request is `public`
- `WEMATCH_RATE_PUBLIC` (120), `WEMATCH_RATE_KEYED` (600): requests a minute, per client IP without a key and per tenant with one
- `WEMATCH_RATE_MODEL_PUBLIC` (20), `WEMATCH_RATE_MODEL_KEYED` (200): model-reader calls a minute, counted separately
- `WEMATCH_TRUSTED_HOPS` (0): how many proxies in front of the app append to `X-Forwarded-For`. `render.yaml` sets 1 so the rate limit sees the visitor's address
- `WEMATCH_READER`: `off` (default), `groq`, `gemini` or `fixture` (recorded responses, for tests)
- `GROQ_API_KEY`, `GEMINI_API_KEY`: key for the chosen reader
- `WEMATCH_READER_MODEL`: model name; defaults to `llama-3.1-8b-instant` on Groq and `gemini-2.0-flash` on Gemini
- `WEMATCH_READER_MAX_CALLS` (10): most model calls in one request
- `WEMATCH_READER_FIXTURES`: path to a fixture file other than `reliability/reader_fixtures.json`
- `WEMATCH_EMBEDDINGS=1`: add MiniLM similarity to ranking (needs `pip install -r requirements-semantic.txt`)
- `WEMATCH_OLLAMA` (0): `1` lets the chat assistant call a local Ollama model; `0` keeps it deterministic. `WEMATCH_OLLAMA_MODEL` (`qwen2.5:3b`) picks the model
- `WEMATCH_ENV_FILE`: load a different file instead of `.env`, or set it empty to skip loading
- Local workspace only: `WEMATCH_LIFECYCLE_DB`, `WEMATCH_FEEDBACK_DB`, `WEMATCH_HISTORY_DB`, `WEMATCH_OPERATIONAL_DB`, `WEMATCH_SEMANTIC_ADAPTER`, `WEMATCH_CHAT_STATE`

`.env.example` lists all of them, and `render.yaml` deploys the site on Render's free plan with the names set and the secrets left for the dashboard.

There's also a local workspace I used while building this, with approval flows, listing history and the older experiments: `python launch.py`, then open `http://127.0.0.1:8001`. It has no auth, so don't expose it.

## Layout

| Path | |
| --- | --- |
| `layer.py`, `layer_api.py`, `mcp_server.py` | The layer itself, its REST routes and the MCP server |
| `model_reader.py` | The optional model reader and the checks on what it returns |
| `rectify.py`, `rectify_api.py`, `upstream.py` | Audit of past agent answers, and adapters for JobSpy and unemployment.center |
| `security.py`, `scripts/new_key.py` | API keys, tenants, rate limits and body size |
| `collectors.py`, `listing_facts.py`, `ingest.py`, `store.py` | Listing collection, fact extraction and storage (Postgres or SQLite) |
| `reliability/` | Reliability benchmark against a label-trusting agent |
| `temporal_engine.py` | Fact model and the core policy decision |
| `chat_brain.py`, `conversation_assistant.py` | The chat on the site: parsing, session memory, replies |
| `case_study.py`, `static/` | Demo site and the seven-scenario case study |
| `*_engine.py`, `*_routes.py` | Feedback, lifecycle, listing history and the other pieces the workspace uses |
| `*_benchmark.py`, `llm_evaluation.py` | Experiments, written up in [docs/experiments.md](docs/experiments.md) |
| `tests/` | The test suite (`python -m pytest -q`) |

More detail: [architecture](docs/architecture.md), [experiments and numbers](docs/experiments.md), [integration notes](docs/integration.md), [rectify and guard](docs/rectify.md), [reliability](docs/reliability.md).

## Limits

- Collection covers a hand-picked list of company boards, not the whole market. Indian internship sites like Internshala have no public API.
- Without `DATABASE_URL`, data lives in SQLite, which disappears whenever Render's free instance restarts.
- Ranking is rule-based. I tried Qwen 2.5 3B for preference extraction and it wasn't reliable enough to change a candidate's policy without approval (numbers in the experiments doc).
- The free instance sleeps when idle, so the first request after a while takes about 50 seconds.
- The model reader has only been run on recorded fixtures, on a set I wrote myself. It has no blind result yet, so the site shows no number for it.
- unemployment.center's API shape couldn't be checked from where I built this. The adapter is defensive and a failed fetch returns `ok: false`, but it needs one live call before anyone relies on it.
- Rate limits are kept in memory. They reset on restart and aren't shared between instances. Keys can only be added or revoked by changing `WEMATCH_API_KEYS` and restarting.
- Transcript checks in `/v1/audit` are rule-based and miss phrasings, which is why gaps come back as suggestions.

## What's next

1. A blind set for the model reader, run once with a live free-tier key.
2. More boards, and adapters for more open job sources.
3. Learn soft preferences from feedback instead of fixed weights.
4. A way to issue and revoke keys without a restart.

Ashish Ranjan · B.Tech CSE, Sikkim Manipal Institute of Technology
