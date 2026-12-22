"""Round 3 fixes on the API surfaces: bad unicode, .env parsing, rate limit
buckets, short 422s, MCP argument errors, rectify policy source and tracks,
/mcp without a slash, and feedback surviving a policy re-save."""
import hashlib
import logging
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import envfile
import ingest
import layer_api
import mcp_server
import rectify_api
import security
import upstream
from layer import CandidatePolicy, PolicyStore
from pitch_app import app

MCP_HEADERS = {"accept": "application/json, text/event-stream", "content-type": "application/json"}
JSON = {"content-type": "application/json"}
LISTING = ("Machine learning internship. Fully remote, open to students anywhere in India. "
           "Stipend: ₹20,000 per month. You will train PyTorch models.")


@pytest.fixture
def stores(tmp_path, monkeypatch):
    s = PolicyStore(path=str(tmp_path / "r3.db"))
    for mod in (layer_api, rectify_api, mcp_server):
        monkeypatch.setattr(mod, "store", s)
    monkeypatch.setattr(upstream, "urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("network")))
    return s


@pytest.fixture
def client(stores):
    with TestClient(app) as c:
        yield c


def mcp_call(client, tool, args, path="/mcp/"):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}}
    r = client.post(path, json=body, headers=MCP_HEADERS)
    assert r.status_code == 200, r.text
    return r.json()["result"]


def key_line(tenant, raw):
    return f"{tenant}:{hashlib.sha256(raw.encode()).hexdigest()}"


# ------------------------------------------------------------ bad unicode

@pytest.mark.parametrize("method,path,raw", [
    ("post", "/v1/evaluate", b'{"picks":[{"id":"\\udfff","title":"t"}]}'),
    ("post", "/v1/audit", b'{"items":[{"id":"u","title":"Acme \\ud800 ML Intern","agent_action":"shown"}]}'),
    ("put", "/v1/candidates/sur/policy", b'{"skills":["py\\ud83d"]}'),
    ("post", "/v1/feedback", b'{"candidate_id":"c","opportunity_id":"\\udc00","signal":"rejected"}'),
    ("post", "/api/assistant/chat", b'{"message":"hi \\ud800"}'),
])
def test_lone_surrogate_is_a_422_on_any_route(client, stores, method, path, raw):
    r = getattr(client, method)(path, content=raw, headers=JSON)
    assert r.status_code == 422, r.text
    err = r.json()["detail"][0]
    assert err["loc"] == ["body"] and "surrogate" in err["msg"]
    assert len(r.content) < 200
    assert stores.db.get_policy("sur") is None


def test_invalid_utf8_body_is_a_422(client):
    r = client.post("/v1/evaluate", content=b'{"picks":[{"id":"\xff\xfe","title":"t"}]}', headers=JSON)
    assert r.status_code == 422
    assert r.json() == {"detail": [{"type": "json_invalid", "loc": ["body"],
                                    "msg": "request body is not valid UTF-8"}]}


def test_proper_surrogate_pair_still_works(client, stores):
    r = client.put("/v1/candidates/emoji/policy", content=b'{"skills":["py \\ud83d\\ude00"]}', headers=JSON)
    assert r.status_code == 200, r.text
    assert stores.get("emoji").skills == ["py \U0001F600"]
    # an escaped backslash followed by "ud800" is plain text, not a surrogate
    r = client.put("/v1/candidates/slash/policy", content=b'{"skills":["\\\\ud800"]}', headers=JSON)
    assert r.status_code == 200, r.text


def test_mcp_with_lone_surrogate_is_never_a_500(client):
    raw = (b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"set_candidate_policy",'
           b'"arguments":{"candidate_id":"x","policy":{"skills":["\\ud800"]}}}}')
    r = client.post("/mcp/", content=raw, headers=MCP_HEADERS)
    assert r.status_code == 422


def test_surrogates_never_reach_the_store_from_code(stores):
    bad = CandidatePolicy(candidate_id="c", skills=["py\ud800"])
    with pytest.raises(HTTPException) as e:
        layer_api.put_policy("c", bad)
    assert e.value.status_code == 422
    assert stores.db.get_policy("c") is None
    with pytest.raises(ValueError):
        mcp_server.set_candidate_policy.__wrapped__("c", {"skills": ["py\ud800"]})


