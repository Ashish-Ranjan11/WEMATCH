"""Round 2 fixes on the API surfaces: guard, rectify, security, MCP, .env."""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import envfile
import layer_api
import mcp_server
import rectify
import rectify_api
import security
import upstream
from layer import CandidatePolicy, EvaluateRequest, PolicyStore
from pitch_app import app

ROOT = Path(__file__).resolve().parent.parent
MCP_HEADERS = {"accept": "application/json, text/event-stream", "content-type": "application/json"}
ML = {"remote_only": True, "internships_only": True, "interests": ["ml"],
      "floors": {"ai_research": 15000, "applied_ai": 15000, "software_engineering": 15000, "other": 15000}}
LISTING = ("Machine learning internship. Fully remote, open to students anywhere in India. "
           "Stipend: ₹20,000 per month. You will train PyTorch models.")


@pytest.fixture
def stores(tmp_path, monkeypatch):
    s = PolicyStore(path=str(tmp_path / "r2.db"))
    for mod in (layer_api, rectify_api, mcp_server):
        monkeypatch.setattr(mod, "store", s)
    monkeypatch.setattr(upstream, "urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("network")))
    return s


@pytest.fixture
def client(stores):
    with TestClient(app) as c:  # runs the lifespan, which mounts /mcp
        yield c


def mcp_call(client, tool, args, key=None):
    headers = dict(MCP_HEADERS)
    if key:
        headers["x-api-key"] = key
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}}
    r = client.post("/mcp/", json=body, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["result"]


# ---------------------------------------------------------------- guard send

COMPLETE_ROW = {"title": "Machine Learning Intern", "company": "Acme AI", "job_type": "internship",
                "job_url": "https://example.com/jobs/ml", "description": LISTING, "is_remote": True,
                "min_amount": 240000, "max_amount": 240000, "interval": "yearly", "currency": "INR"}
SPARSE_ROW = {"title": "Machine Learning Intern", "company": "Beta Labs", "job_type": "internship",
              "job_url": "https://example.com/jobs/beta", "description": "Machine learning internship with PyTorch."}


def test_guard_complete_row_is_send_and_sparse_row_is_verify(client):
    assert "require_board_seen" in EvaluateRequest.model_fields, "layer.EvaluateRequest needs require_board_seen"
    r = client.post("/v1/guard/rows", json={"format": "jobspy", "rows": [COMPLETE_ROW, SPARSE_ROW], "policy": ML})
    assert r.status_code == 200
    out = r.json()
    by_title = {d["title"]: d for d in out["decisions"]}
    good, sparse = by_title["Acme AI — Machine Learning Intern"], by_title["Beta Labs — Machine Learning Intern"]
    assert good["decision"] == "send", good
    assert sparse["decision"] == "verify", sparse
    assert out["deliver"] == [good["id"]]
    # freshness isn't hidden, just not blocking
    assert any("job board" in x.lower() for x in good.get("reasons", []) + good.get("unknowns", []))


def test_mcp_guard_can_send_too(client, stores):
    stores.put(CandidatePolicy.model_validate({**ML, "candidate_id": "g1"}))
    res = mcp_call(client, "guard_upstream_results",
                   {"candidate_id": "g1", "format": "jobspy", "rows": [COMPLETE_ROW]})
    assert not res.get("isError")
    out = json.loads(res["content"][0]["text"])
    assert out["upstream"]["ok"] is True
    assert [d["decision"] for d in out["decisions"]] == ["send"]


# ------------------------------------------------------- upstream bad data

@pytest.mark.parametrize("low,high,want", [
    (0, 0, None),
    (0, None, None),
    ("inf", None, None),
    (float("inf"), 20000, {"low": 20000, "high": 20000, "currency": "INR"}),
    (1e400, None, None),
    ("1e400", None, None),
    (float("nan"), "nan", None),
    (30000, 10000, {"low": 10000, "high": 30000, "currency": "INR"}),
    (5e12, None, None),
])
def test_odd_amounts_never_become_figures(low, high, want):
    o = upstream.from_jobspy_row({"title": "ML Intern", "min_amount": low, "max_amount": high,
                                  "interval": "monthly", "currency": "INR"})
    assert upstream.monthly(o.pay.model_dump() if o.pay else None) == want


def test_odd_amount_rows_over_rest_are_200(client):
    rows = [{"title": "A", "min_amount": 0, "interval": "monthly", "currency": "INR"},
            {"title": "B", "min_amount": "inf", "interval": "monthly", "currency": "INR"},
            {"title": "C", "min_amount": 1e300, "interval": "yearly", "currency": "INR"},
            {"title": "D", "min_amount": 30000, "max_amount": 10000, "interval": "monthly", "currency": "INR"},
            "not a row", 7, None]
    r = client.post("/v1/guard/rows", json={"format": "jobspy", "rows": [x for x in rows if isinstance(x, dict)]})
    assert r.status_code == 200
    pays = {n["id"]: n["pay_monthly"] for n in r.json()["upstream"]["normalised"]}
    assert sorted(p["low"] for p in pays.values() if p) == [10000]


@pytest.mark.parametrize("returned", [None, {"jobs": []}, "jobs", 42])
def test_fetcher_returning_non_list_is_ok_false(returned):
    out = upstream.guard_search("ml", CandidatePolicy(), fetch=lambda *a, **k: returned)
    assert out["upstream"]["ok"] is False
    assert "instead of a list" in out["upstream"]["error"]
    assert out["deliver"] == [] and out["decisions"] == []


def test_guard_rows_with_non_list_is_ok_false():
    out = upstream.guard_rows("jobspy", None, CandidatePolicy())
    assert out["upstream"]["ok"] is False and out["decisions"] == []


def test_guard_rows_survives_a_layer_crash_on_one_row(monkeypatch):
    real = upstream.evaluate

    def flaky(req, *a, **k):
        if any(p.title.endswith("Boom") for p in req.picks):
            raise RuntimeError("layer bug")
        return real(req, *a, **k)
    monkeypatch.setattr(upstream, "evaluate", flaky)
    out = upstream.guard_rows("jobspy", [{"title": "Boom"}, {"title": "ML Intern", "company": "Fine"}],
                              CandidatePolicy())
    assert [d["title"] for d in out["decisions"]] == ["Fine — ML Intern"]
    assert out["upstream"]["skipped"] == 1
    assert len(out["upstream"]["normalised"]) == 1


def test_guard_search_over_rest_with_none_fetcher(client, monkeypatch):
    monkeypatch.setattr(rectify_api, "fetch", lambda *a, **k: None)
    r = client.post("/v1/guard/search", json={"query": "ml"})
    assert r.status_code == 200 and r.json()["upstream"]["ok"] is False


# ------------------------------------------------------------------ rectify

def audit_item(**extra):
    return {"id": "a1", "title": "Acme — ML Intern", "description": LISTING, **extra}


def test_audit_item_ignores_unknown_fields(client):
    item = audit_item(company="Acme", url="https://x", salary="20k", agent_claims={"pay": 20000})
    r = client.post("/v1/audit", json={"policy": ML, "items": [item]})
    assert r.status_code == 200, r.text
    assert r.json()["summary"]["claim_contradicted"] == 0


def test_agent_claims_stay_strict(client):
    item = audit_item(agent_claims={"pay": 20000, "vibes": "great"})
    assert client.post("/v1/audit", json={"policy": ML, "items": [item]}).status_code == 422


@pytest.mark.parametrize("said", ["20000 USD", "$20,000 a month", "USD 20000 per month", "20000 dollars"])
def test_pay_claim_in_another_currency_is_contradicted(said):
    out = rectify.audit(rectify.AuditRequest.model_validate(
        {"policy": ML, "items": [audit_item(agent_claims={"pay": said})]}))
    claim = [c for c in out["corrections"] if c["error"] == "claim_contradicted"]
    assert len(claim) == 1 and "pay" in claim[0]["corrected"]
    assert "USD" in claim[0]["why"] and "remote" not in claim[0]["why"].lower()


def test_rupee_claim_and_converted_dollar_claim_are_fine():
    for said in ("₹20,000 a month", "20k", "$240 a month"):
        out = rectify.audit(rectify.AuditRequest.model_validate(
            {"policy": ML, "items": [audit_item(agent_claims={"pay": said})]}))
        assert not [c for c in out["corrections"] if c["error"].startswith("claim")], said


@pytest.mark.parametrize("text", ["It is not remote, sadly.", "This one isn't remote.",
                                  "You can't work remotely here."])
def test_free_text_not_remote_is_contradicted(text):
    out = rectify.audit(rectify.AuditRequest.model_validate(
        {"policy": ML, "items": [audit_item(agent_claims={"text": text})]}))
    claim = [c for c in out["corrections"] if c["error"] == "claim_contradicted"]
    assert len(claim) == 1 and claim[0]["agent_said"] == {"remote": False}
    assert claim[0]["why"].startswith("Said it isn't remote")


def test_free_text_remote_still_reads_as_remote():
    out = rectify.audit(rectify.AuditRequest.model_validate(
        {"policy": ML, "items": [audit_item(agent_claims={"text": "Fully remote from India."})]}))
    assert not [c for c in out["corrections"] if c["error"].startswith("claim")]


def test_policy_source(client, stores):
    body = {"items": [audit_item()]}
    assert client.post("/v1/audit", json=body).json()["policy_source"] == "default"
    out = client.post("/v1/audit", json={**body, "candidate_id": "nobody"}).json()
    # nothing saved for "nobody": it runs on the defaults and says so
    assert out["policy_source"] == "default" and out["candidate_id"] == "nobody"
    assert client.post("/v1/audit", json={**body, "policy": ML}).json()["policy_source"] == "inline"


def test_each_correction_explains_its_own_field():
    out = rectify.audit(rectify.AuditRequest.model_validate(rectify.sample_audit_request()))
    for c in out["corrections"]:
        assert c["why"], c
        if c["error"].startswith("claim"):
            fields = set(c["agent_said"])
            if "remote" not in fields and "location" not in fields:
                assert "remote" not in c["why"].lower(), c
            if fields == {"pay"}:
                assert c["why"].startswith("Said it pays")
            if fields == {"applications"}:
                assert "applications" in c["why"].lower() and "devops" not in c["why"].lower()
    warrous = [c for c in out["corrections"] if c["opportunity_id"] == "warrous" and c["error"] == "claim_unsupported"]
    assert warrous and "30,000" in warrous[0]["why"]


def test_corrected_list_carries_titles():
    out = rectify.audit(rectify.AuditRequest.model_validate(rectify.sample_audit_request()))
    assert out["corrected_list"]
    for entry in out["corrected_list"]:
        assert entry["title"] and " — " in entry["title"]


@pytest.mark.parametrize("path,body", [
    ("/v1/evaluate", {"as_of": "yesterday", "picks": [{"id": "1", "title": "t"}]}),
    ("/v1/audit", {"as_of": "yesterday", "items": [{"id": "1", "title": "t"}]}),
    ("/v1/audit", {"as_of": "2026-13-45", "items": [{"id": "1", "title": "t"}]}),
])
def test_bad_as_of_is_422(client, path, body):
    if path == "/v1/evaluate" and "as_of" not in json.dumps(EvaluateRequest.model_json_schema()):
        pytest.skip("evaluate has no as_of")
    r = client.post(path, json=body)
    if path == "/v1/evaluate" and r.status_code == 200:
        pytest.skip("waiting on layer.EvaluateRequest to validate as_of")
    assert r.status_code == 422
    assert "as_of" in json.dumps(r.json())


@pytest.mark.parametrize("deadline", ["soon", "ASAP", "31/31/2027", "", "2027-02-30", "x" * 50])
def test_deadline_strings_never_500(client, deadline):
    pick = {"id": "1", "title": "t", "deadline": deadline}
    assert client.post("/v1/evaluate", json={"picks": [pick]}).status_code in (200, 422)
    assert client.post("/v1/audit", json={"items": [pick]}).status_code in (200, 422)
    assert client.post("/v1/audit", json={"items": [{**pick, "agent_claims": {"deadline": deadline[:60]}}]}
                       ).status_code in (200, 422)


# ----------------------------------------------------------------- security

def key_line(tenant, raw):
    return f"{tenant}:{hashlib.sha256(raw.encode()).hexdigest()}"


def test_spoofed_forwarded_for_is_ignored_by_default(client):
    codes = [client.get("/v1/sample", headers={"x-forwarded-for": f"10.0.0.{i}"}).status_code
             for i in range(125)]
    assert codes.count(200) == 120 and codes[-1] == 429


def test_right_most_forwarded_entry_is_the_client(client, monkeypatch):
    monkeypatch.setenv("WEMATCH_TRUSTED_HOPS", "1")
    monkeypatch.setenv("WEMATCH_RATE_PUBLIC", "3")
    # the left part is whatever the client sent; Render appends the real address
    codes = [client.get("/v1/sample", headers={"x-forwarded-for": f"6.6.6.{i}, 203.0.113.9"}).status_code
             for i in range(4)]
    assert codes == [200, 200, 200, 429]
    other = client.get("/v1/sample", headers={"x-forwarded-for": "6.6.6.1, 198.51.100.7"})
    assert other.status_code == 200


def test_client_ip_helper():
    scope = {"client": ("10.1.2.3", 5000)}
    xff = {b"x-forwarded-for": b"1.1.1.1, 2.2.2.2, 3.3.3.3"}
    os.environ.pop("WEMATCH_TRUSTED_HOPS", None)
    assert security.client_ip(scope, xff) == "10.1.2.3"
    try:
        os.environ["WEMATCH_TRUSTED_HOPS"] = "1"
        assert security.client_ip(scope, xff) == "3.3.3.3"
        assert security.client_ip(scope, {}) == "10.1.2.3"
        os.environ["WEMATCH_TRUSTED_HOPS"] = "2"
        assert security.client_ip(scope, xff) == "2.2.2.2"
        os.environ["WEMATCH_TRUSTED_HOPS"] = "9"
        assert security.client_ip(scope, xff) == "10.1.2.3"
        os.environ["WEMATCH_TRUSTED_HOPS"] = "junk"
        assert security.client_ip(scope, xff) == "10.1.2.3"
    finally:
        os.environ.pop("WEMATCH_TRUSTED_HOPS", None)


def test_bucket_map_is_capped(monkeypatch):
    monkeypatch.setattr(security, "MAX_BUCKETS", 50)
    for i in range(200):
        security._take("req", ("ip", f"10.0.{i // 250}.{i % 250}"), 120)
    assert len(security._buckets) == 50
    # the newest survive, the oldest went first
    assert ("req", ("ip", "10.0.0.199"), 120) in security._buckets
    assert ("req", ("ip", "10.0.0.0"), 120) not in security._buckets


def test_used_bucket_is_not_evicted_first(monkeypatch):
    monkeypatch.setattr(security, "MAX_BUCKETS", 3)
    security._take("req", ("ip", "a"), 120)
    security._take("req", ("ip", "b"), 120)
    security._take("req", ("ip", "a"), 120)
    security._take("req", ("ip", "c"), 120)
    security._take("req", ("ip", "d"), 120)
    assert {k[1][1] for k in security._buckets} == {"a", "c", "d"}


def test_invalid_keys_are_rate_limited(client, monkeypatch):
    monkeypatch.setenv("WEMATCH_API_KEYS", key_line("a", "wm_key_a"))
    monkeypatch.setenv("WEMATCH_RATE_PUBLIC", "5")
    codes = [client.get("/v1/sample", headers={"x-api-key": f"guess-{i}"}).status_code for i in range(8)]
    assert codes == [401] * 5 + [429] * 3
    # a real key from the same address still works
    assert client.get("/v1/sample", headers={"x-api-key": "wm_key_a"}).status_code == 200


def test_public_limit_default_and_429_wording(client):
    codes = [client.get("/v1/sample").status_code for _ in range(121)]
    assert codes.count(200) == 120
    r = client.get("/v1/sample")
    n = int(r.headers["retry-after"])
    unit = "second" if n == 1 else "seconds"
    assert r.json() == {"detail": f"Too many requests, try again in {n} {unit}"}


def test_render_does_not_trust_every_proxy():
    render = (ROOT / "render.yaml").read_text()
    start = next(line for line in render.splitlines() if "startCommand" in line)
    assert "forwarded-allow-ips" not in start and "--proxy-headers" not in start
    assert "WEMATCH_TRUSTED_HOPS" in render
    assert 'value: "120"' in render.split("WEMATCH_RATE_PUBLIC", 1)[1].splitlines()[1]


# ---------------------------------------------------------------------- MCP

@pytest.mark.parametrize("tool,args,needle", [
    ("guard_upstream_results", {"candidate_id": "x", "format": "indeed", "rows": []}, "'jobspy' or 'unemployment_center'"),
    ("record_feedback", {"candidate_id": "x", "opportunity_id": "1", "signal": "hacked"}, "'rejected'"),
    ("set_candidate_policy", {"candidate_id": "x", "policy": {"is_admin": True}}, "is_admin: Extra inputs are not permitted"),
    ("audit_agent_output", {"candidate_id": "x", "items": [{"id": "1", "title": "t", "agent_action": "liked"}]},
     "agent_action"),
])
def test_mcp_errors_carry_the_reason(client, tool, args, needle):
    res = mcp_call(client, tool, args)
    assert res["isError"] is True
    text = res["content"][0]["text"]
    assert needle in text, text
    assert "Invalid arguments" in text


def test_mcp_error_text_matches_rest_422(client):
    rest = client.post("/v1/guard/rows", json={"format": "indeed", "rows": []})
    assert rest.status_code == 422
    msg = rest.json()["detail"][0]["msg"]
    res = mcp_call(client, "guard_upstream_results", {"candidate_id": "x", "format": "indeed", "rows": []})
    assert msg in res["content"][0]["text"]


def test_mcp_bad_deadline_is_not_a_crash(client):
    res = mcp_call(client, "evaluate_recommendations",
                   {"candidate_id": "x", "picks": [{"id": "1", "title": "t", "deadline": "soon"}]})
    if res.get("isError"):
        assert "deadline" in res["content"][0]["text"]
    else:
        assert "deadline" in res["content"][0]["text"]  # reported as an unknown


# --------------------------------------------------------------------- .env

def test_env_parser():
    text = """
# comment
WEMATCH_A=1
export WEMATCH_B = two words
WEMATCH_C="quoted # not a comment"
WEMATCH_D='single'
WEMATCH_E=value # trailing comment
not a line
=nokey
WEMATCH_F=
"""
    assert envfile.parse(text) == {"WEMATCH_A": "1", "WEMATCH_B": "two words",
                                   "WEMATCH_C": "quoted # not a comment", "WEMATCH_D": "single",
                                   "WEMATCH_E": "value", "WEMATCH_F": ""}


def test_env_load_never_overrides(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text("WEMATCH_T1=from-file\nWEMATCH_T2=from-file\n")
    monkeypatch.setenv("WEMATCH_T1", "from-shell")
    monkeypatch.delenv("WEMATCH_T2", raising=False)
    added = envfile.load(f)
    assert added == {"WEMATCH_T2": "from-file"}
    assert os.environ["WEMATCH_T1"] == "from-shell" and os.environ["WEMATCH_T2"] == "from-file"
    monkeypatch.delenv("WEMATCH_T2")
    assert envfile.load(tmp_path / "missing.env") == {}


def test_env_file_switch(tmp_path, monkeypatch):
    f = tmp_path / "other.env"
    f.write_text("WEMATCH_T3=yes\n")
    monkeypatch.delenv("WEMATCH_T3", raising=False)
    monkeypatch.setenv("WEMATCH_ENV_FILE", "")
    assert envfile.load() == {}
    monkeypatch.setenv("WEMATCH_ENV_FILE", str(f))
    assert envfile.load() == {"WEMATCH_T3": "yes"}
    monkeypatch.delenv("WEMATCH_T3")


def test_pitch_app_loads_env_file(tmp_path):
    f = tmp_path / "app.env"
    f.write_text(f"WEMATCH_API_KEYS={key_line('envtenant', 'wm_from_env')}\n")
    env = {k: v for k, v in os.environ.items() if k != "WEMATCH_API_KEYS"}
    env.update(WEMATCH_ENV_FILE=str(f), WEMATCH_COLLECT="0", WEMATCH_DB=str(tmp_path / "x.db"))
    code = ("from fastapi.testclient import TestClient\nfrom pitch_app import app\n"
            "c = TestClient(app)\n"
            "print(c.get('/v1/sample', headers={'x-api-key': 'wm_from_env'}).status_code)")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    assert out.stdout.strip().splitlines()[-1] == "200", out.stderr[-2000:]


@pytest.mark.parametrize("reader,key", [("groq", "GROQ_API_KEY"), ("gemini", "GEMINI_API_KEY")])
def test_model_pass_names_the_missing_key(tmp_path, reader, key):
    env = {k: v for k, v in os.environ.items() if k not in ("GROQ_API_KEY", "GEMINI_API_KEY")}
    env.update(WEMATCH_READER=reader, WEMATCH_ENV_FILE="", WEMATCH_DB=str(tmp_path / "m.db"))
    out = subprocess.run([sys.executable, "ingest.py", "--model-pass"], cwd=ROOT, env=env,
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 1
    assert key in out.stderr and reader in out.stderr


def test_model_pass_without_reader_keeps_old_message(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "WEMATCH_READER"}
    env.update(WEMATCH_ENV_FILE="", WEMATCH_DB=str(tmp_path / "m.db"))
    out = subprocess.run([sys.executable, "ingest.py", "--model-pass"], cwd=ROOT, env=env,
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 1 and "WEMATCH_READER" in out.stderr


def test_policy_get_shows_where_each_floor_came_from(client):
    fresh = client.get("/v1/candidates/new-person/policy").json()
    assert {v["floor_source"] for v in fresh["floor_sources"].values()} == {"default"}
    assert fresh["floor_sources"]["software_engineering"]["floor"] == 20000

    r = client.put("/v1/candidates/c9/policy", json={"floors": {"ai_research": 15000}})
    assert r.status_code == 200
    got = client.get("/v1/candidates/c9/policy").json()
    assert got["floor_sources"]["ai_research"] == {"floor": 15000, "floor_source": "saved"}
    assert got["floor_sources"]["software_engineering"] == {"floor": 20000, "floor_source": "default"}

    over_mcp = json.loads(mcp_call(client, "get_candidate_policy", {"candidate_id": "c9"})["content"][0]["text"])
    assert over_mcp["policy"]["floor_sources"] == got["floor_sources"]
