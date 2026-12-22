"""MCP server for the layer.

    python mcp_server.py      # stdio, for local MCP clients

The web app also mounts it at /mcp (streamable HTTP).
"""
from typing import Any

from mcp.server.mcpserver import MCPServer

from layer import (CandidatePolicy, EvaluateRequest, FeedbackRequest,
                   PolicyStore, evaluate, explain, search)

store = PolicyStore()

mcp = MCPServer(
    name="wematch",
    title="WEMATCH",
    instructions=(
        "Call evaluate_recommendations on your job picks before showing them "
        "(or search_listings if you have none) "
        "to a candidate. Show only `deliver` ids as recommendations; present "
        "`verify` picks as unconfirmed and run next_actions; never show "
        "`suppress` picks again. Save requirements with set_candidate_policy "
        "and report rejections or applications with record_feedback."),
    version="1.0.0",
)


@mcp.tool(description="Save a candidate's durable requirements: stipend floors per track "
          "(ai_research, software_engineering, applied_ai), remote_only, interests "
          "(ml, research, data, agents, web, backend, devops), skills and excluded_topics.")
def set_candidate_policy(candidate_id: str, policy: dict[str, Any]) -> dict:
    body = {**policy, "candidate_id": candidate_id}
    return store.put(CandidatePolicy.model_validate(body)).model_dump()


@mcp.tool(description="Read a candidate's saved policy and feedback history.")
def get_candidate_policy(candidate_id: str) -> dict:
    return {"policy": store.get(candidate_id).model_dump(),
            "history": store.history(candidate_id)}


@mcp.tool(description="Evaluate job picks for a candidate. Each pick needs id and title; "
          "optionally description, track, pay {low, high, currency, period, unpaid}, "
          "remote, deadline, applications ('open'|'closed'), source, host_rank. "
          "Returns per-pick decisions, fit reasons and ranked next_actions.")
def evaluate_recommendations(candidate_id: str, picks: list[dict[str, Any]],
                             query: str = "") -> dict:
    return evaluate(EvaluateRequest(candidate_id=candidate_id, picks=picks, query=query), store)


@mcp.tool(description="Test feed: a plain keyword search over live listings WEMATCH collects from "
          "Indian startups' job boards, with every pick run through the layer. Use only if you "
          "have no listings of your own; otherwise send your picks to evaluate_recommendations.")
def search_listings(candidate_id: str, query: str = "", limit: int = 10) -> dict:
    return search(store.db, store.get(candidate_id), query, min(max(limit, 1), 50))


@mcp.tool(description="Explain one decision in plain language for the candidate.")
def explain_decision(candidate_id: str, picks: list[dict[str, Any]],
                     opportunity_id: str) -> str:
    result = evaluate(EvaluateRequest(candidate_id=candidate_id, picks=picks), store)
    return explain(result, opportunity_id)


@mcp.tool(description="Record a candidate signal (rejected, applied, saved, skipped, opened). "
          "Rejected and applied opportunities are suppressed in every future evaluation.")
def record_feedback(candidate_id: str, opportunity_id: str, signal: str,
                    reason: str = "", title: str = "") -> dict:
    fb = FeedbackRequest(candidate_id=candidate_id, opportunity_id=opportunity_id,
                         signal=signal, reason=reason, title=title or None)
    return store.feedback(fb).model_dump()


if __name__ == "__main__":
    mcp.run()