def test_ingest_scrubs_surrogates_from_feeds(stores, monkeypatch):
    import collectors

    class Reply:
        def __init__(self, body):
            self.body = body

        def read(self):
            return self.body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(collectors, "urlopen", lambda req, timeout=30: Reply(b'{"jobs":[{"title":"ML \\ud800"}]}'))
    assert collectors.get_json("https://example.com") == {"jobs": [{"title": "ML \ufffd"}]}

    def fetch(board, company):
        return [{"id": "fake:b:1", "source": "fake", "board": "b", "external_id": "1", "company": company,
                 "title": "ML Intern \ud800", "description": "Remote. \udfff Stipend ₹20,000 per month.",
                 "location": "India", "url": "https://x/1", "content_hash": "h1"}]
    totals = ingest.run(store=stores.db, sources=[{"source": "fake", "board": "b", "company": "Acme"}],
                        fetchers={"fake": fetch})
    assert totals["boards_ok"] == 1 and totals["new"] == 1
    assert [r["title"] for r in stores.db.open_listings()] == ["ML Intern \ufffd"]
    assert security.scrub_surrogates({"a": ["x\ud800y"]}) == {"a": ["x\ufffdy"]}


def test_has_lone_surrogate():
    assert security.has_lone_surrogate({"a": [1, {"b": "\udc00"}]})
    assert security.has_lone_surrogate({"\ud800": 1})
    assert not security.has_lone_surrogate({"a": ["\U0001F600", None, 3]})


# ------------------------------------------------------------------ .env

def test_env_bom_is_dropped(tmp_path, monkeypatch):
    assert envfile.parse("\ufeffWEMATCH_TRUSTED_HOPS=1\nX=1") == {"WEMATCH_TRUSTED_HOPS": "1", "X": "1"}
    f = tmp_path / ".env"
    f.write_bytes("WEMATCH_R3_BOM=yes\n".encode("utf-8-sig"))
    monkeypatch.delenv("WEMATCH_R3_BOM", raising=False)
    assert envfile.load(f) == {"WEMATCH_R3_BOM": "yes"}
    monkeypatch.delenv("WEMATCH_R3_BOM")


def test_env_quoted_value_with_trailing_comment():
    text = 'GROQ_API_KEY="gsk_abc"  # groq key\nB=\'x y\'\t# note\nC="a # b" # c'
    assert envfile.parse(text) == {"GROQ_API_KEY": "gsk_abc", "B": "x y", "C": "a # b"}


def test_env_multiline_quoted_value():
    assert envfile.parse('A="line1\nline2"\nB=2') == {"A": "line1\nline2", "B": "2"}
    assert envfile.parse("KEY='-----BEGIN-----\nabc\n-----END-----'\nC=3") == \
        {"KEY": "-----BEGIN-----\nabc\n-----END-----", "C": "3"}


def test_env_broken_quotes_skip_the_key(caplog):
    with caplog.at_level(logging.WARNING, logger="wematch.envfile"):
        assert envfile.parse('A="never closed\nB=2\nC=3') == {"B": "2", "C": "3"}
        assert envfile.parse('A="x"junk\nB=1') == {"B": "1"}
    assert caplog.text.count("skipped") == 2
    assert "never closed" not in caplog.text  # values stay out of the log


def test_env_unreadable_paths_are_skipped(tmp_path, monkeypatch, caplog):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    with caplog.at_level(logging.WARNING, logger="wematch.envfile"):
        assert envfile.load(blocker / "x.env") == {}
        assert envfile.load(tmp_path) == {}

        def denied(self, *a, **k):
            raise PermissionError(13, "Permission denied")
        monkeypatch.setattr(Path, "read_text", denied)
        assert envfile.load(tmp_path / ".env") == {}
    assert "NotADirectoryError" in caplog.text and "PermissionError" in caplog.text


# --------------------------------------------------------------- security

def test_ipv6_is_bucketed_by_64():
    assert security.bucket_address("2001:db8:1:2::81") == "2001:db8:1:2::/64"
    assert security.bucket_address("2001:db8:1:2:ffff:1:2:3") == "2001:db8:1:2::/64"
    assert security.bucket_address("[2001:db8:1:3::1]") == "2001:db8:1:3::/64"
    assert security.bucket_address("fe80::1%eth0") == "fe80::/64"
    assert security.bucket_address("::ffff:203.0.113.9") == "203.0.113.9"
    assert security.bucket_address("203.0.113.9") == "203.0.113.9"
    assert security.bucket_address("testclient") == "testclient"
    assert len(security.bucket_address("z" * 500)) == 64


