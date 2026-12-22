"""Round 3 engine fixes: feedback survives a policy PUT, the applied_ai default
floor, the reader's whole-sentence quote check, a missing fixtures file, the
listing rule fixes and bidi controls in drafted messages."""
import json
import logging

import pytest

import listing_facts as lf
import model_reader as mr
from layer import (CandidatePolicy, EvaluateRequest, FeedbackRequest, PolicyStore, evaluate,
                   floor_sources, plain_text)

ML = {"candidate_id": "ml", "remote_only": True, "internships_only": True,
      "floors": {"ai_research": 15000, "applied_ai": 15000, "software_engineering": 20000},
      "interests": ["ml"], "skills": ["python", "pytorch"], "excluded_topics": ["devops"]}
R = "Remote internship open to students anywhere in India. "
S = " Stipend ₹20,000 per month."


def one(pick, policy=ML, reader=None, track="ai_research"):
    pick = {"id": "1", "title": "Acme — ML Intern", **({"track": track} if track else {}), **pick}
    out = evaluate(EvaluateRequest(policy=policy, picks=[pick]), reader=reader)
    return out["decisions"][0], out


def rules(text):
    return one({"description": text, "applications": "open"})[0]["decision"]


class Fake:
    provider, model = "fake", "fake"

    def __init__(self, facts):
        self.facts = facts

    def complete(self, prompt):
        return json.dumps({"facts": self.facts})


def with_model(text, field, value, quote):
    d, out = one({"description": text, "applications": "open"}, reader=Fake([{"field": field, "value": value,
                                                                               "quote": quote}]))
    return d["decision"], out["reader"]


def verified(field, value, quote, text):
    return mr.verify(mr.QuotedFact(field, value, quote), text)


@pytest.fixture(autouse=True)
def _clean_cache():
    mr.CACHE.clear()
    yield
    mr.CACHE.clear()


# ------------------------------------------------- feedback survives a PUT

def test_policy_put_keeps_feedback(tmp_path):
    store = PolicyStore(path=str(tmp_path / "p.db"))
    store.put(CandidatePolicy(candidate_id="c1", remote_only=True, floors={"applied_ai": 15000}))
    store.feedback(FeedbackRequest(candidate_id="c1", opportunity_id="job-7", signal="rejected",
                                   title="Acme — ML Intern"))
    store.feedback(FeedbackRequest(candidate_id="c1", opportunity_id="job-9", signal="applied"))
    before = store.get("c1")
    assert before.rejected_ids == ["job-7"] and before.applied_ids == ["job-9"]

    # the candidate changes something and the agent PUTs the policy again, without the lists
    store.put(CandidatePolicy(candidate_id="c1", remote_only=True, floors={"applied_ai": 20000}))
    after = store.get("c1")
    assert after.floors.applied_ai == 20000
    assert after.rejected_ids == ["job-7"] and after.applied_ids == ["job-9"]
    assert after.rejected_fingerprints == before.rejected_fingerprints
    assert after.rejected_signatures == before.rejected_signatures

    out = evaluate(EvaluateRequest(candidate_id="c1", picks=[
        {"id": "job-7", "title": "Acme — ML Intern", "pay": {"low": 25000, "high": 25000}, "remote": True},
        {"id": "job-70", "title": "Acme — ML Intern", "pay": {"low": 25000, "high": 25000}, "remote": True}]),
        store=store, reader=None)
    assert [d["decision"] for d in out["decisions"]] == ["suppress", "suppress"]  # the repost too


def test_policy_put_ignores_feedback_lists_in_the_body(tmp_path):
    store = PolicyStore(path=str(tmp_path / "p.db"))
    store.feedback(FeedbackRequest(candidate_id="c2", opportunity_id="job-1", signal="rejected"))
    saved = store.put(CandidatePolicy(candidate_id="c2", rejected_ids=[], applied_ids=["made-up"]))
    assert saved.rejected_ids == ["job-1"] and saved.applied_ids == []
    assert store.get("c2").rejected_ids == ["job-1"]
    # a fresh candidate starts with empty lists whatever the body says
    assert store.put(CandidatePolicy(candidate_id="c3", rejected_ids=["x"])).rejected_ids == []


