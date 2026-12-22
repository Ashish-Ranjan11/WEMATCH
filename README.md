# WEMATCH

A decision layer for AI job agents. The agent finds the listings; WEMATCH decides which ones are actually safe to show a candidate, says why, and tells the agent what to check next when it can't decide.

[Live demo](https://wematch-3cpm.onrender.com) · [API docs](https://wematch-3cpm.onrender.com/docs) · [Case study](https://wematch-3cpm.onrender.com/case-study)

## Why I built this

I spent a few weeks using AI career agents for my own internship search. They were good at finding listings and bad at keeping what I told them. Roles I had rejected came back. Missing stipends were treated as fine. Separate pay expectations for research and engineering roles couldn't be saved at all, and a remote role got explained with an onsite June start date.

None of that is a retrieval problem. It's a memory and policy problem, so I pulled it out into its own layer that any agent can call before it shows a pick.

## How it decides

Every pick gets one of four outcomes:

| Decision | When |
| --- | --- |
| `send` | Every requirement is backed by something the listing actually says |
| `verify` | Nothing conflicts, but a fact is missing. It is never guessed |
| `excluded` | A hard rule is broken: pay below the floor, onsite for a remote-only candidate, applications closed, work the candidate ruled out |
| `suppress` | The candidate already rejected it or applied. It doesn't come back |

A `verify` isn't a dead end. The layer groups everything still unknown about a pick into a short plan: one drafted message to the employer covering all the open questions, a re-check of the source listing (which can run automatically), or a single question for the candidate that settles a rule for several picks at once. Plans are ordered by how well the pick fits.

Fit is scored separately from eligibility. Skills and job duties are mapped onto a small topic ontology (ML, research, data, agents, web, backend, DevOps), so "PyTorch" counts toward ML and a line like "no ML-specific duties" doesn't. MiniLM similarity can be switched on, but the hosted version leaves it off to stay small.

## Using it

### REST

```bash
curl -X POST https://wematch-3cpm.onrender.com/v1/evaluate \
  -H 'content-type: application/json' -d '{
  "policy": {"candidate_id": "c42", "remote_only": true,
             "floors": {"ai_research": 15000},
             "interests": ["ml"], "skills": ["pytorch"],
             "excluded_topics": ["devops"]},
  "picks": [{"id": "job-7", "title": "ML Intern, Acme",
             "description": "Model training in PyTorch",
             "pay": {"low": 20000, "high": 25000}, "remote": null}]
}'
```

| Endpoint | What it does |
| --- | --- |
| `POST /v1/evaluate` | Decisions, fit reasons and `next_actions` for a batch of picks |
| `POST /v1/explain/{id}` | One decision in plain language |
| `GET`/`PUT /v1/candidates/{id}/policy` | Read or save a candidate's requirements |
| `POST /v1/feedback` | `rejected`, `applied`, `saved`, `skipped`, `opened`. Rejected and applied picks are suppressed from then on |
| `GET /v1/sample` | A ready-made request using the five demo listings |

The host's own order is kept in `host_rank`, so nothing is lost if the agent only wants the decisions.

### MCP

Agents that speak MCP can use it as tools: `set_candidate_policy`, `get_candidate_policy`, `evaluate_recommendations`, `explain_decision` and `record_feedback`.

```json
{"mcpServers": {"wematch": {"type": "http", "url": "https://wematch-3cpm.onrender.com/mcp/"}}}
```

For a local client over stdio: `python mcp_server.py`.

## Running it

```bash
git clone https://github.com/Ashish-Ranjan11/WEMATCH.git
cd WEMATCH
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m pytest -q
uvicorn pitch_app:app --reload    # site, /v1, /mcp and /docs on :8000
```

`python layer.py` prints a full evaluation of the demo batch without starting a server.

Environment variables:

- `WEMATCH_DB`: where candidate policies are stored (default `/tmp/wematch_layer.db`)
- `WEMATCH_EMBEDDINGS=1`: add MiniLM similarity to ranking (needs `pip install -r requirements-semantic.txt`)
- `WEMATCH_OLLAMA=0`: keep the chat assistant fully deterministic

There's also a local workspace I used while building this, with approval flows, listing history and the older experiments: `python launch.py`, then open `http://127.0.0.1:8001`. It has no auth, so don't expose it.

## Layout

| Path | |
| --- | --- |
| `layer.py`, `layer_api.py`, `mcp_server.py` | The layer itself, its REST routes and the MCP server |
| `temporal_engine.py` | Fact model and the core policy decision |
| `chat_brain.py`, `conversation_assistant.py` | The chat on the site: parsing, session memory, replies |
| `case_study.py`, `static/` | Demo site and the seven-scenario case study |
| `*_engine.py`, `*_routes.py` | Feedback, lifecycle, listing history and the other pieces the workspace uses |
| `*_benchmark.py`, `llm_evaluation.py` | Experiments, written up in [docs/experiments.md](docs/experiments.md) |
| `tests/` | The test suite (`python -m pytest -q`) |

More detail: [architecture](docs/architecture.md), [experiments and numbers](docs/experiments.md), [integration notes](docs/integration.md).

## Limits

- The demo runs on five internship listings I reviewed by hand. There's no automatic listing ingestion yet.
- Policies live in SQLite. On Render's free tier that file disappears whenever the instance restarts.
- Ranking is rule-based. I tried Qwen 2.5 3B for preference extraction and it wasn't reliable enough to change a candidate's policy without approval (numbers in the experiments doc).
- The free instance sleeps when idle, so the first request after a while takes about 50 seconds.

## What's next

1. Pull listings automatically from Greenhouse, Lever and Ashby and extract facts with a model, keeping the exact source sentence for every fact.
2. Move policies to Postgres and add API keys so more than one agent can use it.
3. Learn soft preferences from feedback instead of fixed weights.
4. An audit mode: upload an agent's conversation logs and get back how often it broke a stated rule.

Ashish Ranjan · B.Tech CSE, Sikkim Manipal Institute of Technology
