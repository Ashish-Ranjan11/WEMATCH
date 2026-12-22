import asyncio
import hashlib
import json
import sqlite3

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

import layer_api
import mcp_server
import security
from layer import PolicyStore
from pitch_app import app
from store import Store

MCP_HEADERS = {"accept": "application/json, text/event-stream", "content-type": "application/json"}


def key_line(tenant, raw):
    return f"{tenant}:{hashlib.sha256(raw.encode()).hexdigest()}"


@pytest.fixture
def keys(monkeypatch):
    monkeypatch.setenv("WEMATCH_API_KEYS", ",".join([key_line("a", "wm_key_a"), key_line("b", "wm_key_b")]))


@pytest.fixture
def stores(tmp_path, monkeypatch):
    # REST and MCP share one tmp database, like they share one in production
    store = PolicyStore(path=str(tmp_path / "layer.db"))
    monkeypatch.setattr(layer_api, "store", store)
    monkeypatch.setattr(mcp_server, "store", store)
    return store


def mcp_call(client, tool, args, key=None):
    headers = dict(MCP_HEADERS)
    if key:
        headers["x-api-key"] = key
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}}
    r = client.post("/mcp/", json=body, headers=headers)
    assert r.status_code == 200, r.text
    return json.loads(r.json()["result"]["content"][0]["text"])


# ------------------------------------------------------------------ keys (AC14)

def test_bad_key_is_401_and_no_key_is_public(keys, stores):
    client = TestClient(app)
    r = client.get("/v1/sample", headers={"x-api-key": "wm_wrong"})
    assert r.status_code == 401
    assert r.json() == {"detail": "invalid API key"}
    assert client.get("/v1/sample").status_code == 200
    assert client.get("/v1/sample", headers={"x-api-key": "wm_key_a"}).status_code == 200


def test_keys_are_only_checked_on_api_paths(keys):
    client = TestClient(app)
    assert client.get("/", headers={"x-api-key": "nope"}).status_code == 200
    assert client.get("/health", headers={"x-api-key": "nope"}).status_code == 200


def test_malformed_key_entries_are_ignored(monkeypatch):
    monkeypatch.setenv("WEMATCH_API_KEYS", "nohash, :abc ,bad tenant:" + "0" * 64 + "," + key_line("ok", "k"))
    assert security.configured_keys() == {hashlib.sha256(b"k").hexdigest(): "ok"}
    assert security.tenant_for_key("k") == "ok"
    assert security.tenant_for_key("K") is None


def test_no_keys_configured_means_every_key_is_rejected(monkeypatch):
    monkeypatch.delenv("WEMATCH_API_KEYS", raising=False)
    assert TestClient(app).get("/v1/sample", headers={"x-api-key": "anything"}).status_code == 401


# ------------------------------------------------------------- tenants (AC15)

def test_tenants_cannot_read_each_others_policy_over_rest(keys, stores):
    client = TestClient(app)
    put = client.put("/v1/candidates/same-id/policy", headers={"x-api-key": "wm_key_a"},
                     json={"remote_only": True, "skills": ["pytorch"]})
    assert put.status_code == 200
    a = client.get("/v1/candidates/same-id/policy", headers={"x-api-key": "wm_key_a"}).json()
    b = client.get("/v1/candidates/same-id/policy", headers={"x-api-key": "wm_key_b"}).json()
    public = client.get("/v1/candidates/same-id/policy").json()
    assert a["remote_only"] is True and a["skills"] == ["pytorch"]
    assert b["remote_only"] is False and b["skills"] == []
    assert public["skills"] == []


