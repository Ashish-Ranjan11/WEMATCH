"""Round 4 engine fixes: the location of a pick with no description, pay with
only a maximum, sentences that narrow a remote or pay fact, optional fees,
US matching, track inference, the sample policy and bidi controls in
outgoing text."""
import json

import pytest
from fastapi.testclient import TestClient

import layer_api
import listing_facts as lf
import mcp_server
import model_reader as mr
import rectify_api
import upstream
from layer import (CandidatePolicy, EvaluateRequest, Opportunity, PolicyStore, evaluate, explain,
                   infer_track, plain_text, sample_request)
from pitch_app import app

ML = {"candidate_id": "ml", "remote_only": True, "internships_only": True,
      "floors": {"ai_research": 15000, "applied_ai": 15000, "software_engineering": 20000},
      "interests": ["ml"], "skills": ["python", "pytorch"]}
AI_HIGH = {"candidate_id": "aihigh", "remote_only": True,
           "floors": {"ai_research": 30000, "applied_ai": 30000, "software_engineering": 10000}}
R = "Remote internship open to students anywhere in India. "
S = " Stipend ₹20,000 per month."
Q = "Interns get twenty thousand rupees every month"


def one(pick, policy=ML, reader=None):
    pick = {"id": "1", "title": "Acme — ML Intern", "track": "ai_research", "applications": "open", **pick}
    out = evaluate(EvaluateRequest(policy=policy, picks=[pick]), reader=reader)
    return out["decisions"][0], out


def rules(text, **kw):
    return one({"description": text, **kw})[0]


class Fake:
    provider, model = "fake", "fake"

    def __init__(self, facts):
        self.facts = facts

    def complete(self, prompt):
        return json.dumps({"facts": self.facts})


def with_reader(text, facts):
    mr.CACHE.clear()
    return one({"description": text}, reader=Fake(facts))[0]