def test_ipv6_64_shares_one_budget(client, monkeypatch):
    monkeypatch.setenv("WEMATCH_TRUSTED_HOPS", "1")
    monkeypatch.setenv("WEMATCH_RATE_PUBLIC", "5")
    codes = [client.get("/v1/sample", headers={"x-forwarded-for": f"2001:db8:1:2::{i:x}"}).status_code
             for i in range(8)]
    assert codes == [200] * 5 + [429] * 3
    other = client.get("/v1/sample", headers={"x-forwarded-for": "2001:db8:1:3::1"})
    assert other.status_code == 200


def test_throttled_bucket_survives_a_flood(monkeypatch):
    monkeypatch.setattr(security, "MAX_BUCKETS", 50)
    victim = ("ip", "198.51.100.200")
    waits = [security._take("req", victim, 10) for _ in range(11)]
    assert waits[-1] > 0
    for i in range(500):
        security._take("req", ("ip", f"10.0.{i // 250}.{i % 250}"), 10)
    assert len(security._buckets) <= 50
    assert security._take("req", victim, 10) > 0


def test_public_traffic_cannot_reset_a_tenant(monkeypatch):
    monkeypatch.setattr(security, "MAX_BUCKETS", 20)
    tenant = ("key", "acme")
    for _ in range(5):
        security._take("model", tenant, 5)
        security._take("req", tenant, 5)
    for i in range(200):
        security._take("badkey", ("ip", f"10.9.0.{i}"), 120)
        security._take("req", ("ip", f"10.8.0.{i}"), 120)
        security._take("model", ("ip", f"10.7.0.{i}"), 20)
    assert security._take("model", tenant, 5) > 0
    assert security._take("req", tenant, 5) > 0
    # each kind is capped on its own
    for kind in (("badkey", "ip"), ("req", "ip"), ("model", "ip")):
        assert len(security._buckets.maps[kind]) <= 20


def test_oldest_idle_bucket_goes_first(monkeypatch):
    monkeypatch.setattr(security, "MAX_BUCKETS", 3)
    for name in "abc":
        security._take("req", ("ip", name), 120)
    security._take("req", ("ip", "a"), 120)
    security._take("req", ("ip", "d"), 120)
    assert {k[1][1] for k in security._buckets} == {"a", "c", "d"}


def test_two_forwarded_for_lines_are_joined(client, monkeypatch):
    monkeypatch.setenv("WEMATCH_TRUSTED_HOPS", "1")
    r = client.get("/v1/sample", headers=[("x-forwarded-for", "spoof-0, 198.51.100.1"),
                                          ("x-forwarded-for", "203.0.113.7")])
    assert r.status_code == 200
    assert {k[1][1] for k in security._buckets} == {"203.0.113.7"}
    # a right-most entry that isn't an address falls back to the socket peer
    security.reset_limits()
    client.get("/v1/sample", headers=[("x-forwarded-for", "198.51.100.1"), ("x-forwarded-for", "spoof-1")])
    assert {k[1][1] for k in security._buckets} == {"testclient"}
    scope = {"client": ("10.0.0.1", 1), "headers": [(b"x-forwarded-for", b"1.1.1.1"),
                                                    (b"host", b"x"), (b"x-forwarded-for", b"2.2.2.2, 3.3.3.3")]}
    monkeypatch.setenv("WEMATCH_TRUSTED_HOPS", "2")
    assert security.client_ip(scope, {}) == "2.2.2.2"
    monkeypatch.setenv("WEMATCH_TRUSTED_HOPS", "3")
    assert security.client_ip(scope, {}) == "1.1.1.1"


# ------------------------------------------------------------- short 422s

def test_422_caps_a_long_string():
    with TestClient(app) as c:
        big = "Q" * 20001
        r = c.post("/v1/evaluate", json={"picks": [{"id": "1", "title": "t", "description": big}]})
    assert r.status_code == 422
    err = r.json()["detail"][0]
    assert err["loc"] == ["body", "picks", 0, "description"]
    assert err["input"] == "Q" * 200 + "…"
    assert len(r.content) < 1000