def test_feedback_is_per_tenant(keys, stores):
    client = TestClient(app)
    fb = {"candidate_id": "c9", "opportunity_id": "job-1", "signal": "rejected", "title": "Acme — ML Intern"}
    assert client.post("/v1/feedback", json=fb, headers={"x-api-key": "wm_key_a"}).status_code == 200
    a = client.get("/v1/candidates/c9/policy", headers={"x-api-key": "wm_key_a"}).json()
    b = client.get("/v1/candidates/c9/policy", headers={"x-api-key": "wm_key_b"}).json()
    assert a["rejected_ids"] == ["job-1"] and b["rejected_ids"] == []
    assert len(stores.history("c9")) == 0  # outside a request this is tenant public


def test_tenants_cannot_read_each_others_policy_over_mcp(keys, stores):
    with TestClient(app) as client:
        mcp_call(client, "set_candidate_policy", {"candidate_id": "shared", "policy": {"remote_only": True}},
                 key="wm_key_a")
        a = mcp_call(client, "get_candidate_policy", {"candidate_id": "shared"}, key="wm_key_a")
        b = mcp_call(client, "get_candidate_policy", {"candidate_id": "shared"}, key="wm_key_b")
        public = mcp_call(client, "get_candidate_policy", {"candidate_id": "shared"})
        # what tenant a saved over MCP is what tenant a reads over REST
        rest_a = client.get("/v1/candidates/shared/policy", headers={"x-api-key": "wm_key_a"}).json()
    assert a["policy"]["remote_only"] is True
    assert b["policy"]["remote_only"] is False
    assert public["policy"]["remote_only"] is False
    assert rest_a["remote_only"] is True


