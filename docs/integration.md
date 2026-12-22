# Integrating an agent

## Contract

1. **Policy.** `PUT /v1/candidates/{id}/policy` once, and again whenever the candidate changes something. Floors are monthly INR per track (`ai_research`, `software_engineering`, `applied_ai`, `other`; see [Tracks](#tracks)). Three tracks have default floors, see [Default floors](#default-floors) below. A PUT never touches the feedback lists, see [Policy and feedback](#policy-and-feedback).
2. **Evaluate.** `POST /v1/evaluate` with `candidate_id` and up to 100 picks. Only `id` and `title` are required; everything you leave out is treated as unknown. If you don't send `track`, it's inferred from the title and then the description (see [Tracks](#tracks)). Fields the layer doesn't know (`company`, `url`, `salary`, whatever your agent carries around) are ignored, so you can pass your pick objects as they are.
3. **Show** only what's in `deliver`. If you show `verify` picks, label them unconfirmed. Never show `suppress`.
4. **Act** on `next_actions`: send the drafted employer message, re-fetch the listing, or ask the candidate the question.
5. **Feedback.** `POST /v1/feedback` on reject or apply. That role and its reposts are suppressed from then on.

Two optional request fields:

- `as_of`: the date to judge deadlines against, as `YYYY-MM-DD`. Defaults to today. Anything else gets `422` with "as_of must be an ISO date like 2027-01-31".
- `require_board_seen` (default `true`): whether a pick has to have been seen on the employer's own job board recently before it can be `send`. Set it to `false` for picks from sources the layer can't check that way. The missing check is then listed as a reason, "Not seen on the company's own job board (not checked)", the decision's `freshness` is `"unchecked"`, and other unknowns still send the pick to verify. The guard endpoints do this for you.

### Open applications

Your agent and the layer can both have an opinion on whether a listing is still open. Which one counts:

| `require_board_seen` | Agent sends `applications` | Result |
| --- | --- | --- |
| `true` (default) | nothing | verify with "Not seen on the company's own job board recently", until the board check passes |
| `false` | nothing | `freshness: "unchecked"`, listed as a reason, doesn't hold the pick back |
| either | `"open"` | Taken as stated, doesn't hold the pick back. `freshness: "agent_reported"`, with the reason "Applications open according to the agent; not checked on the employer's job board" |
| either | `"closed"` | `excluded`, `freshness: "closed"` |

So when the agent sends a value, the agent's value wins over the board setting. `require_board_seen` only decides what happens to picks that don't say. That's deliberate: it's how agents (and the benchmark runner) pass on a board check they did themselves. It also means the layer can't tell an agent that checked from one that copied a board's "actively hiring" badge, so the decision says where the open state came from: `freshness` is `"agent_reported"`, not `"open"`, and the reason above is listed. Only send `"open"` when your agent looked at the employer's own page. If you can't vouch for it, leave `applications` out and keep the default.

`freshness: "open"` is kept for picks this server saw on the employer's own job board itself, in the last 36 hours of collection. In practice that's `POST /v1/search` and the `search_listings` MCP tool.

Rectify is stricter, because there the question is what the candidate was told: an agent that said "applications open" in `agent_claims` without the board check behind it gets `claim_unsupported`.

Each decision's `freshness` is one of:

- `open`: this server saw the listing on the employer's own job board recently (search results only)
- `agent_reported`: your agent sent `applications: "open"`; it counts, but nobody here checked it
- `closed`: you sent `applications: "closed"`
- `unchecked`: you set `require_board_seen: false` and sent nothing
- `unknown`: anything else

`host_rank` keeps your original order and `layer_rank` is the layer's order (decision first, then fit), so you can pick either.

## Tracks

Every pick is judged against the floor of one track. Send `track` on the pick to choose it yourself; otherwise the layer works it out and returns the `track` it used on each decision.

| Track | Meant for | Lands there when |
| --- | --- | --- |
| `ai_research` | Research roles | The role title says "research" ("AI Research Intern", "ML Research Intern (LLMs)"), or the title has no other signal and the description is about research |
| `applied_ai` | ML, AI and agent work that isn't research | The role title is a data science, MLOps, applied scientist or ML platform title ("Data Science Intern", "Data Scientist", "MLOps Intern", "Applied Scientist Intern", "ML Platform Engineer", and the Hindi titles for AI, ML and data science), or it has ML, AI or agent words ("ML Intern", "Machine Learning Engineer Intern", "DS/ML Intern", "Voice Agent Intern"), or the title has no signal and the description is about ML |
| `software_engineering` | Everything else that's engineering | The role title is a software, SDE, backend, frontend, full stack, web, mobile, DevOps or platform title, or nothing points anywhere else |
| `other` | Anything you want kept apart | Only when you send `"track": "other"`. The layer never picks it |

How the title is read:

1. The company is dropped: in `Acme — ML Intern` only `ML Intern` counts. Use the `Company — Role` form (an em dash with a space on each side); titles in another shape are read whole.
2. Only the main role counts, which is the part before the first dash, bracket, comma or `|`. "Software Engineering Intern – ML Platform" is `software_engineering`; "Applied AI Intern – Backend" is `applied_ai`.
3. In that part, "research" wins first, then a data science, MLOps, applied scientist or ML platform title, then a software title, then ML or agent words. "Data Science Research Intern" is `ai_research`; "ML Platform Engineer" is `applied_ai`, not a platform engineer; "Backend Engineer (MLOps)" is `software_engineering`, because the bracket isn't part of the main role. "Data Analyst Intern" isn't data science and stays `software_engineering`.
4. If none of those match, "research" anywhere in the title, then the description's topics decide, and the fallback is `software_engineering`.

So an ML candidate usually wants a floor on `applied_ai`, not `ai_research`. A floor on the wrong track doesn't move the picks you meant it for.

## Default floors

A candidate who never set a floor still has three:

| Track | Default floor a month | If nobody set it |
| --- | ---: | --- |
| `ai_research` | ₹10,000 | applied, marked `"floor_source": "default"` |
| `applied_ai` | ₹10,000 | applied, marked `"floor_source": "default"` |
| `software_engineering` | ₹20,000 | applied, marked `"floor_source": "default"` |
| `other` | none | picks go to verify with "No minimum stipend set for this kind of role" |

The same goes for a partial policy: saving only `{"ai_research": 15000}` leaves `software_engineering` at ₹20,000, so a software pick paying ₹18,000 comes back `excluded`. You can always see where a floor came from:

- `/v1/evaluate` returns a top-level `floors` map, one entry per track: `{"software_engineering": {"floor": 20000, "floor_source": "default"}, ...}`. `"saved"` means the candidate set it.
- Every decision also carries `floor` and `floor_source` for its own track.
- `POST /v1/explain/{id}` says it in words when the pick's track has a floor: "Stipend floor for software engineering: ₹20,000 (default, not set by the candidate)."
- `GET /v1/candidates/{id}/policy` (and the MCP `get_candidate_policy` tool) returns the policy with a `floor_sources` map in the same shape, so a candidate who never saved a floor shows `"floor_source": "default"` on every track.

If you don't want the defaults, save the floors you do want (use `0` for no minimum). `other` can be `null`, which keeps its picks in verify.

## Policy and feedback

A PUT saves what the candidate controls: `floors`, `remote_only`, `internships_only`, `interests`, `skills` and `excluded_topics`. It never touches these four fields:

| Field | Filled by |
| --- | --- |
| `rejected_ids` | `rejected` feedback |
| `rejected_fingerprints` | `rejected` feedback with a `title` (the normalised title, so a repost under a new id still matches) |
| `rejected_signatures` | `rejected` feedback (company plus kind of work, for reposts with a reworded title) |
| `applied_ids` | `applied` feedback |

If a PUT body includes them they're ignored and the stored values stay. They change only through `POST /v1/feedback` (or `record_feedback` over MCP), so re-sending the whole policy after every change is safe. GET still returns them, so you can see what's suppressed.

Each list keeps the 500 most recent entries, without repeats. Feedback past that drops the oldest entry, so a candidate who rejected more than 500 roles can see a very old one again. A stored policy with longer lists (saved before the cap) is trimmed when it's read, never refused. Two feedback calls for the same candidate at the same time don't overwrite each other: each one reads, changes and writes the policy in a single transaction.

Suppression covers the same id, the same role reposted, and the same company with the same kind of work. A different role at the same company isn't suppressed; it's evaluated like any other pick.

## Pick fields

Unknown fields on a pick are ignored (not rejected). Nested objects are the exception: `pay` only takes `low`, `high`, `currency`, `period` and `unpaid`, and anything else in it (`pay.amount`, `pay.text`) gets a 422. The request body itself and the policy are strict: a misspelled top-level field like `candiate_id` or `floor` gets a 422, so typos don't pass silently.

| Field | Type | Unknown if missing |
|---|---|---|
| `pay` | `{low, high, currency, period, unpaid}` | yes, pick goes to verify. A `low`/`high` of 0 counts as no figure. Only a `high` is a maximum ("up to ₹X"), never the stipend: below the floor it's excluded ("Pays at most ₹X a month, below the ₹Y minimum"), otherwise verify ("Pays up to ₹X a month; minimum not stated") |
| `remote` | `true` / `false` / `null` | only matters if the candidate is remote-only |
| `applications` | `"open"` / `"closed"` / `null` | yes. A value you send is taken as stated, whatever `require_board_seen` says; see [Open applications](#open-applications) |
| `deadline` | ISO date | no. Text that isn't a date becomes an unknown ("deadline not a date: ...") rather than an error |
| `source` | URL | makes the listing re-check automatable |
| `location` | text | "Remote (India)" here (or in the description) is what confirms a remote role is open to India. Read even when `description` is empty |
| `description` | text | read by the layer: fees, "position filled", experience, pay and work-mode wording in it are checked against your other fields |

A `remote: true` with nothing in the location or description about India comes back as verify, with or without a description. A location that limits the remote role to another country ("Remote - US", "Remote, United States") is `excluded` as "Remote only for people outside India". Remote tags on job boards are too often worldwide-but-US-only to take on trust. "US" only counts in that form, "U.S.", "USA" or "United States", so a word like "us" in a sentence doesn't trigger it.

## MCP

Same operations as tools, plus `audit_agent_output` and `guard_upstream_results` (see [rectify.md](rectify.md)). Remote: `https://wematch-3cpm.onrender.com/mcp/` (streamable HTTP, stateless, JSON responses; `/mcp` without the slash works too). There is no event stream to subscribe to, so a `GET` asking for `text/event-stream` gets `405 Method Not Allowed` with `Allow: POST` instead of a connection that hangs open. The server's instructions tell the calling model the same rules as above: show `deliver`, label `verify`, never resurface `suppress`.

| Tool | Arguments | REST equivalent |
| --- | --- | --- |
| `set_candidate_policy` | `candidate_id`, `policy` (object) | `PUT /v1/candidates/{id}/policy` |
| `get_candidate_policy` | `candidate_id` | `GET /v1/candidates/{id}/policy`, plus feedback history |
| `evaluate_recommendations` | `candidate_id`, `picks`, `query` (optional) | `POST /v1/evaluate` with the saved policy |
| `search_listings` | `candidate_id`, `query`, `limit` | `POST /v1/search` |
| `explain_decision` | `candidate_id`, `picks`, `opportunity_id` | `POST /v1/explain/{id}` |
| `record_feedback` | `candidate_id`, `opportunity_id`, `signal`, `reason`, `title` | `POST /v1/feedback` |
| `audit_agent_output` | `candidate_id`, `items`, `transcript` (optional) | `POST /v1/audit` |
| `guard_upstream_results` | `candidate_id`, `format`, `rows` | `POST /v1/guard/rows` |

`set_candidate_policy` takes the policy nested, not flat: `{"candidate_id": "c42", "policy": {"floors": {"applied_ai": 15000}, "remote_only": true}}`. Like the PUT, it leaves the feedback lists alone.

A tool call with bad arguments fails with the field path and message the REST route would put in its 422, on one line and without input values or links: `Invalid arguments: policy: Field required` for a missing argument, `Invalid arguments: picks.0.pay.amount: Extra inputs are not permitted` for a bad nested field. The model can fix the call from that.

Local: `python mcp_server.py` over stdio. A stdio client can't send a header, so the stdio server always runs as tenant `public`: it sees `public` policies only, never a keyed tenant's. Use the HTTP endpoint with `X-API-Key` for a keyed tenant.

## Keys and tenants

API keys are optional. A request without an `X-API-Key` header runs as tenant `public`, which is what the demo site uses. Anyone can read and write `public` policies, so don't store anything real there.

With a key, the request runs as that key's tenant. Policies and feedback are stored per tenant and candidate ID, so two tenants can both have a candidate `c42` and never see each other's. This covers REST and MCP alike: send the same header to `/mcp/`. Listings are shared.

Making a key:

```bash
python scripts/new_key.py acme
# key (give this to the tenant, it isn't stored): wm_...
# add to WEMATCH_API_KEYS: acme:5f2b...
```

`WEMATCH_API_KEYS` holds `tenant:sha256hex` pairs, comma separated. Only the hashes are stored. A key that doesn't match gets `401 {"detail": "invalid API key"}`. To revoke a key, remove its entry and restart.

Rows saved before tenants existed are read as `public`. The old `policies` table is kept as `policies_v0`.

## Limits

| | Default | Setting |
| --- | ---: | --- |
| Requests a minute, no key (per client IP) | 120 | `WEMATCH_RATE_PUBLIC` |
| Requests a minute, with a key (per tenant) | 600 | `WEMATCH_RATE_KEYED` |
| Model-reader calls a minute, no key (per client IP) | 20 | `WEMATCH_RATE_MODEL_PUBLIC` |
| Model-reader calls a minute, with a key (per tenant) | 200 | `WEMATCH_RATE_MODEL_KEYED` |
| Request body | 1 MB | |

Keyed limits are counted per tenant, not per key: two keys for `acme` share one budget of 600. Public limits are counted per client IP, so a whole class on one campus network shares 120 a minute. The home page uses four `/v1` calls when it loads and one or two per click, which leaves plenty of room for normal use.

Over the limit you get:

```
HTTP/1.1 429 Too Many Requests
Retry-After: 3

{"detail": "Too many requests, try again in 3 seconds"}
```

`Retry-After` and the number in the message are the same, in whole seconds. A body over 1 MB gets `413 {"detail": "request body too large"}`. A `422` stays small too: at most 20 errors (the rest are counted in a last `too_many_errors` entry), about 7.5 KB in all, and each echoed `input` cut to 200 characters. When the model budget runs out mid-request, the remaining picks are decided by the rules alone; the request doesn't fail.

These apply to `/v1` and `/mcp` only; the site pages and `/health` aren't limited. The counters live in memory, so they reset when the instance restarts and aren't shared between instances. That's fine on one free Render instance.

The client IP is the socket address unless `WEMATCH_TRUSTED_HOPS` is set. Render's proxy appends the address it saw to `X-Forwarded-For` and keeps whatever the client sent, so `render.yaml` sets `WEMATCH_TRUSTED_HOPS=1` and the app reads the right-most entry, which the client can't write. Raise it if more proxies sit in front. `Dockerfile.public` doesn't set it, so if you run that image behind a proxy or load balancer, pass `-e WEMATCH_TRUSTED_HOPS=1` (or however many proxies append to the header); otherwise every visitor shares the proxy's address and one bucket.

IPv6 clients are bucketed per /64, not per address, since one home or phone connection usually gets a whole /64 and could otherwise rotate addresses for fresh budgets. The flip side: someone holding a wider block (a /56 or a /48) gets one budget per /64 inside it. Spellings of the same /64 and IPv4-mapped addresses (`::ffff:198.51.100.7`) count as the same client.

## Before this goes near real users

- Run it in shadow mode first: log what the layer would have blocked next to what the agent actually showed, and measure rule violations, false suppressions and the review load before letting it filter anything. `/v1/audit` does the comparison for a batch.
- Keys can't be issued or revoked without a restart, and there's no usage view per tenant.
- Rate limits are per process. More than one instance needs a shared store for them.
