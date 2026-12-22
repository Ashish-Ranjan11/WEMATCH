"""Tests for the /v1 layer and the MCP tools."""
import json

from fastapi.testclient import TestClient

from layer import (CandidatePolicy, EvaluateRequest, FeedbackRequest,
                   PolicyStore, evaluate, sample_request)


def run(picks, **policy):
    return evaluate(EvaluateRequest(picks=picks, policy=CandidatePolicy(**policy)))


def by_id(result):
    return {d["id"]: d for d in result["decisions"]}


def test_sample_batch_ranks_fit_and_keeps_host_rank():
    r = evaluate(EvaluateRequest.model_validate(sample_request()))
    top = r["decisions"][0]
    assert top["id"] in ("vaiu-research", "warrous") and top["decision"] == "verify"
    assert by_id(r)["knowledge"]["decision"] == "excluded"
    assert "ruled out" in by_id(r)["knowledge"]["conflicts"][0]
    assert all(d["host_rank"] for d in r["decisions"])


def test_send_when_every_fact_is_confirmed():
    pick = {"id": "a", "title": "Acme — ML Intern", "description": "Model training in PyTorch",
            "location": "Remote (India)", "track": "ai_research", "pay": {"low": 30000, "high": 40000},
            "remote": True, "applications": "open"}
    r = run([pick], remote_only=True, interests=["ml"])
    assert r["deliver"] == ["a"] and r["next_actions"] == []


def test_unknowns_never_become_send_and_produce_a_plan():
    r = run([{"id": "b", "title": "Beta — Data Engineer", "description": "ETL pipelines",
              "remote": None}], remote_only=True)
    d = by_id(r)["b"]
    assert d["decision"] == "verify"
    plan = r["next_actions"][0]
    kinds = {s["type"] for s in plan["steps"]}
    assert {"ask_employer", "check_source"} <= kinds
    assert "remotely" in next(s["draft"] for s in plan["steps"] if s["type"] == "ask_employer")


def test_remote_is_ignored_when_candidate_does_not_need_it():
    pick = {"id": "c", "title": "Gamma — Backend", "track": "software_engineering",
            "pay": {"low": 25000, "high": 25000}, "remote": False, "applications": "open"}
    assert run([pick])["deliver"] == ["c"]
    assert run([pick], remote_only=True)["summary"]["excluded"] == 1


def test_hard_conflicts():
    picks = [
        {"id": "u", "title": "Unpaid — Intern", "pay": {"unpaid": True}, "applications": "open"},
        {"id": "d", "title": "Late — Intern", "deadline": "2020-01-01", "applications": "open",
         "pay": {"low": 50000, "high": 50000}},
        {"id": "x", "title": "Closed — Intern", "applications": "closed"},
    ]
    assert {d["decision"] for d in run(picks)["decisions"]} == {"excluded"}


def test_feedback_suppresses_repeats(tmp_path):
    store = PolicyStore(str(tmp_path / "layer.db"))
    store.put(CandidatePolicy(candidate_id="c1", interests=["ml"]))
    pick = [{"id": "r1", "title": "Repeat — ML Intern", "description": "deep learning"}]
    first = evaluate(EvaluateRequest(candidate_id="c1", picks=pick), store)
    assert first["decisions"][0]["decision"] == "verify"
    store.feedback(FeedbackRequest(candidate_id="c1", opportunity_id="r1", signal="rejected"))
    again = evaluate(EvaluateRequest(candidate_id="c1", picks=pick), store)
    assert again["decisions"][0]["decision"] == "suppress"
    assert store.history("c1")[0]["signal"] == "rejected"


def test_rest_and_mcp_surfaces():
    from pitch_app import app
    with TestClient(app) as c:
        r = c.post("/v1/evaluate", json=c.get("/v1/sample").json())
        assert r.status_code == 200 and r.json()["summary"]["excluded"] == 2
        assert c.post("/v1/evaluate", json={"picks": []}).status_code == 422
        assert "/v1/evaluate" in c.get("/openapi.json").json()["paths"]
        headers = {"accept": "application/json, text/event-stream"}
        tools = c.post("/mcp/", headers=headers, json={
            "jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}).json()
        names = {t["name"] for t in tools["result"]["tools"]}
        assert {"evaluate_recommendations", "record_feedback",
                "set_candidate_policy"} <= names
        out = c.post("/mcp/", headers=headers, json={
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "evaluate_recommendations", "arguments": {
                "candidate_id": "t", "picks": sample_request()["picks"]}}}).json()
        body = json.loads(out["result"]["content"][0]["text"])
        assert len(body["decisions"]) == 5


def test_draft_handles_plain_titles():
    r = run([{"id": "p", "title": "ML Intern, Acme", "remote": None}], remote_only=True)
    draft = r["next_actions"][0]["steps"][0]["draft"]
    assert draft.startswith("Hi, I'm interested in the ML Intern, Acme role.")
    r = run([{"id": "q", "title": "Acme — ML Intern", "remote": None}], remote_only=True)
    assert r["next_actions"][0]["steps"][0]["draft"].startswith("Hi Acme team, I'm interested in the ML Intern role.")


def test_remote_tag_alone_is_not_india_permission():
    pick = {"id": "r", "title": "Acme — ML Intern", "description": "Model training in PyTorch. Fully remote.",
            "track": "ai_research", "pay": {"low": 30000, "high": 30000}, "remote": True,
            "applications": "open"}
    d = run([pick], remote_only=True)["decisions"][0]
    assert d["decision"] == "verify" and any("remote" in u.lower() for u in d["unknowns"])


def test_listing_text_beats_agent_fields():
    pick = {"id": "t", "title": "Acme — ML Intern", "location": "Remote (India)",
            "description": "Remote within India. Stipend: INR 1,20,000 per annum.",
            "pay": {"low": 40000, "high": 40000}, "remote": True, "applications": "open"}
    d = run([pick], remote_only=True, floors={"ai_research": 15000, "applied_ai": 15000})["decisions"][0]
    assert d["decision"] == "excluded"
    assert any("disagrees with the listing" in r for r in d["reasons"])


def test_text_red_flags_reach_the_api():
    base = {"title": "Acme — ML Intern", "location": "Remote (India)", "remote": True,
            "pay": {"low": 30000, "high": 30000}, "applications": "open"}
    fee = run([{**base, "id": "f", "description": "Remote within India. Pay a refundable security deposit of ₹2,000."}],
              remote_only=True)["decisions"][0]
    filled = run([{**base, "id": "g", "description": "UPDATE: this position has been filled."}],
                 remote_only=True)["decisions"][0]
    assert fee["decision"] == "excluded" and filled["decision"] == "excluded"