def test_bad_key_on_mcp_is_401(keys):
    with TestClient(app) as client:
        r = client.post("/mcp/", headers={**MCP_HEADERS, "x-api-key": "wm_wrong"},
                        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r.status_code == 401


def test_current_tenant_outside_a_request_is_public():
    assert security.current_tenant() == "public"


# ---------------------------------------------------------- storage migration

def test_old_single_tenant_rows_read_as_public(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE policies (cid TEXT PRIMARY KEY, body TEXT NOT NULL)")
    conn.execute("CREATE TABLE feedback (cid TEXT NOT NULL, oid TEXT NOT NULL, signal TEXT NOT NULL,"
                 " reason TEXT, at TEXT NOT NULL)")
    conn.execute("INSERT INTO policies VALUES (?,?)", ("old-cid", json.dumps({"candidate_id": "old-cid",
                                                                              "remote_only": True})))
    conn.execute("INSERT INTO feedback VALUES ('old-cid','job-3','rejected','too far','2026-01-01T00:00:00')")
    conn.commit()
    conn.close()

    store = Store(url="", path=str(path))
    assert store.get_policy("old-cid")["remote_only"] is True
    assert store.history("old-cid")[0]["opportunity_id"] == "job-3"

    # running it again (next startup) changes nothing
    store = Store(url="", path=str(path))
    assert store.get_policy("old-cid")["remote_only"] is True
    assert len(store.history("old-cid")) == 1

    # another tenant doesn't see the old rows, and can save the same cid
    token = security._tenant.set("a")
    try:
        assert store.get_policy("old-cid") is None
        assert store.history("old-cid") == []
        store.put_policy("old-cid", {"candidate_id": "old-cid", "remote_only": False})
        assert store.get_policy("old-cid")["remote_only"] is False
    finally:
        security._tenant.reset(token)
    assert store.get_policy("old-cid")["remote_only"] is True

    conn = sqlite3.connect(path)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    conn.close()
    assert "policies_v0" in tables and "policies" not in tables


# --------------------------------------------------------- rate limits (AC16)

def test_121st_public_request_in_a_minute_is_429(stores):
    client = TestClient(app)
    for _ in range(120):
        assert client.get("/v1/sample").status_code == 200
    r = client.get("/v1/sample")
    assert r.status_code == 429
    wait = int(r.headers["retry-after"])
    assert wait >= 1
    assert r.json()["detail"].startswith("Too many requests, try again in ")
    # the site itself isn't limited
    assert client.get("/").status_code == 200


def test_keyed_callers_get_their_own_bucket(keys, monkeypatch, stores):
    monkeypatch.setenv("WEMATCH_RATE_PUBLIC", "2")
    monkeypatch.setenv("WEMATCH_RATE_KEYED", "3")
    client = TestClient(app)
    assert [client.get("/v1/sample").status_code for _ in range(3)] == [200, 200, 429]
    codes = [client.get("/v1/sample", headers={"x-api-key": "wm_key_a"}).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    assert client.get("/v1/sample", headers={"x-api-key": "wm_key_b"}).status_code == 200


def test_body_over_1mb_is_413(stores):
    client = TestClient(app)
    big = b'{"picks": [], "pad": "' + b"x" * (1024 * 1024) + b'"}'
    r = client.post("/v1/evaluate", content=big, headers={"content-type": "application/json"})
    assert r.status_code == 413
    assert r.json() == {"detail": "request body too large"}


def test_streamed_body_without_length_is_counted(stores):
    # a chunked upload has no content-length, so the middleware counts bytes
    sub = FastAPI()

    @sub.post("/v1/echo")
    async def echo(request: Request):
        return {"n": len(await request.body())}

    wrapped = security.SecurityMiddleware(sub, max_body=100)

    def run(chunks):
        sent = []

        async def receive():
            body = chunks.pop(0)
            return {"type": "http.request", "body": body, "more_body": bool(chunks)}

        async def send(message):
            sent.append(message)

        scope = {"type": "http", "method": "POST", "path": "/v1/echo", "raw_path": b"/v1/echo",
                 "query_string": b"", "headers": [(b"content-type", b"application/octet-stream")],
                 "client": ("1.2.3.4", 1), "server": ("t", 80), "scheme": "http", "http_version": "1.1",
                 "root_path": ""}
        asyncio.run(wrapped(scope, receive, send))
        return sent[0]["status"], b"".join(m.get("body", b"") for m in sent[1:])

    assert run([b"a" * 60, b"b" * 30]) == (200, b'{"n":90}')
    status, body = run([b"a" * 60, b"b" * 60])
    assert status == 413 and json.loads(body) == {"detail": "request body too large"}


def test_model_calls_outside_a_request_are_never_throttled(monkeypatch):
    monkeypatch.setenv("WEMATCH_RATE_MODEL_PUBLIC", "1")
    assert all(security.charge_model_call() for _ in range(50))


def test_model_calls_inside_a_request_use_their_own_bucket(monkeypatch):
    monkeypatch.setenv("WEMATCH_RATE_MODEL_PUBLIC", "2")
    sub = FastAPI()

    @sub.get("/v1/charge")
    def charge():
        return {"allowed": [security.charge_model_call() for _ in range(3)], "tenant": security.current_tenant()}

    client = TestClient(security.SecurityMiddleware(sub))
    assert client.get("/v1/charge").json() == {"allowed": [True, True, False], "tenant": "public"}
    # the request bucket is separate, so plain requests still go through
    assert client.get("/v1/charge").json()["allowed"] == [False, False, False]


# ------------------------------------------------------------- health and site

def test_health_reports_db_and_reader(monkeypatch):
    monkeypatch.delenv("WEMATCH_READER", raising=False)
    body = TestClient(app).get("/health").json()
    assert body["status"] == "ok" and body["ok"] is True
    assert body["db"] == "sqlite"
    assert body["reader"] == "off"
    assert isinstance(body["listings"], int)
    assert "last_collected" in body


def test_home_demo_works_without_a_key(keys, stores):
    client = TestClient(app)
    sample = client.get("/v1/sample")
    assert sample.status_code == 200
    r = client.post("/v1/evaluate", json=sample.json())
    assert r.status_code == 200 and r.json()["decisions"]
    assert client.post("/v1/search", json={"query": "ml", "limit": 5}).status_code == 200
    assert client.get("/v1/listings/stats").status_code == 200
