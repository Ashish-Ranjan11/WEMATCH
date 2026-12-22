"""Upstream adapters, /v1/guard/* and the two MCP tools. No network anywhere."""
import asyncio
import io
import json
import math
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import mcp_server
import rectify
import rectify_api
import upstream
from layer import CandidatePolicy, FeedbackRequest, PolicyStore

FIX = Path(__file__).resolve().parent / "fixtures"
ML = {"remote_only": True, "internships_only": True, "interests": ["ml"], "excluded_topics": ["devops"],
      "floors": {"ai_research": 15000, "applied_ai": 15000, "software_engineering": 20000}}


def rows():
    return json.loads((FIX / "jobspy_rows.json").read_text())


def uc_body():
    return json.loads((FIX / "unemployment_center_sample.json").read_text())


@pytest.fixture
def store(tmp_path, monkeypatch):
    s = PolicyStore(str(tmp_path / "guard.db"))
    monkeypatch.setattr(rectify_api, "store", s)
    monkeypatch.setattr(mcp_server, "store", s)
    return s


@pytest.fixture
def client(store):
    app = FastAPI()
    app.include_router(rectify_api.router)
    return TestClient(app)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("tried to reach the network")
    monkeypatch.setattr(upstream, "urlopen", refuse)
    monkeypatch.setattr(rectify_api, "fetch", lambda *a, **k: refuse())


# ------------------------------------------------------------ adapters

def test_jobspy_row_mapping():
    o = upstream.from_jobspy_row(rows()[0])
    assert o.id == "in-8f2c1a"
    assert o.title == "Acme Analytics — Machine Learning Intern"
    # ₹3.6L a year arrives as ₹30k a month, so the floor check can run on it
    assert o.pay.model_dump() == {"low": 30000, "high": 30000, "currency": "INR", "period": "month", "unpaid": False}
    assert o.remote is True and o.internship is True
    assert o.source == "https://careers.acmeanalytics.example/jobs/ml-intern"
    assert "\n" in o.description   # line breaks kept for sentence splitting


def test_jobspy_dataframe_quirks():
    # rows from DataFrame.to_dict("records") carry NaN for empty cells
    row = {"title": "Backend Intern", "company": "Kite", "job_url": "https://x.example/1", "description": math.nan,
           "min_amount": math.nan, "max_amount": math.nan, "interval": math.nan, "currency": math.nan,
           "is_remote": math.nan, "location": math.nan, "job_type": "fulltime"}
    o = upstream.from_jobspy_row(row)
    assert o.pay is None and o.remote is None and o.description == "" and o.internship is None
    assert o.id.startswith("jobspy-")
    weekly = upstream.from_jobspy_row({**row, "min_amount": 3000, "interval": "weekly", "currency": "INR"})
    assert weekly.pay.period == "month" and weekly.pay.low == 13000
    yearly = upstream.from_jobspy_row({**row, "min_amount": 240000, "max_amount": 300000,
                                       "interval": "yearly", "currency": "INR"})
    assert (yearly.pay.period, yearly.pay.low, yearly.pay.high) == ("month", 20000, 25000)
    usd = upstream.from_jobspy_row({**row, "min_amount": 60000, "interval": "yearly", "currency": "USD"})
    assert usd.pay.period == "year" and usd.pay.low == 60000
    hourly = upstream.from_jobspy_row({**row, "min_amount": 400, "interval": "hourly", "currency": "INR"})
    assert hourly.pay.period == "hour" and hourly.pay.low == 400
    daily = upstream.from_jobspy_row({**row, "min_amount": 800, "interval": "daily", "currency": "INR"})
    assert daily.pay is None
    no_currency = upstream.from_jobspy_row({**row, "min_amount": 30000, "interval": "monthly"})
    assert no_currency.pay is None
    with pytest.raises(ValueError):
        upstream.from_jobspy_row({"company": "Kite"})


def test_unemployment_center_mapping():
    a, b = (upstream.from_unemployment_center(x) for x in uc_body()["jobs"])
    assert a.title == "Riverbank Health — Data Science Intern"
    assert a.pay.period == "month" and a.pay.low == 20000 and a.remote is True and a.internship is True
    assert b.pay.period == "year" and b.pay.currency == "USD" and b.remote is False
    flat = upstream.from_unemployment_center({"job_title": "ML Intern", "company_name": "Acme",
                                              "salary_min": "25,000", "salary_currency": "INR",
                                              "salary_period": "month", "workplace_type": "Remote",
                                              "locations": ["Pune", "Remote"], "link": "https://a.example"})
    assert flat.pay.low == 25000 and flat.remote is True and flat.location == "Pune, Remote"