def test_policy_put_still_keeps_floor_sources(tmp_path):
    store = PolicyStore(path=str(tmp_path / "p.db"))
    store.feedback(FeedbackRequest(candidate_id="c4", opportunity_id="job-1", signal="rejected"))
    store.put(CandidatePolicy(candidate_id="c4", floors={"ai_research": 15000}))
    src = floor_sources(store.get("c4"))
    assert src["ai_research"]["floor_source"] == "saved"
    assert src["applied_ai"] == {"floor": 10000, "floor_source": "default"}


# --------------------------------------------------- applied_ai default floor

README_POLICY = {"candidate_id": "c42", "remote_only": True, "interests": ["ml"], "skills": ["pytorch"],
                 "excluded_topics": ["devops"]}


def test_applied_ai_has_a_default_floor():
    src = floor_sources(CandidatePolicy())
    assert src["applied_ai"] == {"floor": 10000, "floor_source": "default"}
    assert src["other"] == {"floor": None, "floor_source": "default"}


def test_readme_ml_example_gets_a_floor_and_can_send():
    pick = {"id": "job-7", "title": "Acme — ML Intern", "description": "Model training in PyTorch"}
    d, _ = one({**pick, "pay": {"low": 20000, "high": 25000}, "remote": None}, policy=README_POLICY, track=None)
    assert d["track"] == "applied_ai" and d["floor"] == 10000 and d["floor_source"] == "default"
    assert not any("floor" in u.lower() and "not" in u.lower() for u in d["unknowns"])
    assert d["decision"] == "verify"  # remote is still unknown
    # a complete row: pay, remote from India and open applications all stated
    full, _ = one({**pick, "location": "Remote, India", "pay": {"low": 20000, "high": 25000}, "remote": True,
                   "applications": "open"}, policy=README_POLICY, track=None)
    assert full["decision"] == "send"
    low, _ = one({**pick, "location": "Remote, India", "pay": {"low": 8000, "high": 8000}, "remote": True,
                  "applications": "open"},
                 policy=README_POLICY, track=None)
    assert low["decision"] == "excluded"


def test_other_track_still_has_no_floor():
    d, _ = one({"title": "Acme — Content Writing Intern", "track": "other", "pay": {"low": 20000, "high": 20000},
                "remote": True, "applications": "open"}, policy=README_POLICY)
    assert d["floor"] is None and d["decision"] == "verify"


# ------------------------------------------- reader: the whole sentence counts

@pytest.mark.parametrize("text,field,value,quote", [
    (R + "Twenty thousand rupees every month is not something we can offer interns.",
     "pay", 20000, "Twenty thousand rupees every month"),
    ("Working remotely from anywhere in India is not an option for this team." + S,
     "remote_india", True, "Working remotely from anywhere in India"),
    (R + "Interns get twenty thousand rupees every month (not applicable to this cohort).",
     "pay", 20000, "Interns get twenty thousand rupees every month"),
    (R + "Twenty thousand rupees every month was last year's stipend; this year there is none.",
     "pay", 20000, "Twenty thousand rupees every month"),
    (R + "Interns get twenty thousand rupees every month only if they convert after the program.",
     "pay", 20000, "twenty thousand rupees every month"),
    (R + "Interns who join as permanent staff get twenty thousand rupees every month.",
     "pay", 20000, "twenty thousand rupees every month"),
    (R + "Interns get twenty thousand rupees every month from the third month onward.",
     "pay", 20000, "twenty thousand rupees every month"),
    ("Remote from anywhere in India after the first three months at the Pune studio." + S,
     "remote_india", True, "Remote from anywhere in India"),
    ("Remote from anywhere in India, but interns come to the Pune office twice a week." + S,
     "remote_india", True, "Remote from anywhere in India"),
])
def test_words_after_the_quote_can_take_it_back(text, field, value, quote):
    assert not verified(field, value, quote, text)
    decision, reader = with_model(text, field, value, quote)
    assert decision != "send" and reader["used"] == 0


