# WEMATCH

**Evidence-grounded career recommendations with persistent candidate intelligence.**

[Live demonstration](https://wematch-3cpm.onrender.com) · [Interactive case study](https://wematch-3cpm.onrender.com/case-study) · [Engineering report](ENGINEERING_REPORT.md) · [Integration proposal](INTEGRATION_PROPOSAL.md)

![Python](https://img.shields.io/badge/Python-3-blue) ![FastAPI](https://img.shields.io/badge/FastAPI-API-009688) ![SQLite](https://img.shields.io/badge/SQLite-persistence-003B57) ![Qwen](https://img.shields.io/badge/Qwen2.5-3B-555) ![Status](https://img.shields.io/badge/status-engineering_prototype-orange)

## Overview

WEMATCH is an independent recommendation reliability prototype built around a simple observation: understanding a candidate's request is not the same as consistently enforcing it. A career agent may recognize a salary constraint, a rejected vacancy or a new career direction in conversation, yet lack a durable, auditable mechanism for applying that information to subsequent recommendations.

WEMATCH translates approved conversational preferences into persistent policies, evaluates opportunities against reviewed source evidence, and explains why a recommendation should be delivered, verified, excluded or suppressed. It can operate as a local candidate workspace or as a proposed post-retrieval reliability layer for an existing career platform.

The public demonstration executes the actual decision engine on bounded datasets. It is not a live job-search service or an official integration with another career platform.

## What we built

| Capability | Implementation |
| --- | --- |
| Conversational policy management | Natural-language proposals, explicit approval, revision checks and original-message provenance |
| Conditional compensation | Independent monthly INR stipend floors for AI research and software engineering |
| Durable feedback | Approved hard exclusions and soft preferences, with recorded reasons |
| Vacancy identity | Reviewed canonical vacancy IDs and source aliases; application and rejection suppression across aliases |
| Evidence-aware eligibility | Structured facts, missing-value handling, conflicting-source preservation and review gates |
| Temporal intelligence | Versioned listing captures, change detection, stale-evidence invalidation and a persistent review inbox |
| Career intent | Ranking against future interests rather than exclusively historical skills |
| Counterfactual evaluation | Recompute fixed-corpus outcomes under hypothetical skills or policy changes without saving them |
| Two-sided assessment | Separate candidate preferences from employer requirements and qualification evidence |
| Host integration | Preserve upstream scores and order while returning evidence-linked delivery decisions |

## Architecture

```mermaid
flowchart TD
    A[Candidate conversation] --> B[Bounded parser or optional local LLM]
    B --> C[Review and approval]
    C --> D[(SQLite policy and feedback ledger)]
    E[Reviewed listing evidence] --> F[Versioned source registry]
    F --> G[Canonical vacancy and structured facts]
    H[Host retrieval and ranking] --> I[Recommendation reliability gate]
    D --> I
    G --> I
    I --> J[Send]
    I --> K[Verify]
    I --> L[Exclude]
    I --> M[Suppress]
    I --> N[Evidence-linked audit and optional score advice]
    F --> O[Change monitoring and review inbox]
    O --> F
```

The architecture deliberately separates language understanding from policy enforcement. An LLM may propose an interpretation; it does not independently authorize a durable policy update. The deterministic engine evaluates approved policies against normalized evidence. This separation makes individual decisions reproducible and allows the same policy to be evaluated after a restart or listing update.

### Conversation and memory

The local workspace records the original user message, proposed action and approved revision. Approval applies the stored proposal rather than regenerating it. SQLite persists candidate preferences, lifecycle decisions, source history and audit information. Dismissed or superseded proposals are not silently applied.

For example, a candidate may require ₹10,000/month for AI research and ₹20,000/month for software engineering. A ₹15,000 research internship can pass the compensation rule while an engineering internship with the same stipend fails it. Missing compensation is routed to verification rather than treated as zero or assumed acceptable.

### Ranking and policy enforcement

The lexical baseline in `matcher.py` uses token-frequency cosine similarity and required-skill overlap:

```text
score = 0.55 × lexical_cosine + 0.45 × required_skill_overlap
```

The baseline evaluates hard constraints independently of the relevance score. Its recommendation threshold is 0.15 for eligible opportunities. The public career-intent experiment uses lexical cosine over reviewed duty summaries; it is not a neural ranking benchmark.

The proposed host integration preserves the original host ranking and scores. Optional approved soft-feedback advice supplies a bounded heuristic score delta (±0.15); the host decides whether to use it. A high similarity score cannot by itself establish eligibility.

### Delivery decisions

| State | Meaning |
| --- | --- |
| `send` | The reviewed opportunity passes the applicable delivery policy |
| `verify` | Required evidence is incomplete, disputed, stale or otherwise unresolved |
| `exclude` | Reviewed evidence conflicts with an applicable hard requirement |
| `suppress` | A persistent candidate lifecycle decision prevents repeat delivery of the canonical vacancy |

Candidate-side matching is distinct from employer-side assessment. Missing evidence about a mandatory qualification is not proof of qualification. A preferred qualification is not automatically a mandatory rejection condition.

### Source evidence and temporal changes

Listing accessibility is not proof that applications are open. WEMATCH retains reviewed source references and unresolved conflicts instead of silently promoting uncertain values to confirmed facts. Canonical identities connect reviewed aliases of the same vacancy without suppressing unrelated positions at the same employer.

A listing update can move an opportunity from eligible to verification pending review, and then to exclusion if the revised evidence violates policy. The original and updated captures remain available for inspection. A registered Greenhouse polling worker and persistent event inbox have been implemented and tested with mocked network interactions; broad live monitoring and external notifications are not established capabilities.

Independent availability tracks allow remote and overseas onsite constraints to be evaluated separately. Unknown dates, authorization or unsupported currency conversion require verification.

## Models and technology

| Layer | Technology / method | Role |
| --- | --- | --- |
| Backend | Python, FastAPI, Uvicorn | APIs, orchestration and isolated demonstration services |
| Validation | Pydantic 2 | Typed structured inputs and output validation |
| Persistence | SQLite | Policies, revisions, feedback, source captures and lifecycle state |
| Language model | Qwen2.5-3B via Ollama | Optional local interpretation and structured proposal experiments |
| Semantic experiments | Sentence Transformers, NumPy | Optional local semantic comparison workspace |
| Ranking | Token-frequency cosine, skill overlap, bounded heuristics | Transparent baseline and advisory personalization |
| Decision engine | Deterministic rules and evidence coverage checks | Hard constraints, uncertainty handling and delivery decisions |
| Frontend | HTML, CSS, JavaScript | Local workspace and interactive public presentation |
| Redesigned presentation | GSAP, Three.js, Inter, Instrument Sans | Animation, visual interaction and typography in the UI update |
| Validation | pytest, HTTPX | Regression and API testing |
| Hosting | Render | Public FastAPI demonstration |

The hosted decision path does not require Qwen inference or a model download. Qwen is used in the optional local workspace; the public case study uses reviewed evidence and deterministic execution. No custom foundation-model training or production neural ranking performance is claimed.

## Experimental evaluation

### Local language-model experiments

Qwen2.5-3B was evaluated on authored synthetic development cases. Compact schemas and evidence-reference prompts improved structured output validity, but interpretation remained unreliable enough to require approval.

| Metric | Original | Revised |
| --- | ---: | ---: |
| Semantic exact matches (24 cases) | 4/24 | 13/24 |
| Semantic valid outputs (24 cases) | 16/24 | 23/24 |
| Duty classification exact matches (8 cases) | 0/8 | 6/8 |
| Policy exact matches (8 cases) | 2/8 | 3/8 |
| Feedback exact matches (8 cases) | 2/8 | 4/8 |
| Fact extraction structured validity (8 cases) | 0/8 | 8/8 |
| Fact extraction exact matches (8 cases) | 0/8 | 1/8 |
| Fact extraction median latency | 2524.165 ms | 1128.314 ms |

A bounded deterministic fact parser achieved 8/8 exact matches with 0.061 ms median latency on those same eight cases. It was developed with knowledge of the cases, so this is a development control, not independent generalization evidence.

A separate 16-case synthetic stress test exposed four false eligibility decisions. A conservative evidence-coverage gate reduced these to zero on the same cases, but retained only one of two genuinely eligible roles. This illustrates the trade-off between false-positive prevention and recall.

These are developer-reported local measurements documented in the [engineering report](ENGINEERING_REPORT.md). Raw per-case inference reports were not independently reproduced. They are not production accuracy or market-wide performance estimates.

### Controlled host integration replay

Six synthetic host picks were evaluated before and after approved policies, followed by a recorded application.

| Delivery state | Initial policy | Revised policy | After application |
| --- | ---: | ---: | ---: |
| Send | 4 | 2 | 1 |
| Verify | 1 | 1 | 1 |
| Exclude | 0 | 1 | 1 |
| Suppress | 1 | 2 | 3 |

All ten integration replay assertions passed in the documented integration build. The later delivery demonstration reports 199 passing software tests. The baseline already uses WEMATCH's initial policy; these are not comparative metrics from an external platform. The replay preserves host scores and ordering and demonstrates durable alias suppression and policy enforcement.

Reproduce the integration with `python integration_replay.py`. See [recorded replay output](data/integration_replay.json) and [delivery replay results](data/delivery_replay_results.json).

## Public demonstration

The public case study examines seven recommendation reliability questions drawn from recorded career-agent conversations. It combines manually reviewed public posting evidence with executable backend outcomes and separately identified synthetic controls.

1. Audit whether recommendations support requested technical responsibilities.
2. Re-rank opportunities using future career interests.
3. Evaluate a hypothetical relaxation of a compensation constraint.
4. Compare ranking under hypothetical additional skills.
5. Evaluate adjacent roles without assuming missing compensation or availability.
6. Separate candidate preferences from employer requirements.
7. Demonstrate persistent rejection memory and listing-change review.

The reviewed corpus is bounded and historical (December 2026). The case study does not claim current vacancy availability, market-wide coverage, or access to another platform's internal ranking system.

## Getting started

```bash
git clone https://github.com/Ashish-Ranjan11/WEMATCH.git
cd WEMATCH
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q
```

### Run the private candidate workspace

```bash
python launch.py
```

Open `http://127.0.0.1:8001`. The launcher initializes a synthetic demonstration registry under `~/.wematch/demo` and preserves it across restarts. For an isolated run:

```bash
python launch.py --data-dir "$(mktemp -d)"
```

Try the following sequence: approve separate research and engineering stipend floors; approve a sales-role exclusion; mark ML Research Intern as applied; inspect the stored revisions and restart the workspace. In the source-review tools, update the synthetic Platform Engineering Intern stipend from 25000 to 5000 and inspect the review transition.

### Run the public demonstration

```bash
python -m uvicorn pitch_app:app --host 127.0.0.1 --port 8003
```

Open `http://127.0.0.1:8003`.

### Optional local model workspace

Install Ollama separately and ensure its service is running.

```bash
python -m pip install -r requirements-semantic.txt
ollama pull qwen2.5:3b
python -m uvicorn comparison_app:app --port 8004
```

Model proposals require review and may be incorrect. Explicit supported commands and the public deterministic replay do not require a local model.

## API and integration contract

| Route | Surface | Purpose |
| --- | --- | --- |
| `GET /` | Public | Project landing page |
| `GET /health` | Public | Service health check |
| `GET /case-study` | Public | Interactive engineering case study |
| `GET /api/case-study` | Public | Execute the bounded case study with configurable stipend floors |
| `GET /presentation` | Public | Host decision replay interface |
| `POST /api/delivery/replay` | Public | Controlled synthetic replay using temporary stores |
| `POST /api/integration/review` | Local | Proposed host-platform policy review |

Example public request:

```bash
curl 'https://wematch-3cpm.onrender.com/api/case-study?research=10000&engineering=20000'
```

For the proposed host integration, an upstream system supplies candidate identity, ranked source IDs, scores and original explanations. WEMATCH returns evidence-linked delivery decisions while preserving the upstream ranking. The complete synthetic request and response are available in [data/integration_replay.json](data/integration_replay.json).

## Repository guide

```text
WEMATCH/
├── launch.py                  # Local workspace launcher
├── pitch_app.py               # Public demonstration entry point
├── public_demo.py             # Isolated decision replay API
├── comparison_app.py          # Optional local model workspace
├── case_study.py              # Reviewed evidence and case study execution
├── matcher.py                 # Lexical and skill-overlap baseline
├── temporal_engine.py         # Structured temporal policy decisions
├── employer_fit.py            # Employer-side requirement assessment
├── goal_replay.py             # Career-goal evidence replay
├── delivery_demo.py           # Controlled host delivery experiments
├── integration_replay.py      # Reproducible integration assertions
├── static/                    # Frontend and presentation assets
├── data/                      # Recorded replay fixtures and results
├── tests/                     # Regression and API tests
├── requirements.txt
└── requirements-semantic.txt
```

## Deployment and security boundary

The public Render service runs only the isolated presentation application:

```bash
python -m pip install -r requirements.txt
python -m uvicorn pitch_app:app --host 0.0.0.0 --port $PORT
```

Health check: `/health`. The editable local workspace is not authenticated and must not be exposed publicly. The public application intentionally excludes private chat, candidate mutation and model workspace routes. Controlled replay requests operate on temporary synthetic stores rather than live candidate records.

Production authentication, tenant authorization, retention and deletion controls, independent security review, rate limiting and scale testing remain requirements for a real deployment. Before making the repository public, inspect the full Git history and fixtures for personal information, private conversation excerpts, credentials and third-party redistribution rights.

## Roadmap

- Independent, consented real-listing evaluation with labelled eligibility and relevance outcomes.
- Measure policy violations, eligible recall, duplicate suppression, false merges, review workload and latency.
- Validate source adapters, application-status evidence and live monitoring reliability.
- Add indexed, batch-scoped processing and authenticated multi-tenant storage.
- Evaluate host integration in shadow mode before enabling delivery enforcement.
- Improve semantic interpretation and ranking against independent baselines without removing approval safeguards.

## Engineering documentation

- [Engineering evidence and model experiments](ENGINEERING_REPORT.md)
- [Proposed host integration](INTEGRATION_PROPOSAL.md)
- [Interactive delivery replay](DELIVERY_DEMO.md)
- [Independent availability tracks](TRACK_POLICY.md)

## Project status and attribution

Developed by [Ashish Ranjan](https://github.com/Ashish-Ranjan11), an independent engineering prototype exploring reliable, auditable AI-assisted career recommendations. Product observations informed the research questions; no affiliation, private API access or completed integration with Elip or any other career platform is claimed.

Public source visibility does not by itself grant an open-source license. Refer to any license included in the repository and the notices accompanying third-party assets.