def test_422_caps_a_long_list_and_transcript(client):
    picks = [{"id": str(i), "title": "t", "description": "W" * 9000} for i in range(101)]
    r = client.post("/v1/evaluate", json={"picks": picks})
    assert r.status_code == 422 and len(r.content) < 1000
    assert r.json()["detail"][0]["input"].endswith("…")
    r = client.post("/v1/audit", json={"items": [{"id": "1", "title": "t", "agent_action": "shown"}],
                                       "transcript": [{"role": "user", "content": "T" * 49000},
                                                      {"role": "user", "content": "U" * 2000}]})
    assert r.status_code == 422 and len(r.content) < 2000


def test_422_keeps_short_inputs_and_documented_text(client):
    r = client.post("/v1/evaluate", json={"picks": [{"id": "1", "title": "t"}], "as_of": "soon"})
    assert r.status_code == 422
    err = r.json()["detail"][0]
    assert err["input"] == "soon"
    assert "as_of must be an ISO date like 2027-01-31" in err["msg"]
    r = client.put("/v1/candidates/z/policy", json={"floors": {"ai_research": -1}})
    assert r.json()["detail"][0]["input"] == -1


# ------------------------------------------------------- MCP argument errors

@pytest.mark.parametrize("tool,args,want", [
    ("set_candidate_policy", {"candidate_id": "x"}, "Invalid arguments: policy: Field required"),
    ("evaluate_recommendations", {"picks": []}, "Invalid arguments: candidate_id: Field required"),
    ("evaluate_recommendations", {"candidate_id": "x", "picks": "Z" * 200_000},
     "Invalid arguments: picks: Input should be a valid list"),
])
def test_mcp_top_level_argument_errors_are_short(client, tool, args, want):
    res = mcp_call(client, tool, args)
    assert res["isError"] is True
    text = res["content"][0]["text"]
    assert text == want
    assert "pydantic.dev" not in text and "validation error for" not in text


def test_mcp_matches_rest_for_a_missing_field(client):
    rest = client.put("/v1/candidates/x/policy", json={"floors": {"ai_research": "lots"}})
    msg = rest.json()["detail"][0]["msg"]
    res = mcp_call(client, "set_candidate_policy", {"candidate_id": "x", "policy": {"floors": {"ai_research": "lots"}}})
    assert res["content"][0]["text"] == f"Invalid arguments: floors.ai_research: {msg}"


def test_mcp_lists_many_errors_briefly(client):
    picks = [{"id": i, "title": None} for i in range(30)]
    text = mcp_call(client, "evaluate_recommendations", {"candidate_id": "x", "picks": picks})["content"][0]["text"]
    assert text.startswith("Invalid arguments: ")
    assert "more" in text and len(text) < 1500


# ---------------------------------------------------------------- rectify

def audit_body(cid=None, title="Acme AI — Machine Learning Intern"):
    body = {"items": [{"id": "m1", "title": title, "description": LISTING.replace("20,000", "12,000"),
                       "applications": "open", "agent_action": "shown"}],
            "transcript": [{"role": "user", "content": "remote ML internships, nothing under 15k"}]}
    if cid:
        body["candidate_id"] = cid
    return body


def test_policy_source_default_until_saved(client):
    r = client.post("/v1/audit", json=audit_body("never-saved"))
    assert r.status_code == 200 and r.json()["policy_source"] == "default"
    client.put("/v1/candidates/now-saved/policy", json={"remote_only": True})
    r = client.post("/v1/audit", json=audit_body("now-saved"))
    assert r.json()["policy_source"] == "saved"
    # and over MCP
    res = mcp_call(client, "audit_agent_output", {"candidate_id": "never-saved", "items": audit_body()["items"]})
    assert '"policy_source":"default"' in res["content"][0]["text"].replace(" ", "")


def test_stated_floor_lands_on_the_listing_track(client):
    from layer import Opportunity, infer_track
    title = "Acme AI — Machine Learning Intern"
    track = infer_track(Opportunity(id="m1", title=title, description=LISTING))
    out = client.post("/v1/audit", json=audit_body("ml-cand", title)).json()
    floors = [g for g in out["policy_gaps"] if g["field"].startswith("floors.")]
    assert [g["field"] for g in floors] == [f"floors.{track}"]
    assert floors[0]["stated"] == 15000
    assert out["suggested_policy"]["floors"][track] == 15000
    # the fix actually moves the pick: ₹12,000 under a ₹15,000 floor
    assert out["would_fail_stated_constraint"] == ["m1"]


