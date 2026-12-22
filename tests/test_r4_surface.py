"""Round 4 fixes on the API surfaces: inf/NaN and deep nesting never give a
500, the REST 422 is capped, .env edge cases, rectify text and suggestions,
/v1/search with no matching word, --model-pass exit code, and GET on /mcp."""
import json
import logging
import os
import runpy
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import envfile
import ingest
import layer_api
import mcp_server
import model_reader as mr
import pitch_app
import rectify
import rectify_api
import security
import upstream
from layer import CandidatePolicy, PolicyStore
from listing_facts import extract
from pitch_app import app
from store import Store

JSON = {"content-type": "application/json"}
MCP_HEADERS = {"accept": "application/json, text/event-stream", "content-type": "application/json"}
BIDI = set("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")


@pytest.fixture
def stores(tmp_path, monkeypatch):
    s = PolicyStore(path=str(tmp_path / "r4.db"))
    for mod in (layer_api, rectify_api, mcp_server):
        monkeypatch.setattr(mod, "store", s)
    monkeypatch.setattr(upstream, "urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("network")))
    return s


@pytest.fixture
def client(stores):
    with TestClient(app) as c:
        yield c


def nested(n, key="picks", extra=b""):
    return b"{" + extra + b'"' + key.encode() + b'":' + b"[" * n + b"]" * n + b"}"


# ------------------------------------------------------- inf, NaN, nesting

@pytest.mark.parametrize("method,path,raw", [
    ("post", "/v1/evaluate", b'{"picks":[{"id":"1","title":"t","host_score":1e999}]}'),
    ("post", "/v1/evaluate", b'{"picks":[{"id":"1","title":"t","host_score":NaN}]}'),
    ("post", "/v1/evaluate", b'{"picks":[{"id":"1","title":"t","pay":{"low":1e999}}]}'),
    ("post", "/v1/evaluate", b'{"picks":[{"id":"1","title":"t","host_score":-Infinity}]}'),
    ("put", "/v1/candidates/inf/policy", b'{"floors":{"ai_research":-1e999}}'),
    ("post", "/v1/guard/rows", b'{"format":"jobspy","rows":[{"title":"t","min_amount":1e999}]}'),
    ("post", "/v1/audit", b'{"items":[{"id":"1","title":"t","agent_claims":{"pay":1E+999}}]}'),
    ("post", "/v1/feedback", b'{"candidate_id":"c","opportunity_id":"o","signal":"rejected","x":NaN}'),
    ("post", "/api/does-not-exist", b'{"x":Infinity}'),
])
def test_non_finite_numbers_are_a_422_not_a_500(client, stores, method, path, raw):
    r = getattr(client, method)(path, content=raw, headers=JSON)
    assert r.status_code == 422, r.text
    assert "finite" in r.json()["detail"][0]["msg"]
    assert stores.db.get_policy("inf") is None


def test_words_that_look_like_inf_in_text_are_fine(client):
    raw = b'{"picks":[{"id":"1","title":"NaN Labs \\u2014 Infinity Intern","description":"1e999 reasons"}]}'
    assert client.post("/v1/evaluate", content=raw, headers=JSON).status_code == 200
    # a small exponent is still a plain number
    raw = b'{"picks":[{"id":"1","title":"t","host_score":1e-999}]}'
    assert client.post("/v1/evaluate", content=raw, headers=JSON).status_code == 200


def test_echoed_input_is_always_encodable():
    assert pitch_app.short_input(float("inf")) == "inf"
    assert pitch_app.short_input({"low": float("-inf"), "high": float("nan")}) == {"low": "-inf", "high": "nan"}
    deep = []
    for _ in range(5000):
        deep = [deep]
    out = pitch_app.short_errors([{"type": "x", "loc": ("body",), "msg": "m", "input": deep}])
    json.dumps(out, allow_nan=False)


@pytest.mark.parametrize("n", [65, 1000, 10_000])
@pytest.mark.parametrize("path", ["/v1/evaluate", "/v1/audit", "/v1/guard/rows", "/api/does-not-exist",
                                  "/api/assistant/chat"])
def test_deep_nesting_is_a_422_on_any_route(client, path, n):
    for raw in (nested(n), nested(n, extra=b'"q":"\\ud83d\\ude00",')):
        r = client.post(path, content=raw, headers=JSON)
        assert r.status_code == 422, (path, n, r.text[:200])
        assert "levels deep" in r.json()["detail"][0]["msg"]
        assert len(r.content) < 300


def test_deep_nesting_with_no_content_type_is_a_422(client):
    r = client.post("/v1/evaluate", content=nested(1000), headers={})
    assert r.status_code == 422


def test_nesting_inside_a_string_does_not_count(client):
    title = "[" * 500 + "{" * 500 + '\\"' + "]" * 3
    raw = ('{"picks":[{"id":"1","title":"t","description":"' + title + '"}]}').encode()
    assert security.json_depth(raw) == 3
    assert client.post("/v1/evaluate", content=raw, headers=JSON).status_code == 200


def test_sixty_four_levels_is_still_parsed(client):
    # within the limit the route's own validation answers, briefly
    raw = b'{"picks":' + b"[" * 63 + b"]" * 63 + b"}"
    r = client.post("/v1/evaluate", content=raw, headers=JSON)
    assert r.status_code == 422 and r.json()["detail"][0]["type"] != "json_invalid"
    assert len(r.content) < 1000


def test_deep_nesting_on_mcp_is_a_json_rpc_parse_error(client):
    body = (b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"evaluate_recommendations",'
            b'"arguments":{"candidate_id":"x","picks":' + b"[" * 10000 + b"]" * 10000 + b"}}}")
    for path in ("/mcp", "/mcp/"):
        r = client.post(path, content=body, headers=MCP_HEADERS)
        assert r.status_code == 400
        assert r.json()["error"]["code"] == -32700


def test_text_guard_survives_recursion_in_its_own_parse(monkeypatch):
    monkeypatch.setattr(security, "MAX_DEPTH", 100_000)
    raw = nested(100_000, extra=b'"q":"\\ud83d\\ude00",')
    assert security.body_text_problem(raw) is None  # RecursionError is caught, the route answers


# ------------------------------------------------------------ 422 size cap

def test_rest_422_lists_at_most_twenty_errors(client):
    picks = [{"id": str(i), "title": None, "pay": "x", "host_score": "y"} for i in range(100)]
    r = client.post("/v1/evaluate", json={"picks": picks})
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert len(detail) <= 21
    assert detail[-1]["type"] == "too_many_errors" and detail[-1]["msg"].startswith("and ")
    assert "more error" in detail[-1]["msg"]
    assert len(r.content) < 8 * 1024


def test_huge_unknown_key_is_capped_in_loc(client):
    r = client.put("/v1/candidates/x/policy", json={"k" * 300_000: 1})
    assert r.status_code == 422 and len(r.content) < 1000
    loc = r.json()["detail"][0]["loc"]
    assert all(len(str(p)) <= 61 for p in loc)


def test_many_huge_keys_stay_under_eight_kb(client):
    body = {f"{i}" + "k" * 5000: "v" * 5000 for i in range(50)}
    r = client.put("/v1/candidates/x/policy", json=body)
    assert r.status_code == 422 and len(r.content) < 8 * 1024


def test_short_errors_counts_the_rest():
    errs = [{"type": "missing", "loc": ("body", "picks", i, "title"), "msg": "Field required"} for i in range(50)]
    out = pitch_app.short_errors(errs)
    assert len(out) == 21 and out[-1]["msg"] == "and 30 more errors"


def test_deep_loc_is_trimmed():
    loc = ("body",) + tuple(range(40))
    out = pitch_app.short_errors([{"type": "x", "loc": loc, "msg": "m"}])
    assert len(out[0]["loc"]) == pitch_app.LOC_PARTS + 1 and out[0]["loc"][-1] == "…"


# ------------------------------------------------------------------ .env

def test_env_nul_byte_skips_the_key(tmp_path, monkeypatch, caplog):
    f = tmp_path / ".env"
    f.write_bytes(b"R4_A=a\x00b\nR4_B=ok\n")
    monkeypatch.delenv("R4_A", raising=False)
    monkeypatch.delenv("R4_B", raising=False)
    with caplog.at_level(logging.WARNING, logger="wematch.envfile"):
        added = envfile.load(f)
    assert added == {"R4_B": "ok"} and "R4_A" not in os.environ
    assert "R4_A" in caplog.text and "NUL" in caplog.text
    monkeypatch.delenv("R4_B")


def test_env_nul_byte_does_not_stop_the_app_booting(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_bytes(b"R4_NUL=a\x00b\n")
    monkeypatch.setenv("WEMATCH_ENV_FILE", str(f))
    monkeypatch.delenv("R4_NUL", raising=False)
    assert envfile.load() == {}


def test_env_unclosed_quote_does_not_swallow_the_next_key(caplog):
    with caplog.at_level(logging.WARNING, logger="wematch.envfile"):
        out = envfile.parse('E3_A="\nE3_B="x"\nE3_C=1\n')
    assert out == {"E3_B": "x", "E3_C": "1"}
    assert "E3_A" in caplog.text


def test_env_unclosed_quote_before_export_line():
    assert envfile.parse("A='oops\nexport B=2\n") == {"B": "2"}


def test_env_multiline_value_still_works():
    text = 'PEM="-----BEGIN KEY-----\nMIIBCgKCAQEAx=\nabc==\n-----END KEY-----"\nNEXT=1\n'
    out = envfile.parse(text)
    assert out["PEM"] == "-----BEGIN KEY-----\nMIIBCgKCAQEAx=\nabc==\n-----END KEY-----"
    assert out["NEXT"] == "1"


def test_env_splits_only_on_newlines():
    assert envfile.parse("E3_A=1\u2028E3_B=2\n") == {"E3_A": "1\u2028E3_B=2"}
    assert envfile.parse('E3_A="x\x0cy"\n') == {"E3_A": "x\x0cy"}
    assert envfile.parse("E3_A=1\x85E3_B=2\r\nE3_C=3\r\n") == {"E3_A": "1\x85E3_B=2", "E3_C": "3"}


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs named pipes")
def test_env_fifo_is_skipped_without_blocking(tmp_path, caplog):
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    with caplog.at_level(logging.WARNING, logger="wematch.envfile"):
        assert envfile.load(fifo) == {}
    assert "not reading" in caplog.text


def test_env_device_and_directory_are_skipped(tmp_path):
    assert envfile.load(tmp_path) == {}
    if Path("/dev/zero").exists():
        assert envfile.load("/dev/zero") == {}


# ---------------------------------------------------------------- rectify

ONSITE = ("Machine learning internship at our Pune office, on-site only. "
          "Stipend: ₹20,000 per month.")


def test_note_to_candidate_has_no_bidi_controls(client):
    title = "Acme\u202e\u2066\u061c\u200f — ML Intern"
    body = {"policy": {"remote_only": True, "floors": {"applied_ai": 10000}},
            "items": [{"id": "b1", "title": title, "description": ONSITE, "agent_action": "applied"}]}
    out = client.post("/v1/audit", json=body).json()
    c = out["corrections"][0]
    assert c["note_to_candidate"] and "Acme" in c["note_to_candidate"]
    for text in (c["note_to_candidate"], c["why"], *c["reasons"], *c["conflicts"]):
        assert not set(text) & BIDI, text
    # the title field is the agent's own, echoed back exactly as sent
    assert c["title"] == title


def test_audit_echoes_ids_and_user_words_as_sent(client):
    body = {"policy": {"remote_only": False},
            "items": [{"id": "id\u202e1", "title": "Acme — ML Intern", "description": ONSITE, "agent_action": "shown"}],
            "transcript": [{"role": "user", "content": "remote  only\u2067 please"}]}
    out = client.post("/v1/audit", json=body).json()
    assert out["corrections"][0]["opportunity_id"] == "id\u202e1"
    gap = next(g for g in out["policy_gaps"] if g["field"] == "remote_only")
    assert gap["user_said"] == "remote  only\u2067 please"


def test_data_engineering_suggests_that_topic_not_all_of_data(client):
    body = client.get("/v1/audit/sample").json()
    out = client.post("/v1/audit", json=body).json()
    gap = next(g for g in out["policy_gaps"] if g["field"] == "excluded_topics")
    assert gap["stated"] == "data engineering"
    assert "data" not in out["suggested_policy"]["excluded_topics"]
    assert "data engineering" in out["suggested_policy"]["excluded_topics"]
    # Warrous "AI and Data Engineering" still shows up as failing what was said
    assert out["would_fail_stated_constraint"] == ["warrous"]


def test_plain_no_data_still_suggests_data():
    items = [rectify.AuditItem(id="d1", title="Acme — Data Science Intern", description=ONSITE)]
    turn = rectify.Turn(role="user", content="no data roles please")
    gaps, patch = rectify.stated_constraints([turn], CandidatePolicy(), items)
    assert patch["excluded_topics"] == ["data"]


def test_data_engineering_leaves_data_science_alone(client):
    remote = ("Fully remote, open to students anywhere in India. Stipend: ₹20,000 per month. "
              "Work on models and analysis.")
    body = {"policy": {"floors": {"applied_ai": 10000, "other": 10000}},
            "items": [{"id": "ds", "title": "Acme — Data Scientist Intern", "description": remote},
                      {"id": "de", "title": "Beta — Data Engineering Intern", "description": remote}],
            "transcript": [{"role": "user", "content": "I'm not doing data engineering."}]}
    out = client.post("/v1/audit", json=body).json()
    assert out["suggested_policy"]["excluded_topics"] == ["data engineering"]
    assert "ds" not in out["would_fail_stated_constraint"]


def test_saved_data_engineering_is_not_a_gap_again():
    items = [rectify.AuditItem(id="d1", title="Acme — ML Intern", description=ONSITE)]
    turn = rectify.Turn(role="user", content="not doing data engineering")
    gaps, patch = rectify.stated_constraints(
        [turn], CandidatePolicy(excluded_topics=["data engineering"]), items)
    assert gaps == [] and "excluded_topics" not in patch


def test_empty_items_has_a_friendly_message(client):
    r = client.post("/v1/audit", json={"items": []})
    assert r.status_code == 422
    err = r.json()["detail"][0]
    assert err["msg"] == "Send at least one item to audit"
    assert err["type"] == "too_short" and err["loc"] == ["body", "items"]  # the site maps this type


def test_empty_items_over_mcp_says_the_same(client):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "audit_agent_output", "arguments": {"candidate_id": "x", "items": []}}}
    r = client.post("/mcp/", json=body, headers=MCP_HEADERS)
    text = r.json()["result"]["content"][0]["text"]
    assert "Send at least one item to audit" in text


