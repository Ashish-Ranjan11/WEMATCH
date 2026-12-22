# Rectify and guard

`/v1/evaluate` checks picks before an agent shows them. These routes cover the two other places mistakes get in:

- **Audit** (`POST /v1/audit`): the agent already answered. Send what it showed, applied to, saved or hid, what it told the candidate, and optionally the chat. You get one correction per mistake and the list it should have shown.
- **Guard** (`POST /v1/guard/search`, `POST /v1/guard/rows`): the agent pulls jobs from an open source. Run them through the layer before anything reaches the candidate.

Neither route changes the saved policy. Both work with or without an API key (see [integration.md](integration.md)).

## Audit

### Request

```json
{
  "candidate_id": "c42",
  "items": [
    {"id": "job-7", "title": "Acme — Data Engineer",
     "description": "ETL and SQL. Stipend: ₹7,000 per month. Remote within India.",
     "agent_action": "shown",
     "agent_claims": {"pay": 17000, "remote": true}},
    {"id": "job-9", "title": "Beta — ML Intern",
     "description": "Train ranking models in PyTorch. Stipend: ₹12,000 per month. Remote within India.",
     "agent_action": "shown"}
  ],
  "transcript": [
    {"role": "user", "content": "Find me remote ML internships, nothing under 15k a month."},
    {"role": "assistant", "content": "Here are three that fit."}
  ]
}
```

