# Integrating an agent

## Contract

1. **Policy.** `PUT /v1/candidates/{id}/policy` once, and again whenever the candidate changes something. Floors are monthly INR per track (`ai_research`, `software_engineering`, `applied_ai`, `other`). A track with no floor sends its picks to verify instead of guessing.
2. **Evaluate.** `POST /v1/evaluate` with `candidate_id` and up to 100 picks. Only `id` and `title` are required; everything you leave out is treated as unknown. If you don't send `track`, it's inferred from the description.
3. **Show** only what's in `deliver`. If you show `verify` picks, label them unconfirmed. Never show `suppress`.
4. **Act** on `next_actions`: send the drafted employer message, re-fetch the listing, or ask the candidate the question.
5. **Feedback.** `POST /v1/feedback` on reject or apply.

`host_rank` keeps your original order and `layer_rank` is the layer's order (decision first, then fit), so you can pick either.

## Pick fields

| Field | Type | Unknown if missing |
|---|---|---|
| `pay` | `{low, high, currency, period, unpaid}` | yes, pick goes to verify |
| `remote` | `true` / `false` / `null` | only matters if the candidate is remote-only |
| `applications` | `"open"` / `"closed"` / `null` | yes |
| `deadline` | ISO date | no |
| `source` | URL | makes the listing re-check automatable |
| `location` | text | "Remote (India)" here (or in the description) is what confirms a remote role is open to India |
| `description` | text | read by the layer: fees, "position filled", experience, pay and work-mode wording in it are checked against your other fields |

A `remote: true` with nothing in the location or description about India comes back as verify. Remote tags on job boards are too often worldwide-but-US-only to take on trust.

## MCP

Same operations as tools. Remote: `https://wematch-3cpm.onrender.com/mcp/` (streamable HTTP, stateless). Local: `python mcp_server.py` over stdio. The server's instructions tell the calling model the same rules as above: show `deliver`, label `verify`, never resurface `suppress`.

## Before this goes near real users

- API keys and a tenant ID on every call. Right now anyone with the URL can read any candidate ID.
- Postgres instead of SQLite.
- Real listing ingestion with source spans kept for every fact.
- Run it in shadow mode first: log what the layer would have blocked next to what the agent actually showed, and measure rule violations, false suppressions and the review load before letting it filter anything.