def test_monthly_normalisation():
    assert upstream.monthly({"low": 360000, "high": 480000, "period": "year", "currency": "INR"}) == \
        {"low": 30000, "high": 40000, "currency": "INR"}
    assert upstream.monthly({"low": 30, "high": 35, "period": "hour", "currency": "USD"}) == \
        {"low": 4800, "high": 5600, "currency": "USD"}
    assert upstream.monthly({"low": None, "high": 20000, "period": "month", "currency": "INR"})["low"] == 20000
    assert upstream.monthly(None) is None


# ------------------------------------------------------------ fetch

class FakeResponse(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def test_fetch_uses_fixed_url_and_injected_http():
    seen = {}

    def http(req, timeout):
        seen["url"], seen["timeout"] = req.full_url, timeout
        return FakeResponse(json.dumps(uc_body()).encode())

    items = upstream.fetch_unemployment_center("ml intern", location="India", limit=1, http=http)
    assert len(items) == 1 and items[0]["id"] == "uc-5521"
    assert seen["url"].startswith(upstream.UNEMPLOYMENT_CENTER_URL + "?")
    assert "q=ml+intern" in seen["url"] and "location=India" in seen["url"] and seen["timeout"] == 8


@pytest.mark.parametrize("payload", [b"not json", b'{"message": "rate limited"}', b'"nope"'])
def test_fetch_bad_bodies_raise_upstream_error(payload):
    with pytest.raises(upstream.UpstreamError):
        upstream.fetch_unemployment_center("x", http=lambda req, timeout: FakeResponse(payload))


def test_fetch_timeout_raises_upstream_error():
    def http(req, timeout):
        raise TimeoutError("timed out")
    with pytest.raises(upstream.UpstreamError, match="TimeoutError"):
        upstream.fetch_unemployment_center("x", http=http)


# ------------------------------------------------------------ routes

def test_guard_rows_jobspy_fixture(client):
    # AC10: yearly salary, US-only remote, fee
    out = client.post("/v1/guard/rows", json={"format": "jobspy", "rows": rows(), "policy": ML}).json()
    up = out["upstream"]
    assert up["ok"] is True and up["fetched"] == 3 and up["source"] == "jobspy"
    pay = {n["id"]: n["pay_monthly"] for n in up["normalised"]}
    assert pay["in-8f2c1a"] == {"low": 30000, "high": 30000, "currency": "INR"}
    assert pay["li-3390114"] == {"low": 4800, "high": 5600, "currency": "USD"}
    dec = {d["id"]: d for d in out["decisions"]}
    # complete row: freshness is a reason, not a blocker
    assert dec["in-8f2c1a"]["decision"] == "send"
    assert any("job board" in r for r in dec["in-8f2c1a"]["reasons"])
    assert "No verified INR monthly conversion" not in dec["in-8f2c1a"]["unknowns"]
    assert "Entire stated range meets role floor" in dec["in-8f2c1a"]["reasons"]
    assert "No verified INR monthly conversion" in dec["li-3390114"]["unknowns"]
    assert dec["li-3390114"]["decision"] == "excluded"
    assert "Remote only for people outside India" in dec["li-3390114"]["conflicts"]
    assert dec["gl-77ab"]["decision"] == "excluded"
    assert "Asks the candidate to pay a fee" in dec["gl-77ab"]["conflicts"]
    assert out["deliver"] == ["in-8f2c1a"]


def test_guard_rows_skips_unreadable_rows(client):
    bad = [{"company": "No title"}, {"title": "x" * 10, "min_amount": "lots"}]
    out = client.post("/v1/guard/rows", json={"format": "jobspy", "rows": bad + rows()[:1], "policy": ML}).json()
    assert out["upstream"]["skipped"] == 1 and len(out["decisions"]) == 2


def test_guard_rows_empty_and_limits(client):
    out = client.post("/v1/guard/rows", json={"format": "jobspy", "rows": []}).json()
    assert out["decisions"] == [] and out["deliver"] == [] and out["next_actions"] == []
    assert out["summary"] == {"send": 0, "verify": 0, "excluded": 0, "suppress": 0}
    too_many = [rows()[0]] * 101
    assert client.post("/v1/guard/rows", json={"format": "jobspy", "rows": too_many}).status_code == 422
    assert client.post("/v1/guard/rows", json={"format": "indeed", "rows": []}).status_code == 422


def test_guard_rows_uses_saved_policy(client, store):
    # rejections only come in through feedback; a policy PUT keeps the stored ones
    store.put(CandidatePolicy(candidate_id="g1"))
    store.feedback(FeedbackRequest(candidate_id="g1", opportunity_id="gl-77ab", signal="rejected"))
    out = client.post("/v1/guard/rows", json={"format": "jobspy", "rows": rows(), "candidate_id": "g1"}).json()
    assert {d["id"]: d["decision"] for d in out["decisions"]}["gl-77ab"] == "suppress"


def test_guard_search_with_fake_fetcher(client, monkeypatch):
    calls = []

    def fake(query, location=None, limit=20):
        calls.append((query, location, limit))
        return uc_body()["jobs"]

    monkeypatch.setattr(rectify_api, "fetch", fake)
    out = client.post("/v1/guard/search", json={"query": "data science intern", "location": "India",
                                                "limit": 5, "policy": ML}).json()
    assert calls == [("data science intern", "India", 5)]
    assert out["upstream"]["ok"] is True and out["upstream"]["source"] == "unemployment_center"
    dec = {d["id"]: d["decision"] for d in out["decisions"]}
    assert dec == {"uc-5521": "send", "uc-5522": "excluded"}


def test_guard_search_failing_fetcher_is_200(client, monkeypatch):
    # AC11
    def broken(query, location=None, limit=20):
        raise upstream.UpstreamError("URLError: <urlopen error [Errno -3] Temporary failure in name resolution>")

    monkeypatch.setattr(rectify_api, "fetch", broken)
    r = client.post("/v1/guard/search", json={"query": "ml intern", "policy": ML})
    assert r.status_code == 200
    out = r.json()
    assert out["upstream"]["ok"] is False and "URLError" in out["upstream"]["error"]
    assert out["decisions"] == [] and out["deliver"] == [] and out["next_actions"] == []


def test_guard_search_rejects_other_sources_and_big_limits(client):
    assert client.post("/v1/guard/search", json={"query": "x", "source": "linkedin"}).status_code == 422
    assert client.post("/v1/guard/search", json={"query": "x", "limit": 51}).status_code == 422
    assert client.post("/v1/guard/search", json={"query": "x", "url": "https://evil.example"}).status_code == 422


# ------------------------------------------------------------ MCP

def call(name, args):
    res = asyncio.run(mcp_server.mcp.call_tool(name, args))
    return json.loads(res.content[0].text)


def test_mcp_lists_eight_tools():
    # AC12
    names = {t.name for t in asyncio.run(mcp_server.mcp.list_tools())}
    assert len(names) == 8
    assert {"audit_agent_output", "guard_upstream_results"} <= names
    assert "guard_upstream_results" in mcp_server.mcp.instructions
    assert "audit_agent_output" in mcp_server.mcp.instructions


def test_mcp_guard_matches_rest(client, store):
    store.put(CandidatePolicy.model_validate({**ML, "candidate_id": "m1"}))
    rest = client.post("/v1/guard/rows", json={"format": "jobspy", "rows": rows(), "candidate_id": "m1"}).json()
    tool = call("guard_upstream_results", {"candidate_id": "m1", "format": "jobspy", "rows": rows()})
    assert tool == rest


def test_mcp_audit_matches_rest(client, store):
    sample = rectify.sample_audit_request()
    store.put(CandidatePolicy.model_validate({**sample["policy"], "candidate_id": "m2"}))
    items, transcript = sample["items"], sample["transcript"]
    rest = client.post("/v1/audit", json={"candidate_id": "m2", "items": items, "transcript": transcript}).json()
    tool = call("audit_agent_output", {"candidate_id": "m2", "items": items, "transcript": transcript})
    rest.pop("audited_at")
    tool.pop("audited_at")
    assert tool == rest
    assert {c["error"] for c in tool["corrections"]} >= {"harmful", "missed", "claim_contradicted"}