def test_every_occurrence_of_the_quote_is_checked():
    text = ("Remote from anywhere in India: that was 2023. Today nobody here works remote from anywhere in India "
            "any more." + S)
    assert not verified("remote_india", True, "remote from anywhere in India", text)
    # the same quote, with both sentences clean, still passes
    clean = "Remote from anywhere in India. Interns work remote from anywhere in India." + S
    assert verified("remote_india", True, "remote from anywhere in India", clean)


@pytest.mark.parametrize("text,field,value,quote", [
    (R + "Stipend max. Twenty thousand rupees every month for the best interns.",
     "pay", 20000, "Twenty thousand rupees every month"),
    ("We can't hire remote staff in the U.S. or remote from anywhere in India this year." + S,
     "remote_india", True, "remote from anywhere in India this year"),
    ("Our U.K. team can't take remote from anywhere in India hires." + S,
     "remote_india", True, "remote from anywhere in India"),
    (R + "We pay min. Twenty thousand rupees every month, e.g. if you convert.",
     "pay", 20000, "Twenty thousand rupees every month"),
])
def test_abbreviations_do_not_split_the_sentence(text, field, value, quote):
    fact = mr.QuotedFact(field, value, quote)
    # a pay figure under "max" passes only as a ceiling, which is never used to meet a floor
    assert not mr.verify(fact, text) or (field == "pay" and fact.limited)


def test_ceiling_behind_max_dot_is_still_a_ceiling():
    text = R + "Stipend max. Twenty thousand rupees every month for the best interns."
    decision, reader = with_model(text, "pay", 20000, "Twenty thousand rupees every month")
    assert decision == "verify" and reader["used"] == 0


def test_no_dot_ends_a_sentence_unless_a_number_follows():
    t = mr._sentence_text("Unpaid? No. Interns get twenty thousand rupees every month.")
    assert "no." in t and len(mr._ends(t)) == 2
    t = mr._sentence_text("Office No. 5 is in Pune. Remote from anywhere in India. Stipend.")
    assert len(mr._ends(t)) == 2  # "No. 5" doesn't end anything


@pytest.mark.parametrize("text,field,value,quote", [
    ("Not only remote from anywhere in India, but also flexible hours." + S,
     "remote_india", True, "remote from anywhere in India, but also flexible hours"),
    (R + "This internship is not unpaid; interns get twenty thousand rupees every month.",
     "pay", 20000, "interns get twenty thousand rupees every month"),
    (R + "Full-time interns welcome; you are paid twenty thousand rupees every month.",
     "pay", 20000, "paid twenty thousand rupees every month"),
    (R + "Our handbook was revised last year; interns are paid twenty thousand rupees every month.",
     "pay", 20000, "paid twenty thousand rupees every month"),
    ("You can work from home anywhere in India, no relocation needed." + S,
     "remote_india", True, "work from home anywhere in India"),
    ("You can do this job from your home anywhere in India; there is no office to come to." + S,
     "remote_india", True, "You can do this job from your home anywhere in India"),
])
def test_fewer_false_rejections(text, field, value, quote):
    assert verified(field, value, quote, text)


@pytest.mark.parametrize("text,field,value,quote", [
    # a "not" in the same clause, or joined with "and", still rejects
    (R + "We do not ask for a cover letter, and every intern is paid twenty thousand rupees every month.",
     "pay", 20000, "paid twenty thousand rupees every month"),
    # a negation before a "but" doesn't help when the part after the quote limits it
    (R + "No cover letter needed, but twenty thousand rupees every month is only for full-time staff.",
     "pay", 20000, "twenty thousand rupees every month"),
    # full-time on its own still limits
    (R + "Twenty thousand rupees every month once you go full-time.",
     "pay", 20000, "Twenty thousand rupees every month"),
])
def test_still_rejected_when_in_doubt(text, field, value, quote):
    assert not verified(field, value, quote, text)