# ---------------------------------------------------------------- search

def seeded(stores):
    items = [
        {"id": "lever:acme:1", "external_id": "1", "company": "Acme", "title": "Machine Learning Intern",
         "location": "India", "workplace": "remote", "url": "https://jobs.lever.co/acme/1",
         "description": "Train PyTorch models. Remote within India. Stipend of 25k/month.", "content_hash": "a1"},
        {"id": "lever:acme:2", "external_id": "2", "company": "Acme", "title": "Backend Intern",
         "location": "India", "workplace": "remote", "url": "https://jobs.lever.co/acme/2",
         "description": "FastAPI and Postgres. Remote within India. Stipend of 20k/month.", "content_hash": "a2"},
    ]
    stores.db.upsert_board("lever", "acme", items, extract)


def test_search_with_no_matching_word_returns_nothing(client, stores):
    seeded(stores)
    r = client.post("/v1/search", json={"query": "asdfgh qwerty zzz"})
    assert r.status_code == 200
    body = r.json()
    assert body["decisions"] == [] and body["deliver"] == []
    assert body["searched"] == 2 and sum(body["summary"].values()) == 0


def test_search_with_a_matching_word_still_ranks_everything(client, stores):
    seeded(stores)
    body = client.post("/v1/search", json={"query": "backend zzz"}).json()
    assert len(body["decisions"]) == 2 and body["decisions"][0]["title"].endswith("Backend Intern")
    # "ML" finds the listing that only says "machine learning"
    assert len(client.post("/v1/search", json={"query": "ML"}).json()["decisions"]) == 2