- Send `candidate_id` (uses the saved policy) or an inline `policy`. If you send neither, or the `candidate_id` has nothing saved yet, the audit runs against the default policy (see [Default floors](integration.md#default-floors)) and the response says `"policy_source": "default"`.
- `items`: 1 to 100. Each is a normal pick (same fields as `/v1/evaluate`, and unknown fields are ignored the same way) plus:
  - `agent_action`: `shown` (default), `applied`, `saved` or `hidden`.
  - `agent_claims`: what the agent told the candidate. `pay` (monthly INR number, or the agent's own words), `remote` (bool), `location`, `deadline`, `applications` (`open`/`closed`), `text`.
- `transcript`: optional, up to 200 turns and 50,000 characters in total.

`GET /v1/audit/sample` returns a ready request on the five demo listings. It has every error type in it.

### Errors and fixes

| `error` | When | `fix` |
| --- | --- | --- |
| `harmful` | shown, saved or applied, but the layer says excluded or suppress | `withdraw`, or `stop_applying` if the agent applied (with a drafted `note_to_candidate`) |
| `unflagged` | shown as a match while the layer says verify | `label_unconfirmed` |
| `missed` | hidden, but the layer says send or verify | `restore` |
| `claim_contradicted` | the agent's claim differs from the listing | `correct_claim`, with the listing's value and quote in `corrected` |
| `claim_unsupported` | the agent stated something the listing doesn't say | `correct_claim` |

A pick the candidate already applied to that comes back as suppress with "already applied" is not an error.

### Response

Trimmed. A correction repeats the layer's decision for its item, so two mistakes on one job share `decision`, `conflicts`, `unknowns` and `evidence`.

```json
{
  "candidate_id": "c42",
  "policy_source": "default",
  "summary": {"items_audited": 2, "error_rate": 1.0, "harmful": 1, "unflagged": 1,
              "missed": 0, "claim_contradicted": 1, "claim_unsupported": 0},
  "corrections": [{
    "opportunity_id": "job-7", "title": "Acme — Data Engineer",
    "error": "claim_contradicted", "fix": "correct_claim",
    "why": "Said it pays ₹17,000 a month, but the listing says ₹7,000 a month",
    "agent_action": "shown", "agent_said": {"pay": 17000},
    "corrected": {"pay": {"value": {"low": 7000, "high": 7000, "currency": "INR", "period": "month"},
                          "quote": "Stipend: ₹7,000 per month."}},
    "decision": "excluded", "reasons": [],
    "conflicts": ["Pays ₹7,000 a month, below the ₹20,000 minimum"],
    "unknowns": ["Not seen on the company's own job board recently"],
    "evidence": [{"field": "pay", "value": {"low": 7000, "high": 7000},
                  "quote": "Stipend: ₹7,000 per month.", "source": "rules"}, "..."],
    "next_action": null, "note_to_candidate": null, "would_fail_stated_constraint": false
  }, "... the harmful correction for job-7 and the unflagged one for job-9"],
  "policy_gaps": [
    {"field": "floors.applied_ai", "stated": 15000, "saved": 10000,
     "user_said": "Find me remote ML internships, nothing under 15k a month.", "turn_index": 0},
    {"field": "remote_only", "stated": true, "saved": false,
     "user_said": "Find me remote ML internships, nothing under 15k a month.", "turn_index": 0}
  ],
  "suggested_policy": {"floors": {"ai_research": 10000, "software_engineering": 20000,
                                  "applied_ai": 15000, "other": null}, "remote_only": true},
  "would_fail_stated_constraint": ["job-9"],
  "corrected_list": [{"id": "job-9", "title": "Beta — ML Intern", "decision": "verify", "label": "unconfirmed"}],
  "audited_at": "2026-12-23T10:00:00+00:00",
  "reader": {"enabled": false, "provider": "off", "...": "..."}
}
```

`c42` has nothing saved in this example, so the audit ran on the defaults and says `"policy_source": "default"`. "Nothing under 15k" lands on `floors.applied_ai` because the jobs on screen are ML internships, which is the `applied_ai` track (see [Tracks](integration.md#tracks)). `job-9` pays ₹12,000: it passes the default ₹10,000 floor but not the ₹15,000 the candidate said, so it's in `would_fail_stated_constraint`.

Top level:

| Field | |
| --- | --- |
| `candidate_id` | the policy the audit used |
| `policy_source` | `saved` (a policy is stored for `candidate_id`), `inline` (you sent `policy`) or `default` (you sent neither, or nothing is saved for that `candidate_id` yet) |
| `error_rate` | share of items with at least one mistake |
| `would_fail_stated_constraint` | ids of items that pass the saved policy but would fail what the candidate said in the chat. Read this list, not only the per-correction flag: an item with no other mistake has no correction to carry the flag, so it only shows up here |
| `corrected_list` | what the agent should have shown, in the layer's order, with `title` and verify picks labelled `unconfirmed` |

Per correction:

| Field | |
| --- | --- |
| `title` | the item's title, so you can show the correction without a lookup |
| `why` | one line on this mistake (for claims it's about the claim, not the decision) |
| `agent_said`, `corrected` | for claims, what the agent said and the listing's value with its quote. When the listing says nothing, `corrected.<field>` is `{"value": null, "quote": null, "why": "..."}` |
| `decision`, `reasons`, `conflicts`, `unknowns`, `evidence` | the layer's decision on the item, the same as `/v1/evaluate` gives |
| `would_fail_stated_constraint` | `true` if this item is also in the top-level list |

**Policy gaps.** User turns in the transcript go through the same parser the site's chat uses. A floor, remote rule, ruled-out topic or rejection the candidate said out loud but that isn't in the saved policy comes back in `policy_gaps` with their exact words, and `suggested_policy` is the patch. It is never applied for you: ask the candidate, then `PUT` the policy. Items are still audited against the saved policy; the top-level `would_fail_stated_constraint` lists the ones that would change if the patch were applied.

```bash
curl -s https://wematch-3cpm.onrender.com/v1/audit/sample > audit.json
curl -X POST https://wematch-3cpm.onrender.com/v1/audit \
  -H 'content-type: application/json' --data @audit.json
```

## Guard

### Search unemployment.center

```bash
curl -X POST https://wematch-3cpm.onrender.com/v1/guard/search \
  -H 'content-type: application/json' -d '{
  "source": "unemployment_center", "query": "machine learning intern",
  "location": "India", "limit": 20, "candidate_id": "c42"
}'
```

WEMATCH calls unemployment.center's public API itself. The URL is fixed in `upstream.py`; callers can't point it anywhere else. `limit` is at most 50.

### Rows you already have

If the agent already ran a search (JobSpy, a JobSpy MCP server, its own scraper), send the rows:

```bash
curl -X POST https://wematch-3cpm.onrender.com/v1/guard/rows \
  -H 'content-type: application/json' -d '{
  "format": "jobspy", "candidate_id": "c42",
  "rows": [{"title": "ML Intern", "company": "Acme", "location": "Remote",
            "job_url": "https://example.com/jobs/1", "description": "...",
            "min_amount": 600000, "max_amount": 720000, "interval": "yearly",
            "currency": "INR", "is_remote": true}]
}'
```

`format` is `jobspy` (the columns of `scrape_jobs(...).to_dict("records")`) or `unemployment_center`. Up to 100 rows. The source's labels (salary columns, `is_remote`) become the agent's fields, so the layer checks them against the description just as it does an agent's picks.

### Response

The normal `/v1/evaluate` output plus:

```json
"upstream": {
  "source": "jobspy", "fetched": 1, "ok": true,
  "normalised": [{"id": "...", "pay_monthly": {"low": 50000, "high": 60000, "currency": "INR"},
                  "remote_label": "remote", "url": "https://example.com/jobs/1"}]
}
```

Yearly pay is divided by 12 and hourly multiplied by 160 in `normalised`. The ×160 figure is only there so you can show a rough monthly number. The decision doesn't use it: 160 hours a month is an assumption, not something the listing says, so an hourly row has no verified monthly conversion and can't reach `send`. It stays verify with "No verified INR monthly conversion". Yearly pay is different, because dividing by 12 doesn't guess anything, so a complete yearly row can be `send`. If the source fails or returns nothing, the response is still 200 with `ok: false`, an `error`, and empty `decisions`, `deliver` and `next_actions`.

### Can a guarded row be `send`?

Yes. The guard calls the layer with `require_board_seen: false`, because an upstream row was never checked against the employer's own job board. That missing check comes back as a reason, "Not seen on the company's own job board (not checked)", with `freshness: "unchecked"`, and doesn't block `send` by itself. A row whose pay, remote rule and track floor are all settled by its own text is `send` and lands in `deliver`.

Rows still go to verify when something else is open, such as pay with no period, hourly pay (see above), or a remote tag that doesn't say India. The row's location is read even when its description is empty, which is common in JobSpy output: `is_remote: true` with a location of "Remote, United States" or "Remote - US" is `excluded` as remote only for people outside India, and a bare "Remote" is verify. JobSpy rows don't carry a track, so it's inferred from the title and text (see [Tracks](integration.md#tracks)). `ai_research` and `applied_ai` default to ₹10,000 and `software_engineering` to ₹20,000, so a complete ML or software row can be `send` with no saved floor. Only `other` has no default, and the guard never puts a row there. Show `deliver`, and show verify rows labelled unconfirmed, the same as for `/v1/evaluate`.

## MCP

Two tools do the same as the routes and return the same payloads (apart from `audited_at`):

- `audit_agent_output(candidate_id, items, transcript=None)`
- `guard_upstream_results(candidate_id, format, rows)`

The server's instructions tell the calling model to pass results from any job tool through `guard_upstream_results` before showing them, and to use `audit_agent_output` to check an answer it already gave.

With a JobSpy MCP server next to WEMATCH in the same client. There are a few community ones; the entry below is generic, so use the command from the one you install:

```json
{
  "mcpServers": {
    "jobs": {"command": "python", "args": ["/path/to/your_jobspy_server.py"]},
    "wematch": {"type": "http", "url": "https://wematch-3cpm.onrender.com/mcp/",
                "headers": {"X-API-Key": "wm_..."}}
  }
}
```

The model searches with the job server, then calls:

```json
{"name": "guard_upstream_results",
 "arguments": {"candidate_id": "c42", "format": "jobspy", "rows": ["...rows from jobspy..."]}}
```

For unemployment.center's own MCP or API, use `format: "unemployment_center"` the same way. Indeed's MCP and FetchJobs have no adapter yet; map their results to normal picks and use `evaluate_recommendations`.

## Limits

- unemployment.center's response shape couldn't be checked from the build machine. The adapter reads the common field names and ignores the rest, and is tested against a recorded fixture. One live call is needed before relying on it.
- Transcript parsing is rule-based and misses phrasings. Gaps are suggestions only.
- A claim is `claim_unsupported` only if the item has a description to check against.
- `applications: "open"` in `agent_claims` is `claim_unsupported` when the layer can't confirm it on the employer's job board. `/v1/evaluate` is softer with the same value on a pick: it still counts, but the decision's `freshness` is `"agent_reported"` with the reason "Applications open according to the agent; not checked on the employer's job board" (see [Open applications](integration.md#open-applications)).