def test_office_value_false_is_not_rejected_by_the_office_check():
    text = "Train PyTorch models. You'll need to be at our Pune studio every weekday." + S
    assert verified("remote_india", False, "You'll need to be at our Pune studio every weekday.", text)


def test_a_quote_repeated_everywhere_is_fast_and_rejected():
    import time
    t = time.perf_counter()
    assert not verified("pay", 1, "1" * 900, "1" * 20000)
    assert not verified("pay", 20000, "twenty thousand rupees every month",
                        ("Twenty thousand rupees every month. " * 500))
    assert time.perf_counter() - t < 0.5


# ------------------------------------------------- missing fixtures file

def test_missing_fixtures_file_switches_the_reader_off(monkeypatch, caplog):
    monkeypatch.setenv("WEMATCH_READER", "fixture")
    monkeypatch.setenv("WEMATCH_READER_FIXTURES", "/nonexistent/fixtures.json")
    mr._warned.clear()
    with caplog.at_level(logging.WARNING, logger="wematch.reader"):
        for _ in range(3):
            out = evaluate(EvaluateRequest(policy=ML, picks=[
                {"id": "1", "title": "Acme — ML Intern", "description": R + "Interns get a good stipend.",
                 "applications": "open"}]))
    assert out["decisions"][0]["decision"] == "verify"
    assert out["reader"]["failed"] >= 1 and out["reader"]["used"] == 0
    warnings = [r for r in caplog.records if "fixtures unreadable" in r.getMessage()]
    assert len(warnings) == 1
    assert "/nonexistent" not in warnings[0].getMessage()


@pytest.mark.parametrize("content", ["{not json", "[1, 2, 3]", b"\xff\xfe\x00bad"])
def test_unreadable_fixtures_file_is_a_failed_reader(tmp_path, content):
    path = tmp_path / "fx.json"
    path.write_bytes(content if isinstance(content, bytes) else content.encode())
    client = mr.FixtureClient(str(path))
    session = mr.ReaderSession(client, limit=5)
    assert session.facts_for("Acme — ML Intern", R + "Stipend is good.", ["pay"], floor=15000) == []
    assert session.stats["failed"] == 1


def test_fixture_client_from_a_dict_still_works():
    client = mr.FixtureClient({})
    assert client.complete(mr.build_prompt("t", "x", ["pay"])) == '{"facts": []}'


# ----------------------------------------------------- listing rule fixes

@pytest.mark.parametrize("text", [
    R + "Stipend ₹20,000 per month. There is no registration fee, only a ₹2,000 onboarding kit charge.",
    R + "Stipend ₹20,000 per month. No application fee! Seat booking amount: ₹1,500.",
    R + "Stipend ₹20,000 per month. Zero fees. You only cover the ₹3,000 certification exam.",
    R + "Applicants pay a registration fee of ₹1,500. Stipend ₹20,000 per month.",
    R + "We cover the laptop cost, but you pay a ₹500 kit fee." + S,
])
def test_fee_behind_a_no_fee_opener_is_a_fee(text):
    assert lf.extract({"title": "ML Intern", "description": text})["fee_required"]
    assert rules(text) == "excluded"


@pytest.mark.parametrize("text", [
    R + "Registration fee: nil." + S,
    R + "Registration fee: none." + S,
    R + "Registration fee: N/A." + S,
    R + "Registration fee: ₹0." + S,
    R + "Acme doesn't charge a registration fee." + S,
    R + "We pay the training cost and the laptop deposit for you." + S,
])
def test_no_fee_wordings_are_not_fees(text):
    assert lf.extract({"title": "ML Intern", "description": text})["fee_required"] is None
    assert rules(text) == "send"


def test_registration_fee_of_rs_500_is_still_a_fee():
    for text in (R + "Registration fee: ₹500." + S, R + "Registration fee: ₹0.50 per page, ₹500 in all." + S):
        assert lf.extract({"title": "ML Intern", "description": text})["fee_required"]


