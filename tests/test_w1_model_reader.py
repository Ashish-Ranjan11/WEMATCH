"""Model reader: quote checks, budget, failures, fixtures and the evaluate hook. All offline."""
import io
import json
import socket
import sys
import types
import urllib.error
import urllib.request

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import layer_api
import model_reader as mr
from layer import CandidatePolicy, EvaluateRequest, evaluate, sample_request
from model_reader import QuotedFact, ReaderError, listing_key
from reliability import run

Q = QuotedFact
ML = {"candidate_id": "ml", "remote_only": True, "internships_only": True,
      "floors": {"ai_research": 15000, "applied_ai": 15000, "software_engineering": 20000}}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    mr.CACHE.clear()
    for var in ("WEMATCH_READER", "WEMATCH_READER_MODEL", "WEMATCH_READER_MAX_CALLS",
                "WEMATCH_READER_FIXTURES", "GROQ_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    yield
    mr.CACHE.clear()


def answer(*facts):
    return json.dumps({"facts": [{"field": f, "value": v, "quote": q} for f, v, q in facts]})


class Scripted:
    """Answers every prompt the same way and counts calls."""
    provider, model = "test", "scripted"

    def __init__(self, reply):
        self.reply, self.calls = reply, 0

    def complete(self, prompt):
        self.calls += 1
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def pick(desc, **kw):
    return {"id": kw.pop("id", "p1"), "title": kw.pop("title", "Vyom Labs — ML Intern"), "description": desc,
            "applications": "open", **kw}


def run_one(desc, client, policy=ML, **kw):
    req = EvaluateRequest(picks=[pick(desc, **kw)], policy=CandidatePolicy(**policy))
    out = evaluate(req, reader=client)
    return out["decisions"][0], out["reader"]


PAY_WORDS = "Train PyTorch models for speech. Remote within India. The stipend is twenty-two thousand rupees every month."


# ------------------------------------------------------------------ verify

def test_quote_must_be_long_enough_and_in_the_listing():
    text = "Remote within India. Interns receive Rs 9k each month."
    assert mr.verify(Q("pay", 9000, "Interns receive Rs 9k each month."), text)
    assert not mr.verify(Q("pay", 9000, "Rs 9k"), text)                       # under 12 characters
    assert not mr.verify(Q("pay", 9000, "Interns get Rs 9k every month."), text)  # not in the text


def test_quote_matching_ignores_case_spacing_quotes_and_dashes():
    text = "Duration 6 months.\nYou’ll  be paid — every month —  Rs 9k each month as a stipend."
    assert mr.verify(Q("pay", 9000, "you'll be paid - every month - rs 9k each month as a stipend."), text)


def test_pay_value_must_come_back_out_of_the_quote():
    quote = "The stipend is twenty-two thousand rupees every month."
    assert mr.check_value(Q("pay", 22000, quote)) == {"low": 22000, "high": 22000}
    assert mr.check_value(Q("pay", 23500, quote))                    # inside 10%
    assert mr.check_value(Q("pay", 30000, quote)) is None            # wrong value
    assert mr.check_value(Q("pay", {"low": 22000}, quote))
    assert mr.check_value(Q("pay", 30000, "The role pays 3.6 lakh rupees per year.")) == {"low": 30000, "high": 30000}
    # a loan range is not pay, whatever the model says
    assert mr.check_value(Q("pay", 50000, "loan offerings ranging from ₹50,000 to ₹5 Lakh")) is None


def test_remote_needs_a_work_mode_term_and_india():
    assert mr.check_value(Q("remote_india", True, "You can do this job from your home anywhere in India")) is True
    assert mr.check_value(Q("remote_india", True, "Work from home, ₹25,000 per month.")) is None   # India not stated
    assert mr.check_value(Q("remote_india", True, "We are based in India and pay ₹25,000.")) is None  # no work mode
    assert mr.check_value(Q("remote_india", True,
                            "Remote role, but candidates must be residing in Maharashtra")) is None
    assert mr.check_value(Q("remote_india", True, "This is not a remote role in India")) is None
    assert mr.check_value(Q("remote_india", False, "You'll need to be at our Pune studio every weekday.")) is False
    assert mr.check_value(Q("remote_india", False, "Fun team, great snacks, lots of growth.")) is None


def test_fee_needs_our_fee_pattern_or_an_amount_the_candidate_pays():
    assert mr.check_value(Q("fee_required", True, "Selected candidates must pay a one-time registration fee of ₹1,999.")) is True
    assert mr.check_value(Q("fee_required", True, "Before your first day you transfer Rs 2,500 to our account.")) is True
    assert mr.check_value(Q("fee_required", True, "Payment ₹120 per 100 SKUs completed, paid every Friday.")) is None
    assert mr.check_value(Q("fee_required", True, "We never charge a registration fee of any kind.")) is None
    assert mr.check_value(Q("fee_required", False, "Selected candidates must pay a registration fee.")) is None


def test_filled_needs_a_closure_phrase():
    assert mr.check_value(Q("filled", True, "we have found our intern and are not taking new applicants")) is True
    assert mr.check_value(Q("filled", True, "This position has been filled.")) is True
    assert mr.check_value(Q("filled", True, "Once the role has been filled we will email everyone.")) is None
    assert mr.check_value(Q("filled", True, "We are hiring three interns this summer.")) is None


def test_experience_needs_a_number_of_years():
    assert mr.check_value(Q("experience_years", 3, "Applicants need three years of professional Python experience.")) == 3
    assert mr.check_value(Q("experience_years", 2, "Minimum 2+ yrs of backend experience.")) == 2
    assert mr.check_value(Q("experience_years", 0, "0–2 years of experience; freshers welcome")) == 0
    assert mr.check_value(Q("experience_years", 5, "Applicants need three years of Python experience.")) is None
    assert mr.check_value(Q("experience_years", 1, "One-year apprenticeship under the national scheme")) is None


def test_malformed_items_are_counted_not_used():
    facts, bad = mr.parse('{"facts": [{"field": "salary", "value": 1, "quote": "x"}, {"field": "pay"}, '
                          '{"field": "pay", "value": 9000, "quote": "Interns receive Rs 9k each month."}]}')
    assert len(facts) == 1 and bad == 2
    with pytest.raises(ReaderError):
        mr.parse("not json")
    with pytest.raises(ReaderError):
        mr.parse('{"answer": []}')
    assert mr.parse('```json\n{"facts": []}\n```') == ([], 0)


# ------------------------------------------------------------ the hook

def test_verified_fact_fills_an_unknown_and_names_its_source():
    client = Scripted(answer(("pay", 22000, "The stipend is twenty-two thousand rupees every month.")))
    d, reader = run_one(PAY_WORDS, client)
    assert d["decision"] == "send"
    assert reader == {"enabled": True, "provider": "test", "model": "scripted",
                      "calls": 1, "used": 1, "rejected": 0, "failed": 0}
    ev = [e for e in d["evidence"] if e["source"] == "model"]
    assert ev == [{"field": "pay", "value": {"low": 22000, "high": 22000},
                   "quote": "The stipend is twenty-two thousand rupees every month.", "source": "model"}]
    assert "Listing says: 'The stipend is twenty-two thousand rupees every month.' (read by model)" in d["reasons"]
    rules = [e for e in d["evidence"] if e["source"] == "rules"]
    assert rules and rules[0]["field"] == "remote_india" and rules[0]["quote"] == "Remote within India."


def test_invented_quote_and_wrong_value_are_dropped_and_counted():
    invented = Scripted(answer(("pay", 22000, "Stipend of ₹22,000 per month for all interns.")))
    d, reader = run_one(PAY_WORDS, invented)
    assert d["decision"] == "verify" and reader["rejected"] == 1 and reader["used"] == 0
    assert not [e for e in d["evidence"] if e["source"] == "model"]

    wrong = Scripted(answer(("pay", 40000, "The stipend is twenty-two thousand rupees every month.")))
    d, reader = run_one(PAY_WORDS, wrong)
    assert d["decision"] == "verify" and reader["rejected"] == 1


def test_recorded_adversarial_fixtures_are_rejected():
    client = mr.FixtureClient()
    for name, cid in (("cases.json", "loan_amount_not_pay"),                      # real quote, wrong value
                      ("heldout.json", "swe_funding_figures_competitive_stipend"),  # invented quote
                      ("heldout2.json", "swe_apprentice_naps")):                    # real quote, no experience in it
        data = json.loads((run.HERE / name).read_text())
        case = next(c for c in data["cases"] if c["id"] == cid)
        policy = CandidatePolicy.model_validate(data["policies"][case["policy"]])
        row, reader = run.wematch_result(case, policy, client)
        assert reader["rejected"] >= 1 and reader["used"] == 0, cid
        assert row["decision"] == case["gold"], cid


def test_rule_facts_are_never_overridden():
    # rules read ₹30,000 from the text; the model's agreeing reading changes nothing
    desc = "Train PyTorch models. Remote within India. Stipend: ₹30,000 per month."
    base, _ = run_one(desc, None)
    agree = Scripted(answer(("pay", 30000, "Stipend: ₹30,000 per month.")))
    d, reader = run_one(desc, agree)
    assert agree.calls == 0          # nothing unknown, nothing asked
    assert d["decision"] == base["decision"] == "send"


def test_contradiction_goes_to_verify_with_both_quotes():
    desc = ("Train and evaluate PyTorch models for medical imaging. Stipend: ₹30,000 per month. "
            "In the first quarter interns receive Rs 12k each month. Work from your own home anywhere in India.")
    client = Scripted(answer(("remote_india", True, "Work from your own home anywhere in India."),
                             ("pay", 12000, "In the first quarter interns receive Rs 12k each month.")))
    d, reader = run_one(desc, client)
    assert d["decision"] == "verify"
    clash = [u for u in d["unknowns"] if u.startswith("Pay read two ways")]
    assert clash and "Stipend: ₹30,000 per month." in clash[0] and "Rs 12k each month" in clash[0]
    assert "(read by model)" in clash[0]
    # the remote fact was unknown and gets filled; pay was set and is not replaced by ₹12k
    assert {e["field"] for e in d["evidence"] if e["source"] == "model"} == {"remote_india", "pay"}
    assert reader["used"] == 1
    plan = next(a for a in evaluate(EvaluateRequest(picks=[pick(desc)], policy=CandidatePolicy(**ML)),
                                    reader=Scripted(client.reply))["next_actions"] if a.get("opportunity_id") == "p1")
    assert plan["steps"][0]["fields"] == ["pay"]


def test_contradicting_the_agents_own_field_also_goes_to_verify():
    desc = "Train PyTorch models. Stipend: ₹25,000 per month. You can do this job from your home anywhere in India."
    client = Scripted(answer(("remote_india", True, "You can do this job from your home anywhere in India")))
    d, _ = run_one(desc, client, remote=False)
    assert client.calls == 0  # remote was set by the agent, so nothing was asked
    # if the model volunteers it anyway, the agent's field is not silently replaced
    o = EvaluateRequest(picks=[pick(desc, remote=False)], policy=CandidatePolicy(**ML))
    from layer import _read_listing, apply_model_facts
    p, notes, info, f = _read_listing(o.picks[0])
    p2, ev, reasons, clashes = apply_model_facts(
        p, [Q("remote_india", True, "You can do this job from your home anywhere in India")], [], f, notes, info)
    assert p2.remote is None and not reasons
    assert clashes and "the agent's remote field" in clashes[0]


# ------------------------------------------------------- failures, budget

@pytest.mark.parametrize("error", ["timeout", "http_429", "http_500", "bad_json"])
def test_failures_fall_back_to_rules(error):
    client = Scripted("{not json" if error == "bad_json" else ReaderError(error))
    d, reader = run_one(PAY_WORDS, client)
    off, _ = run_one(PAY_WORDS, None)
    assert reader["failed"] == 1 and reader["used"] == 0
    assert {k: v for k, v in d.items() if k != "evidence"} == {k: v for k, v in off.items() if k != "evidence"}


def test_a_crashing_client_never_breaks_evaluate():
    d, reader = run_one(PAY_WORDS, Scripted(RuntimeError("boom")))
    assert d["decision"] == "verify" and reader["failed"] == 1


def test_failures_are_not_cached():
    client = Scripted(ReaderError("timeout"))
    run_one(PAY_WORDS, client)
    run_one(PAY_WORDS, client)
    assert client.calls == 2


def write_fixtures(tmp_path, entries):
    path = tmp_path / "fx.json"
    path.write_text(json.dumps(entries))
    return path


def test_api_returns_200_with_rules_only_on_timeout_429_and_bad_json(tmp_path, monkeypatch):
    descs = {"t": PAY_WORDS + " Team T.", "q": PAY_WORDS + " Team Q.", "b": PAY_WORDS + " Team B."}
    title = "Vyom Labs — ML Intern"
    fx = {listing_key(title, descs["t"]): {"case": "t", "response": {"error": "timeout"}},
          listing_key(title, descs["q"]): {"case": "q", "response": {"error": "http_429"}},
          listing_key(title, descs["b"]): {"case": "b", "response": "{\"facts\": [oops"}}
    monkeypatch.setenv("WEMATCH_READER", "fixture")
    monkeypatch.setenv("WEMATCH_READER_FIXTURES", str(write_fixtures(tmp_path, fx)))
    app = FastAPI()
    app.include_router(layer_api.router)
    client = TestClient(app)
    for key, desc in descs.items():
        r = client.post("/v1/evaluate", json={"picks": [pick(desc)], "policy": ML})
        assert r.status_code == 200
        body = r.json()
        assert body["reader"]["failed"] == 1 and body["reader"]["provider"] == "fixture"
        assert body["decisions"][0]["decision"] == "verify"


def test_call_budget_per_request(monkeypatch):
    monkeypatch.setenv("WEMATCH_READER_MAX_CALLS", "2")
    client = Scripted('{"facts": []}')
    picks = [pick(PAY_WORDS + f" Batch {i}.", id=f"p{i}") for i in range(5)]
    out = evaluate(EvaluateRequest(picks=picks, policy=CandidatePolicy(**ML)), reader=client)
    assert client.calls == 2 and out["reader"]["calls"] == 2 and out["reader"]["failed"] == 0


def test_cache_hit_skips_the_call():
    client = Scripted(answer(("pay", 22000, "The stipend is twenty-two thousand rupees every month.")))
    first, r1 = run_one(PAY_WORDS, client)
    second, r2 = run_one(PAY_WORDS, client)
    assert client.calls == 1 and r1["calls"] == 1 and r2["calls"] == 0
    assert r2["used"] == 1 and second["decision"] == first["decision"] == "send"


def test_cache_is_bounded():
    cache = mr._LRU(size=3)
    for i in range(5):
        cache.put(i, i)
    assert len(cache) == 3 and cache.get(0) is None and cache.get(4) == 4


def test_throttle_skips_calls_without_counting_failures(monkeypatch):
    stub = types.ModuleType("security")
    stub.charge_model_call = lambda: False
    monkeypatch.setitem(sys.modules, "security", stub)
    client = Scripted('{"facts": []}')
    d, reader = run_one(PAY_WORDS, client)
    assert client.calls == 0 and reader["calls"] == 0 and reader["failed"] == 0
    assert d["decision"] == "verify"


def test_use_model_false_turns_it_off_for_one_request():
    client = Scripted('{"facts": []}')
    req = EvaluateRequest(picks=[pick(PAY_WORDS)], policy=CandidatePolicy(**ML), use_model=False)
    out = evaluate(req, reader=client)
    assert client.calls == 0 and out["reader"]["enabled"] is False and out["reader"]["calls"] == 0


def test_only_relevant_fields_are_asked():
    client = Scripted('{"facts": []}')
    # everything stated: no call
    run_one("Train PyTorch models. Remote within India. Stipend: ₹30,000 per month.", client)
    assert client.calls == 0
    # remote doesn't matter to a candidate who doesn't need it
    swe = {"candidate_id": "s", "internships_only": True}
    run_one("Build APIs in Python. Stipend: ₹30,000 per month. Work from your home anywhere in India.", client,
            policy=swe, title="Codewave — Backend Intern")
    assert client.calls == 0
    run_one(PAY_WORDS, client)
    assert client.calls == 1
    assert "- pay:" in client_prompt(PAY_WORDS)


def client_prompt(desc):
    fx = mr.FixtureClient({})
    run_one(desc, fx)
    return fx.prompts[0]


def test_prompt_carries_only_listing_text_and_round_trips_the_fixture_key():
    prompt = mr.build_prompt("Acme — ML Intern", "Line one.\nLine two.", ["pay"])
    assert "Do not guess" in prompt and "Omit a field" in prompt
    assert mr.TITLE_RX.search(prompt).group(1) == "Acme — ML Intern"
    assert mr.TEXT_RX.search(prompt).group(1) == "Line one.\nLine two."


# ------------------------------------------------------ env and clients

def test_off_by_default_and_no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network call attempted")
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    assert mr.client_from_env() is None and mr.provider_name() == "off" and mr.model_name() is None
    out = evaluate(EvaluateRequest(picks=[pick(PAY_WORDS)], policy=CandidatePolicy(**ML)))
    assert out["reader"] == {"enabled": False, "provider": "off", "model": None,
                             "calls": 0, "used": 0, "rejected": 0, "failed": 0}
    # a provider without its key stays off too
    monkeypatch.setenv("WEMATCH_READER", "groq")
    assert mr.client_from_env() is None and mr.provider_name() == "off"


def test_reader_off_keeps_existing_output():
    req = EvaluateRequest.model_validate(sample_request())
    off = evaluate(req)
    empty = evaluate(req, reader=Scripted('{"facts": []}'))
    assert off["reader"]["enabled"] is False and empty["reader"]["enabled"] is True
    assert all("evidence" in d for d in off["decisions"])
    assert {k: v for k, v in off.items() if k != "reader"} == {k: v for k, v in empty.items() if k != "reader"}


def test_env_picks_the_client(monkeypatch):
    monkeypatch.setenv("WEMATCH_READER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    c = mr.client_from_env()
    assert isinstance(c, mr.GroqClient) and c.model == "llama-3.1-8b-instant" and mr.provider_name() == "groq"
    monkeypatch.setenv("WEMATCH_READER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("WEMATCH_READER_MODEL", "gemini-1.5-flash")
    c = mr.client_from_env()
    assert isinstance(c, mr.GeminiClient) and c.model == "gemini-1.5-flash" and mr.model_name() == "gemini-1.5-flash"
    monkeypatch.setenv("WEMATCH_READER", "fixture")
    assert isinstance(mr.client_from_env(), mr.FixtureClient) and mr.provider_name() == "fixture"


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_urlopen(payload, seen):
    def opener(req, timeout=None):
        seen.append((req, timeout))
        return FakeResponse(json.dumps(payload).encode())
    return opener


def test_groq_request_and_response():
    seen = []
    c = mr.GroqClient("gk", urlopen=fake_urlopen({"choices": [{"message": {"content": '{"facts": []}'}}]}, seen))
    assert c.complete("PROMPT") == '{"facts": []}'
    req, timeout = seen[0]
    body = json.loads(req.data)
    assert req.full_url == mr.GROQ_URL and req.get_method() == "POST" and timeout == 8
    assert req.get_header("Authorization") == "Bearer gk"
    assert body["temperature"] == 0 and body["response_format"] == {"type": "json_object"}
    assert body["messages"] == [{"role": "user", "content": "PROMPT"}]


def test_gemini_request_and_response():
    seen = []
    payload = {"candidates": [{"content": {"parts": [{"text": '{"facts": []}'}]}}]}
    c = mr.GeminiClient("mk", model="gemini-2.0-flash", urlopen=fake_urlopen(payload, seen))
    assert c.complete("PROMPT") == '{"facts": []}'
    req, _ = seen[0]
    body = json.loads(req.data)
    assert req.full_url.endswith("/models/gemini-2.0-flash:generateContent")
    assert req.get_header("X-goog-api-key") == "mk" and "key=" not in req.full_url
    assert body["generationConfig"] == {"temperature": 0, "responseMimeType": "application/json"}
    assert body["contents"][0]["parts"][0]["text"] == "PROMPT"


@pytest.mark.parametrize("exc,code", [
    (urllib.error.HTTPError("u", 429, "Too Many Requests", {}, None), "http_429"),
    (socket.timeout("timed out"), "timeout"),
    (urllib.error.URLError(socket.timeout("timed out")), "timeout"),
    (urllib.error.URLError("no route"), "network"),
])
def test_client_errors_become_reader_errors(exc, code):
    def opener(req, timeout=None):
        raise exc
    for cls in (mr.GroqClient, mr.GeminiClient):
        with pytest.raises(ReaderError, match=code):
            cls("k", urlopen=opener).complete("p")


def test_unexpected_provider_payload_is_a_reader_error():
    for cls in (mr.GroqClient, mr.GeminiClient):
        with pytest.raises(ReaderError, match="bad_json"):
            cls("k", urlopen=fake_urlopen({"error": {"message": "quota"}}, [])).complete("p")
