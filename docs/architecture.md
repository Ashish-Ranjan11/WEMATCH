# Architecture

## The short version

```mermaid
flowchart LR
    A[Agent's picks] --> L[WEMATCH layer]
    P[(Candidate policy + feedback)] --> L
    L --> S[send]
    L --> V[verify + next actions]
    L --> X[excluded]
    L --> U[suppress]
    F[record_feedback] --> P
```

The agent keeps retrieval and ranking. It sends its picks and a candidate ID (or a full policy) to `/v1/evaluate` or the `evaluate_recommendations` MCP tool, and gets a decision per pick.

I kept language understanding and policy enforcement apart on purpose. A model, or the rule-based parser in the chat, can propose what the candidate meant. Only an approved policy is ever enforced, and enforcement is deterministic, so the same policy on the same listing always gives the same answer, even after a restart or a listing update.

## Pieces

**Facts and decisions** (`temporal_engine.py`). A listing becomes a `Facts` object: role track, salary (amount, unspecified, unpaid or unknown), remote permission, deadline and application status. `decision()` compares that with the candidate's floors:

- Pay below the floor for that track, closed applications, a passed deadline or no remote when remote is required: **excluded**
- Pay not stated, a range that crosses the floor, unknown remote permission or unconfirmed open status: **verify**
- Otherwise: **send**

Per-track floors matter more than they look. ₹15,000 can pass for an AI research role (floor ₹10,000) and fail for software engineering (floor ₹20,000). The four tracks (`ai_research`, `applied_ai`, `software_engineering`, `other`), how a title lands in one and the default floors are in [integration.md](integration.md#tracks).

**The layer** (`layer.py`). Wraps the decision with what the candidate said: remote-only, ruled-out topics, and rejected or applied IDs. It adds fit scoring, then plans verification. Remote permission is only checked when the candidate actually needs remote.

**Fit.** `chat_brain.py` holds a small ontology: seven topics, plus skills that map onto them. Duty text is tagged after removing negated clauses, so "no demonstrated ML-specific duties" doesn't count as ML. Newer interests weigh slightly more than older ones. Lexical cosine breaks ties, and MiniLM is optional (`WEMATCH_EMBEDDINGS=1`).

**Verification plans.** For each `verify`, the open unknowns are grouped into steps: `ask_employer` (pay, remote, currency, with a drafted message), `check_source` (open status, automatic when there's a source URL) and `ask_candidate` (a missing floor, merged across picks of the same track). Picks with better fit come first.

**Memory.** `PolicyStore` keeps policies and a feedback log in SQLite. `rejected` and `applied` signals add the ID, the normalised title and a company-plus-work signature to the policy, which suppresses that role and its reposts in later batches. A different role at the same company still gets evaluated. Saving the policy again keeps these lists; only feedback changes them.

## Older modules the workspace still uses

These came first and are where most of the ideas were tested. `app.py` mounts them for the local workspace (`python launch.py`).

| Module | What it does |
| --- | --- |
| `lifecycle_engine.py` | Separates a source listing (portal + external ID) from a canonical vacancy, so a rejection applies to every reviewed alias of the same job but not to a different role at the same company |
| `feedback_engine.py` | Append-only hard and soft rules with the original message, revision and timestamp. Soft rules nudge scores by ±0.15 |
| `temporal_routes.py`, `listing_monitor.py` | Versioned listing snapshots. A changed listing drops to verify until someone reviews it; mocked Greenhouse polling feeds a review inbox |
| `pay_policy.py`, `track_policy.py` | Per-role stipend floors, and separate remote and overseas-onsite tracks |
| `operational.py` | Ranks from stored config, reviewed snapshots, vacancy links and feedback on every request |
| `integration.py` | The first version of the host review endpoint (`/api/integration/review`) |
| `goal_recovery.py` | Checks whether shown roles actually mention the capabilities the candidate asked for |
| `employer_fit.py`, `eligibility_explainer.py` | Employer-side requirements, kept apart from the candidate's own preferences |

## The site

`pitch_app.py` serves the home page, the case study, `/v1`, `/docs` and `/mcp`. The MCP sub-app is rebuilt on every startup because its session manager can only run once per instance. `security.py` wraps the whole app as plain ASGI middleware: for `/v1` and `/mcp` it checks the optional API key, applies rate limits and the body cap, and sets the tenant in a contextvar. `store.py` reads that contextvar, so policies and feedback are scoped per tenant for REST and MCP without the layer knowing about tenants. The chat (`conversation_assistant.py` + `chat_brain.py`) pulls every constraint it can out of a message (pay in "15k" or "1.5 lakh" form, remote, skills, interests, "no devops", "the first one") and keeps them in the session state the browser sends back with each turn.