def test_fee_sentence_with_pay_does_not_hide_the_stipend():
    text = "Applicants pay a registration fee of ₹1,500. Stipend ₹20,000 per month."
    pay = lf.pay_from_text(text)
    assert pay["low"] == 20000 and pay["period"] == "month"
    facts = lf.extract({"title": "ML Intern", "description": text})
    assert facts["pay"]["low"] == 20000 and facts["fee_required"]
    # the round 1 wording
    pay = lf.pay_from_text("Pay a refundable registration fee of ₹1,500 to start. Stipend ₹20,000 per month.")
    assert pay["low"] == 20000


def test_unpaid_question_answered_no_is_not_unpaid():
    pay = lf.pay_from_text("Unpaid? No. Interns get ₹20,000 per month.")
    assert not pay.get("unpaid") and pay["low"] == 20000
    assert lf.pay_from_text("Unpaid internship. Certificate given.")["unpaid"]
    assert lf.pay_from_text("Is it unpaid? Yes, it is.")["unpaid"]


@pytest.mark.parametrize("text", [
    R + "For the US sales role, you must be authorized to work in the US; this internship is India-only." + S,
    R + "Our sister team is remote US only." + S,
])
def test_us_rules_for_another_role_do_not_count(text):
    facts = lf.extract({"title": "ML Intern", "description": text})
    assert not facts["abroad_only"] and facts["remote_india"] is True
    assert rules(text) == "send"


@pytest.mark.parametrize("text", [
    "This internship is remote (US only)." + S,
    "Remote internship. You must be authorized to work in the US." + S,
    "Remote internship. Unlike our sister team, this role is remote US only." + S,
    "Remote internship. Interns on the other team and this one must be authorized to work in the US." + S,
])
def test_this_roles_us_rules_still_count(text):
    assert rules(text) == "excluded"


def test_office_days_after_a_remote_line_mean_not_remote():
    text = "Remote from anywhere in India, but interns come to the Pune office twice a week." + S
    assert lf.extract({"title": "ML Intern", "description": text})["remote_india"] is False
    assert rules(text) == "excluded"


# ------------------------------------------------- bidi controls in drafts

def test_bidi_controls_are_stripped_from_drafts():
    d, out = one({"title": "Acme\u202e — ML Intern\u2066", "description": "Remote from anywhere in India.",
                  "remote": True, "applications": "open"})
    drafts = [s["draft"] for a in out["next_actions"] for s in a.get("steps", []) if s.get("draft")]
    assert drafts and all(not any(c in s for c in "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
                                                       "\u200e\u200f") for s in drafts)
    assert drafts[0].startswith("Hi Acme team, I'm interested in the ML Intern role.")
    assert d["title"] == "Acme\u202e — ML Intern\u2066"  # the title itself comes back as sent


def test_plain_text():
    assert plain_text("Ac\u200eme\u202e \u2067 — ML") == "Acme — ML"
    assert plain_text(None) == ""


def test_impact_text_is_pluralised():
    from layer import plan_actions
    row = {"decision": "verify", "unknowns": ["Doesn't say if remote work from India is allowed"],
           "title": "Acme — ML Intern", "id": "1", "fit_score": 1.0, "track": "applied_ai"}
    one_step = plan_actions([row])[0]["impact"]
    assert one_step.startswith("1 step to make") and "(s)" not in one_step
    floor_row = {**row, "id": "2", "unknowns": ["No minimum stipend set for applied ai roles"]}
    asks = [a for a in plan_actions([floor_row, {**floor_row, "id": "3"}]) if a["type"] == "ask_candidate"]
    assert asks and asks[0]["impact"] == "Settles the pay rule for 2 picks at once"
    asks = [a for a in plan_actions([floor_row]) if a["type"] == "ask_candidate"]
    assert asks[0]["impact"] == "Settles the pay rule for 1 pick at once"