@pytest.fixture
def client(tmp_path, monkeypatch):
    s = PolicyStore(path=str(tmp_path / "r4.db"))
    for mod in (layer_api, rectify_api, mcp_server):
        monkeypatch.setattr(mod, "store", s)
    monkeypatch.setattr(upstream, "urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("network")))
    with TestClient(app) as c:
        yield c


# ----------------------------------------------------- location, no description

@pytest.mark.parametrize("location", ["Remote - US", "Remote, United States", "United States (Remote)",
                                      "Remote (USA)", "Remote - UK", "Remote, Canada"])
def test_abroad_location_without_description_is_excluded(location):
    d, _ = one({"description": "", "remote": True, "location": location, "pay": {"low": 20000, "high": 20000}})
    assert d["decision"] == "excluded"
    assert "Remote only for people outside India" in d["conflicts"]


def test_abroad_location_without_a_remote_tag_is_still_abroad():
    d, _ = one({"description": "", "location": "Remote - US", "pay": {"low": 20000, "high": 20000}})
    assert d["decision"] == "excluded"


def test_remote_tag_with_no_location_or_text_is_verify():
    d, _ = one({"description": "", "remote": True, "pay": {"low": 20000, "high": 20000}})
    assert d["decision"] == "verify"
    assert any("remote" in u.lower() for u in d["unknowns"])


@pytest.mark.parametrize("location", ["Remote, India", "Bengaluru, Karnataka", "Remote (IN) - India"])
def test_remote_tag_with_an_indian_location_still_sends(location):
    d, _ = one({"description": "", "remote": True, "location": location, "pay": {"low": 20000, "high": 20000}})
    assert d["decision"] == "send"


def test_lowercase_us_in_a_location_is_not_the_country():
    # "us" lower case isn't read as the country; the tag alone then needs India confirmed
    d, _ = one({"description": "", "remote": True, "location": "Remote - join us",
                "pay": {"low": 20000, "high": 20000}})
    assert d["decision"] == "verify"


def test_rest_evaluate_remote_us_location(client):
    body = {"policy": ML, "picks": [{"id": "u1", "title": "Acme — ML Intern", "remote": True,
                                     "location": "Remote - US", "applications": "open",
                                     "pay": {"low": 20000, "high": 20000}}]}
    r = client.post("/v1/evaluate", json=body)
    assert r.status_code == 200
    j = r.json()
    assert j["decisions"][0]["decision"] == "excluded"
    assert j["deliver"] == []


def test_guard_rows_jobspy_remote_us_row_is_not_delivered(client):
    row = {"id": "js-1", "title": "Machine Learning Intern", "company": "Acme", "location": "Remote, United States",
           "is_remote": True, "description": "", "min_amount": 20000, "max_amount": 20000,
           "interval": "monthly", "currency": "INR", "job_url": "https://jobs.example.com/1"}
    r = client.post("/v1/guard/rows", json={"format": "jobspy", "rows": [row], "policy": ML})
    assert r.status_code == 200
    j = r.json()
    assert j["deliver"] == []
    assert j["decisions"][0]["decision"] == "excluded"


# ----------------------------------------------------- pay with only a maximum

def test_high_only_pay_above_the_floor_is_verify_not_send():
    d, out = one({"description": "", "remote": True, "location": "Remote, India", "pay": {"high": 25000}})
    assert d["decision"] == "verify"
    assert "Pays up to ₹25,000 a month; minimum not stated" in d["unknowns"]
    assert "Entire stated range meets role floor" not in d["reasons"]
    steps = [s for a in out["next_actions"] for s in a.get("steps", [])]
    assert any(s["type"] == "ask_employer" and "pay" in s["fields"] for s in steps)


def test_high_only_pay_below_the_floor_is_excluded():
    d, _ = one({"description": "", "remote": True, "location": "Remote, India", "pay": {"high": 9000}})
    assert d["decision"] == "excluded"
    assert "Pays at most ₹9,000 a month, below the ₹15,000 minimum" in d["conflicts"]


def test_high_only_pay_with_low_zero_is_still_a_maximum():
    d, _ = one({"description": "", "remote": True, "location": "Remote, India", "pay": {"low": 0, "high": 25000}})
    assert d["decision"] == "verify"


def test_low_and_high_still_sends():
    d, _ = one({"description": "", "remote": True, "location": "Remote, India",
                "pay": {"low": 20000, "high": 25000}})
    assert d["decision"] == "send"


# ----------------------------------------------------- remote limited by what follows (rules)

@pytest.mark.parametrize("text", [
    "Work remotely from anywhere in India. Interns work from the Pune office." + S,
    "Work remotely from anywhere in India. This applies only to full-time staff; interns are on-site." + S,
    "Work remotely from anywhere in India; office twice a week." + S,
])
def test_office_after_a_remote_sentence_excludes_for_remote_only(text):
    assert rules(text)["decision"] == "excluded"


@pytest.mark.parametrize("text", [
    "Work remotely from anywhere in India, provided you live in Karnataka." + S,
    "Work remotely from anywhere in India (Bengaluru residents only)." + S,
    "Remote across India, but you must live in Pune." + S,
    "Work remotely from anywhere in India. This applies only to full-time hires." + S,
])
def test_state_city_or_limit_after_remote_is_verify(text):
    assert rules(text)["decision"] == "verify"


def test_plain_remote_listing_is_unchanged():
    assert rules(R + S)["decision"] == "send"


def test_remote_limit_note_quotes_the_sentence():
    d = rules("Work remotely from anywhere in India. This applies only to full-time hires." + S)
    assert any(u.startswith("Remote may not cover this role: This applies only to full-time hires") for u in d["unknowns"])


# ----------------------------------------------------- pay limited by what follows (rules)

@pytest.mark.parametrize("tail", [" This applies only to full-time hires.", " That figure is for PPO holders.",
                                  " Applies to full-time hires only.", " Only for PPO interns.",
                                  " For top 10% performers."])
def test_next_sentence_limiting_the_stipend_is_verify(tail):
    d = rules(R + "Stipend ₹20,000 per month." + tail)
    assert d["decision"] == "verify"
    assert any(u.startswith("Pay unclear: the next sentence limits the figure") for u in d["unknowns"])


@pytest.mark.parametrize("tail", [" Strong interns may get a pre-placement offer.", " Payments go out monthly.",
                                  " You will train PyTorch models.", " For any questions, write to us."])
def test_harmless_next_sentence_keeps_the_stipend(tail):
    assert rules(R + "Stipend ₹20,000 per month." + tail)["decision"] == "send"


# ----------------------------------------------------- optional fees

def test_optional_fee_with_amount_is_verify_with_an_employer_question():
    d, out = one({"description": R + S + " Fees: ₹999, only for certification (optional)."})
    assert d["decision"] == "verify"
    assert any(u.startswith("Mentions an optional fee:") for u in d["unknowns"])
    steps = [s for a in out["next_actions"] for s in a.get("steps", [])]
    assert any("fee" in s.get("fields", []) for s in steps)


def test_optional_fee_without_amount_is_verify():
    assert rules(R + S + " Fees: only for certification (optional).")["decision"] == "verify"


def test_required_deposit_next_to_an_optional_item_is_still_excluded():
    assert rules(R + S + " A refundable deposit of ₹5,000 is required; the certification is optional.")["decision"] \
        == "excluded"


def test_no_fee_and_optional_certification_sends():
    assert rules(R + S + " There are no fees. Certification at the end is optional.")["decision"] == "send"


def test_plain_fee_is_still_excluded():
    assert rules(R + S + " Interns pay a registration fee of ₹1,500.")["decision"] == "excluded"


# ----------------------------------------------------- US matching

@pytest.mark.parametrize("text", ["Fully remote — work with us from anywhere in India." + S,
                                  "Remote internship: join us from any city in India." + S,
                                  R + "Our US entity hires separately and is remote US only." + S])
def test_us_pronoun_and_other_entity_do_not_exclude(text):
    assert rules(text)["decision"] == "send"


def test_us_only_label_on_another_team_after_a_semicolon():
    d = rules("Remote (US only) for the sales team; this internship is open across India." + S)
    assert d["decision"] in ("send", "verify")
    assert "Remote only for people outside India" not in d["conflicts"]


@pytest.mark.parametrize("text", ["Remote internship (US only)." + S, "Remote internship, US-only." + S,
                                  "Remote internship for U.S. residents only." + S,
                                  "Remote, USA based." + S, "Remote: United States only." + S,
                                  R + "You must be authorized to work in the US." + S])
def test_real_us_only_text_still_excludes(text):
    assert rules(text)["decision"] == "excluded"


def test_us_matching_is_case_sensitive_for_two_letters():
    assert lf.ABROAD_ONLY.search("Remote - US")
    assert lf.ABROAD_ONLY.search("remote, U.S. only")
    assert lf.ABROAD_ONLY.search("Remote (united states)")
    assert not lf.ABROAD_ONLY.search("remote, work with us")
    assert not lf.WORK_AUTH_ABROAD.search("must be located in us time zones? no, india")


# ----------------------------------------------------- tracks

@pytest.mark.parametrize("title,track", [
    ("Acme — Data Science Intern", "applied_ai"),
    ("Acme — Data Scientist", "applied_ai"),
    ("Acme — MLOps Intern", "applied_ai"),
    ("Acme — Applied Scientist Intern", "applied_ai"),
    ("Acme — ML Platform Engineer Intern", "applied_ai"),
    ("Acme — मशीन लर्निंग इंटर्न", "applied_ai"),
    ("Acme — एआई इंटर्न", "applied_ai"),
    ("Acme — डेटा साइंस इंटर्न", "applied_ai"),
    ("Acme — एआई रिसर्च इंटर्न", "ai_research"),
    ("Acme — Software Engineering Intern – ML Platform", "software_engineering"),
    ("Acme — Platform Engineer Intern", "software_engineering"),
    ("Acme — Backend Intern", "software_engineering"),
    ("Acme — Research Software Engineer", "ai_research"),
])
def test_track_inference(title, track):
    assert infer_track(Opportunity(id="1", title=title)) == track


@pytest.mark.parametrize("title", ["Acme — मशीन लर्निंग इंटर्न", "Acme — एआई रिसर्च इंटर्न",
                                   "Acme — Applied Scientist Intern", "Acme — ML Platform Engineer Intern",
                                   "Acme — Data Scientist Intern"])
def test_ai_titles_use_the_ai_floor(title):
    d, _ = one({"title": title, "track": None, "description": R + "Stipend ₹15,000 per month."}, policy=AI_HIGH)
    assert d["decision"] == "excluded"
    assert d["floor"] == 30000


def test_sample_policy_sets_applied_ai_like_the_audit_sample():
    from rectify import sample_audit_request
    req = sample_request()
    assert req["policy"]["floors"]["applied_ai"] == 15000
    assert sample_audit_request()["policy"]["floors"]["applied_ai"] == req["policy"]["floors"]["applied_ai"]
    out = evaluate(EvaluateRequest.model_validate(req), reader=None)
    applied = [d for d in out["decisions"] if d["track"] == "applied_ai"]
    assert applied and all(d["floor"] == 15000 and d["floor_source"] == "saved" for d in applied)


def test_rest_sample_policy(client):
    r = client.get("/v1/sample")
    assert r.json()["policy"]["floors"]["applied_ai"] == 15000


# ----------------------------------------------------- reader: the sentence after the quote

@pytest.mark.parametrize("text", [
    R + Q + ". This applies only to full-time hires.",
    R + Q + ". Applies to full-time hires only.",
    R + Q + ". That figure is for PPO holders.",
    R + Q + " (for the PPO track).",
    R + Q + "! (Full-time staff only.)",
    R + Q + "? Only for PPO interns.",
])
def test_reader_rejects_a_quote_limited_by_the_next_sentence(text):
    d = with_reader(text, [{"field": "pay", "value": 20000, "quote": Q}])
    assert d["decision"] == "verify"
    assert not [e for e in d["evidence"] if e["source"] == "model"]


@pytest.mark.parametrize("text", [
    R + 'The old page says "interns get \'twenty thousand rupees every month\'" but that is outdated.',
    R + "Perks:\n• twenty thousand rupees every month\n• for top 10% performers",
    R + "Perks: • twenty thousand rupees every month • for top 10% performers",
])
def test_reader_rejects_nested_quotes_and_bullets(text):
    d = with_reader(text, [{"field": "pay", "value": 20000, "quote": "twenty thousand rupees every month"}])
    assert d["decision"] == "verify"


@pytest.mark.parametrize("tail", [". Payments go out on the first working day.", ", and travel is reimbursed.",
                                  ". You will work on PyTorch models."])
def test_reader_keeps_a_quote_with_a_harmless_next_sentence(tail):
    d = with_reader(R + Q + tail, [{"field": "pay", "value": 20000, "quote": Q}])
    assert d["decision"] == "send"


def test_reader_remote_quote_rejected_when_next_sentence_names_an_office():
    text = "Work remotely from anywhere in India! Interns work from the Pune office." + S
    facts = [{"field": "remote_india", "value": True, "quote": "Work remotely from anywhere in India"}]
    fact = mr.QuotedFact("remote_india", True, "Work remotely from anywhere in India")
    assert not mr.context_ok(fact, text)
    assert with_reader(text, facts)["decision"] != "send"


def test_following_sentence_stops_at_bullets_and_marks():
    assert mr.following_sentence(Q + "! (Full-time staff only.) More.", Q) == ["(full-time staff only.)"]
    assert mr.following_sentence("Perks:\n• " + Q + "\n• for top 10% performers\n• laptop", Q) == \
        ["for top 10% performers"]
    assert mr.following_sentence(Q + ".", Q) == [""]


# ----------------------------------------------------- bidi in outgoing text

BIDI_ALL = "\u202e\u2066\u061c\u200f"


def test_plain_text_strips_arabic_letter_mark():
    assert plain_text("Acme\u061c\u2067 — ML  Intern") == "Acme — ML Intern"


def test_explain_has_no_bidi_controls():
    req = EvaluateRequest(policy=ML, picks=[{"id": "b1", "title": "Acme" + BIDI_ALL + " — ML Intern",
                                             "description": "Remote internship" + BIDI_ALL + " in India."}])
    text = explain(evaluate(req, reader=None), "b1")
    assert not set(text) & set(BIDI_ALL)
    assert text.startswith("Acme — ML Intern:")


def test_draft_has_no_arabic_letter_mark():
    _, out = one({"title": "Acme\u061c\u2067 — ML Intern", "description": "Remote internship in India."})
    drafts = [s["draft"] for a in out["next_actions"] for s in a.get("steps", []) if s.get("draft")]
    assert drafts and not any(ch in d for d in drafts for ch in "\u061c\u2067")


def test_rest_explain_has_no_bidi_controls(client):
    r = client.post("/v1/explain/b1", json={"policy": ML, "picks": [{"id": "b1", "title": "Acme" + BIDI_ALL + " — ML Intern",
                                                                      "description": "Remote internship in India."}]})
    assert r.status_code == 200
    assert not set(r.json()["explanation"]) & set(BIDI_ALL)


# ----------------------------------------------------- agent-supplied "open"

AGENT_OPEN = "Applications open according to the agent; not checked on the employer's job board"


def test_agent_open_is_still_trusted_but_labelled_agent_reported():
    # Treating an agent's applications: "open" as unconfirmed would change decisions in
    # the blind sets (the runner passes board freshness as "open"), so the decision stays;
    # only the label says where the open state came from.
    d, _ = one({"description": R + S})
    assert d["decision"] == "send" and d["freshness"] == "agent_reported"
    assert AGENT_OPEN in d["reasons"]
    assert AGENT_OPEN not in d["unknowns"] and AGENT_OPEN not in d["conflicts"]
    d, _ = one({"description": R + S, "applications": None})
    assert d["decision"] == "verify" and d["freshness"] == "unknown"
    assert "Not seen on the company's own job board recently" in d["unknowns"]
    assert AGENT_OPEN not in d["reasons"]


def test_agent_open_with_require_board_seen_false_is_the_same():
    pick = {"id": "1", "title": "Acme — ML Intern", "track": "ai_research", "applications": "open",
            "description": R + S}
    d = evaluate(EvaluateRequest(policy=ML, picks=[pick], require_board_seen=False), reader=None)["decisions"][0]
    assert d["decision"] == "send" and d["freshness"] == "agent_reported"
    assert AGENT_OPEN in d["reasons"]
    assert "Not seen on the company's own job board (not checked)" not in d["reasons"]


def test_open_seen_on_the_board_by_this_server_stays_open():
    pick = {"id": "1", "title": "Acme — ML Intern", "track": "ai_research", "applications": "open",
            "description": R + S}
    req = EvaluateRequest(policy=ML, picks=[pick])
    d = evaluate(req, reader=None, board_seen={"1"})["decisions"][0]
    assert d["decision"] == "send" and d["freshness"] == "open"
    assert AGENT_OPEN not in d["reasons"]
    # another pick's id on the board doesn't vouch for this one
    d = evaluate(req, reader=None, board_seen={"2"})["decisions"][0]
    assert d["freshness"] == "agent_reported"


def test_closed_is_unaffected_by_the_label():
    d, _ = one({"description": R + S, "applications": "closed"})
    assert d["decision"] == "excluded" and d["freshness"] == "closed"
    assert AGENT_OPEN not in d["reasons"]


def test_rest_evaluate_marks_agent_open_as_agent_reported(client):
    r = client.post("/v1/evaluate", json={"policy": ML, "picks": [
        {"id": "1", "title": "Acme — ML Intern", "track": "ai_research", "applications": "open",
         "description": R + S}]})
    d = r.json()["decisions"][0]
    assert d["decision"] == "send" and d["freshness"] == "agent_reported"
    assert AGENT_OPEN in d["reasons"]


# ----------------------------------------------------- excluded phrases from rectify

@pytest.mark.parametrize("title,decision", [
    ("Acme — Data Engineering Intern", "excluded"),
    ("Acme — data   engineering intern (remote)", "excluded"),
    ("Acme — Big Data Engineering Intern", "excluded"),
    ("Acme — Data Engineer Intern", "send"),        # not the phrase the candidate said
    ("Acme — Data Science Intern", "send"),
    ("Data Engineering Co — ML Intern", "send"),    # the company name isn't the role
])
def test_excluded_phrase_matches_the_role_part_of_the_title(title, decision):
    policy = {**ML, "excluded_topics": ["Data Engineering"]}
    d, _ = one({"title": title, "description": R + S}, policy=policy)
    assert d["decision"] == decision
    if decision == "excluded":
        assert "Candidate ruled out Data Engineering" in d["conflicts"]


def test_topic_key_exclusions_still_work_next_to_phrases():
    policy = {**ML, "excluded_topics": ["devops", "data engineering"]}
    d, _ = one({"title": "Acme — DevOps Intern", "track": "software_engineering",
                "description": R + "Terraform, Kubernetes and CI pipelines." + S}, policy=policy)
    assert d["decision"] == "excluded"


def test_unrelated_never_does_not_drop_a_deposit_fact():
    import model_reader as mr
    text = ("We never ask for a cover letter, and interns deposit ₹3,000 before joining. "
            "Stipend ₹20,000 per month.")
    fact = mr.QuotedFact(field="fee_required", value=True, quote="interns deposit ₹3,000 before joining")
    assert mr.verify(fact, text)
    negated = mr.QuotedFact(field="fee_required", value=True, quote="ask for a cover letter, and interns pay")
    assert not mr.verify(negated, text)
