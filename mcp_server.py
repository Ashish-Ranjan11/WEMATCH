"""MCP server for the layer.

    python mcp_server.py      # stdio, for local MCP clients

The web app also mounts it at /mcp (streamable HTTP).
"""
import functools
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from pydantic import ValidationError

from layer import (CandidatePolicy, EvaluateRequest, FeedbackRequest,
                   PolicyStore, evaluate, explain, policy_view, search)
from rectify import AuditRequest, audit
from rectify_api import GuardRowsRequest, guard_rows
from security import has_lone_surrogate

store = PolicyStore()


MAX_ERRORS = 5
MAX_LINE = 200


def _short(text: str, limit: int = MAX_LINE) -> str:
    return text if len(text) <= limit else text[:limit] + "…"


def validation_text(exc: ValidationError) -> str:
    """The same field and message a REST 422 carries, as one line per error.
    No input values and no links, and at most a few errors, so it stays short."""
    errors = exc.errors(include_url=False, include_input=False, include_context=False)
    lines = []
    for err in errors[:MAX_ERRORS]:
        loc = ".".join(str(x) for x in err.get("loc", ()))
        lines.append(_short(f"{loc}: {err['msg']}" if loc else err["msg"]))
    if len(errors) > MAX_ERRORS:
        lines.append(f"and {len(errors) - MAX_ERRORS} more")
    return "Invalid arguments: " + "; ".join(lines)


class Server(MCPServer):
    """MCPServer whose argument errors read like the REST 422.

    The SDK checks the top-level arguments itself and returns pydantic's full
    error dump (with a docs link) for a missing or mistyped one. This turns that
    into the same short text the tools give for errors further in.
    """

    async def call_tool(self, name, arguments, context=None):
        try:
            return await super().call_tool(name, arguments, context)
        except UnexpectedToolError:
            raise
        except ToolError as exc:
            cause = exc.__cause__
            if isinstance(cause, ValidationError):
                raise ToolError(validation_text(cause)) from cause
            if isinstance(cause, ToolError) and str(cause).startswith("Invalid arguments"):
                raise ToolError(_short(str(cause), 1500)) from cause
            raise


def tool(**kwargs):
    """mcp.tool, plus validation errors raised inside the body reach the agent.

    The SDK only passes on the text of a ToolError; anything else becomes a
    bare "Error executing tool", which leaves an agent guessing.
    """
    def wrap(fn):
        @functools.wraps(fn)
        def inner(*args, **kw):
            try:
                return fn(*args, **kw)
            except ValidationError as e:
                raise ToolError(validation_text(e)) from e
            except ValueError as e:
                raise ToolError(_short(f"Invalid arguments: {e}", 1000)) from e
        return mcp.tool(**kwargs)(inner)
    return wrap

mcp = Server(
    name="wematch",
    title="WEMATCH",
    instructions=(
        "Call evaluate_recommendations on your job picks before showing them "
        "(or search_listings if you have none) "
        "to a candidate. Show only `deliver` ids as recommendations; present "
        "`verify` picks as unconfirmed and run next_actions; never show "
        "`suppress` picks again. Save requirements with set_candidate_policy "
        "and report rejections or applications with record_feedback. "
        "After any other job tool returns results (Indeed, unemployment.center, "
        "jobspy-mcp and so on), pass them through guard_upstream_results before "
        "showing them. To check an answer you already gave, call audit_agent_output."),
    version="1.0.0",
)


@tool(description="Save a candidate's durable requirements: stipend floors per track "
          "(ai_research, software_engineering, applied_ai), remote_only, interests "
          "(ml, research, data, agents, web, backend, devops), skills and excluded_topics.")
def set_candidate_policy(candidate_id: str, policy: dict[str, Any]) -> dict:
    body = {**policy, "candidate_id": candidate_id}
    if has_lone_surrogate(body):
        raise ValueError("policy has text with an unpaired surrogate")
    return store.put(CandidatePolicy.model_validate(body)).model_dump()


@tool(description="Read a candidate's saved policy and feedback history.")
def get_candidate_policy(candidate_id: str) -> dict:
    return {"policy": policy_view(store.get(candidate_id)),
            "history": store.history(candidate_id)}


@tool(description="Evaluate job picks for a candidate. Each pick needs id and title; "
          "optionally description, track, pay {low, high, currency, period, unpaid}, "
          "remote, deadline, applications ('open'|'closed'), source, host_rank. "
          "Returns per-pick decisions, fit reasons and ranked next_actions.")
def evaluate_recommendations(candidate_id: str, picks: list[dict[str, Any]],
                             query: str = "") -> dict:
    return evaluate(EvaluateRequest(candidate_id=candidate_id, picks=picks, query=query), store)


@tool(description="Test feed: a plain keyword search over live listings WEMATCH collects from "
          "Indian startups' job boards, with every pick run through the layer. Use only if you "
          "have no listings of your own; otherwise send your picks to evaluate_recommendations.")
def search_listings(candidate_id: str, query: str = "", limit: int = 10) -> dict:
    return search(store.db, store.get(candidate_id), query, min(max(limit, 1), 50))


@tool(description="Explain one decision in plain language for the candidate.")
def explain_decision(candidate_id: str, picks: list[dict[str, Any]],
                     opportunity_id: str) -> str:
    result = evaluate(EvaluateRequest(candidate_id=candidate_id, picks=picks), store)
    return explain(result, opportunity_id)


@tool(description="Record a candidate signal (rejected, applied, saved, skipped, opened). "
          "Rejected and applied opportunities are suppressed in every future evaluation.")
def record_feedback(candidate_id: str, opportunity_id: str, signal: str,
                    reason: str = "", title: str = "") -> dict:
    fb = FeedbackRequest(candidate_id=candidate_id, opportunity_id=opportunity_id,
                         signal=signal, reason=reason, title=title or None)
    if has_lone_surrogate(fb.model_dump()):
        raise ValueError("feedback has text with an unpaired surrogate")
    return store.feedback(fb).model_dump()


@tool(description="Check what you already showed or told a candidate. Each item is a pick "
          "(id, title, description, ...) plus agent_action ('shown'|'applied'|'saved'|'hidden') "
          "and agent_claims {pay, remote, location, deadline, applications, text} with what you "
          "said about it. Optional transcript: [{role, content}]. Returns corrections (harmful, "
          "unflagged, missed, claim_contradicted, claim_unsupported), policy_gaps from the chat "
          "and the corrected list to show. Nothing is saved.")
def audit_agent_output(candidate_id: str, items: list[dict[str, Any]],
                       transcript: list[dict[str, Any]] | None = None) -> dict:
    req = AuditRequest(candidate_id=candidate_id, items=items, transcript=transcript)
    return audit(req, store)


@tool(description="Run results from another job source through the layer before showing "
          "them. format is 'jobspy' (JobSpy rows: title, company, location, job_url, description, "
          "min_amount, max_amount, interval, currency, is_remote) or 'unemployment_center' "
          "(items as that API returns them). Returns the usual decisions plus upstream.normalised "
          "with monthly pay.")
def guard_upstream_results(candidate_id: str, format: str, rows: list[dict[str, Any]]) -> dict:
    req = GuardRowsRequest(candidate_id=candidate_id, format=format, rows=rows)
    return guard_rows(req, store)


if __name__ == "__main__":
    import envfile
    envfile.load()
    mcp.run()