def test_empty_query_browses_everything(client, stores):
    seeded(stores)
    assert len(client.post("/v1/search", json={"query": ""}).json()["decisions"]) == 2
    # filler words alone are treated like an empty query
    assert len(client.post("/v1/search", json={"query": "find me jobs"}).json()["decisions"]) == 2


def test_query_words():
    assert layer_api.query_words("Find me C++ and node.js jobs, ML!") == ["c++", "node.js", "ml"]


# ------------------------------------------------------------ model pass

ITEM = {"id": "lever:vyom:1", "external_id": "1", "company": "Vyom Labs", "title": "Machine Learning Intern",
        "location": "India", "workplace": None, "url": "https://jobs.lever.co/vyom/1",
        "description": "Train PyTorch models for speech. You can do this job from your home anywhere in India. "
                       "The stipend is twenty-two thousand rupees every month.",
        "content_hash": "h1"}


class Broken:
    provider = model = "broken"

    def complete(self, prompt):
        raise mr.ReaderError("http 401")


def run_ingest_main(monkeypatch, tmp_path, client):
    db = tmp_path / "mp.db"
    Store(url="", path=str(db)).upsert_board("lever", "vyom", [ITEM], extract)
    monkeypatch.setenv("WEMATCH_DB", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(mr, "client_from_env", lambda: client)
    monkeypatch.setattr(sys, "argv", ["ingest.py", "--model-pass"])
    with pytest.raises(SystemExit) as e:
        runpy.run_path(ingest.__file__, run_name="__main__")
    return e.value.code


def test_model_pass_exits_non_zero_when_every_call_failed(monkeypatch, tmp_path, capsys):
    assert run_ingest_main(monkeypatch, tmp_path, Broken()) == 1
    err = capsys.readouterr().err
    assert "1 model calls, 1 failed" in err


def test_model_pass_exits_zero_when_calls_work(monkeypatch, tmp_path):
    assert run_ingest_main(monkeypatch, tmp_path, mr.FixtureClient({})) == 0


def test_all_calls_failed():
    assert ingest.all_calls_failed({"calls": 3, "failed": 3})
    assert not ingest.all_calls_failed({"calls": 3, "failed": 2})
    assert not ingest.all_calls_failed({"calls": 0, "failed": 0})  # nothing to read is fine


# ------------------------------------------------------------------- MCP

@pytest.mark.parametrize("path", ["/mcp", "/mcp/"])
def test_mcp_get_event_stream_is_a_405(client, path):
    r = client.get(path, headers={"accept": "text/event-stream"})
    assert r.status_code == 405
    assert r.headers["allow"] == "POST"
    assert r.json()["error"]["code"] == -32600


def test_mcp_get_still_needs_a_valid_key(client, monkeypatch):
    monkeypatch.setenv("WEMATCH_API_KEYS", "acme:" + "0" * 64)
    r = client.get("/mcp", headers={"accept": "text/event-stream", "x-api-key": "wrong"})
    assert r.status_code == 401


def test_mcp_post_still_works_after_the_get_rule(client):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    r = client.post("/mcp", json=body, headers=MCP_HEADERS)
    assert r.status_code == 200 and len(r.json()["result"]["tools"]) == 8


@pytest.mark.parametrize("method,path", [("get", "/mcp"), ("get", "/mcp/"), ("post", "/mcp"), ("post", "/mcp/")])
def test_mcp_without_lifespan_is_a_503_not_a_crash(monkeypatch, method, path):
    # TestClient without "with" never runs startup, so the MCP app was never built
    monkeypatch.setattr(pitch_app.mcp_mount, "app", None)
    c = TestClient(app, raise_server_exceptions=True)
    kw = {"json": {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}} if method == "post" else {}
    r = getattr(c, method)(path, headers={"accept": "application/json"}, **kw)
    assert r.status_code == 503
    assert r.json() == {"detail": "MCP server not started"}


def test_mcp_app_is_cleared_after_shutdown():
    with TestClient(app) as c:
        assert pitch_app.mcp_mount.app is not None
        assert c.get("/health").status_code == 200
    assert pitch_app.mcp_mount.app is None