def test_stated_floor_for_a_named_track_stays_on_it(client):
    body = audit_body("named")
    body["transcript"] = [{"role": "user", "content": "research stipend at least 18k"}]
    out = client.post("/v1/audit", json=body).json()
    assert [g["field"] for g in out["policy_gaps"] if g["field"].startswith("floors.")] == ["floors.ai_research"]


def test_stated_floor_without_items_keeps_the_old_tracks():
    from rectify import Turn, stated_constraints
    gaps, patch = stated_constraints([Turn(role="user", content="nothing under 25k")], CandidatePolicy(), [])
    assert {g["field"] for g in gaps} == {"floors.ai_research", "floors.software_engineering"}


# ------------------------------------------------------------ /mcp no slash

def test_mcp_without_slash_is_served_directly(client):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    r = client.post("/mcp", json=body, headers=MCP_HEADERS, follow_redirects=False)
    assert r.status_code == 200, r.status_code
    assert len(r.json()["result"]["tools"]) == 8
    assert mcp_call(client, "get_candidate_policy", {"candidate_id": "x"}, path="/mcp")["isError"] is False


def test_mcp_without_slash_is_still_rate_limited(client, monkeypatch):
    monkeypatch.setenv("WEMATCH_RATE_PUBLIC", "2")
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    codes = [client.post("/mcp", json=body, headers=MCP_HEADERS).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


# ------------------------------------------- feedback survives a re-save

POLICY = {"remote_only": True, "interests": ["ml"], "floors": {"ai_research": 15000}}
PICK = {"id": "job-7", "title": "Acme — ML Intern", "description": LISTING}


def suppressed(client, cid, key=None):
    headers = {"x-api-key": key} if key else {}
    r = client.post("/v1/evaluate", json={"candidate_id": cid, "picks": [PICK]}, headers=headers)
    return r.json()["decisions"][0]["decision"] == "suppress"


def test_rest_reput_keeps_feedback(client):
    assert client.put("/v1/candidates/c1/policy", json=POLICY).status_code == 200
    client.post("/v1/feedback", json={"candidate_id": "c1", "opportunity_id": "job-7",
                                      "signal": "rejected", "title": PICK["title"]})
    client.post("/v1/feedback", json={"candidate_id": "c1", "opportunity_id": "job-9", "signal": "applied"})
    assert suppressed(client, "c1")
    again = {**POLICY, "floors": {"ai_research": 18000}}
    assert client.put("/v1/candidates/c1/policy", json=again).status_code == 200
    got = client.get("/v1/candidates/c1/policy").json()
    assert "job-7" in got["rejected_ids"] and "job-9" in got["applied_ids"]
    assert got["floors"]["ai_research"] == 18000
    assert suppressed(client, "c1")
    # a body that tries to clear them doesn't either
    client.put("/v1/candidates/c1/policy", json={**POLICY, "rejected_ids": [], "applied_ids": []})
    assert "job-7" in client.get("/v1/candidates/c1/policy").json()["rejected_ids"]


def test_mcp_reput_keeps_feedback(client, monkeypatch):
    monkeypatch.setenv("WEMATCH_API_KEYS", key_line("acme", "wm_r3_key"))
    headers = {**MCP_HEADERS, "x-api-key": "wm_r3_key"}

    def call(tool, args):
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}}
        res = client.post("/mcp", json=body, headers=headers).json()["result"]
        assert res["isError"] is False, res
        return res

    call("set_candidate_policy", {"candidate_id": "c2", "policy": POLICY})
    call("record_feedback", {"candidate_id": "c2", "opportunity_id": "job-7", "signal": "rejected",
                             "title": PICK["title"]})
    assert suppressed(client, "c2", key="wm_r3_key")
    call("set_candidate_policy", {"candidate_id": "c2", "policy": {**POLICY, "rejected_ids": []}})
    assert suppressed(client, "c2", key="wm_r3_key")
    got = client.get("/v1/candidates/c2/policy", headers={"x-api-key": "wm_r3_key"}).json()
    assert got["rejected_ids"] == ["job-7"]
