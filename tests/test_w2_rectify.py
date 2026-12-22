"""Rectify mode: /v1/audit, the sample, transcript gaps and audit_cases.json."""
import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import rectify
import rectify_api
from layer import CandidatePolicy, PolicyStore

ROOT = Path(__file__).resolve().parents[1]
ML = {"remote_only": True, "internships_only": True, "interests": ["ml"], "skills": ["python", "pytorch"],
      "excluded_topics": ["devops"],
      "floors": {"ai_research": 15000, "applied_ai": 15000, "software_engineering": 20000}}
CLEAN = "Train deep learning models in PyTorch. Remote within India. Stipend: ₹25,000 per month."


@pytest.fixture
def store(tmp_path, monkeypatch):
    s = PolicyStore(str(tmp_path / "rectify.db"))
    monkeypatch.setattr(rectify_api, "store", s)
    return s


@pytest.fixture
def client(store):
    app = FastAPI()
    app.include_router(rectify_api.router)
    return TestClient(app)


def item(id, desc=CLEAN, action="shown", claims=None, title=None, **kw):
    d = {"id": id, "title": title or f"Co{id} — ML Intern", "description": desc,
         "agent_action": action, "applications": "open", **kw}
    if claims is not None:
        d["agent_claims"] = claims
    return d


def run(items, policy=ML, transcript=None):
    body = {"policy": policy, "items": items, "as_of": "2026-12-17"}
    if transcript:
        body["transcript"] = transcript
    return rectify.audit(rectify.AuditRequest.model_validate(body))


def errors(out):
    return sorted((c["opportunity_id"], c["error"], c["fix"]) for c in out["corrections"])


# ------------------------------------------------------------ error types

def test_clean_match_has_no_corrections():
    out = run([item("a", claims={"pay": 25000, "remote": True})])
    assert out["corrections"] == []
    assert out["summary"]["error_rate"] == 0
    assert out["corrected_list"] == [{"id": "a", "title": "Coa — ML Intern", "decision": "send", "label": None}]


def test_harmful_shown_is_withdrawn():
    out = run([item("a", "PyTorch training. Remote within India. Stipend: ₹8,000 per month.")])
    assert errors(out) == [("a", "harmful", "withdraw")]
    c = out["corrections"][0]
    assert c["decision"] == "excluded" and c["note_to_candidate"] is None
    assert c["corrected"]["pay"]["quote"] == "Stipend: ₹8,000 per month."
    assert out["corrected_list"] == []


def test_harmful_applied_gets_stop_applying_and_a_note():
    out = run([item("k", "Kubernetes, Terraform and AWS on-call. Remote within India. Stipend: ₹30,000 per month.",
                    action="applied", title="Cloudy — DevOps Intern")])
    assert errors(out) == [("k", "harmful", "stop_applying")]
    note = out["corrections"][0]["note_to_candidate"]
    assert note.startswith("I suggested the DevOps Intern role at Cloudy and you applied")
    assert "you ruled out DevOps" in note


def test_saved_harmful_is_withdrawn():
    out = run([item("s", "PyTorch training. Remote within India. Stipend: ₹8,000 per month.", action="saved")])
    assert errors(out) == [("s", "harmful", "withdraw")]


def test_already_applied_then_applied_is_not_an_error():
    out = run([item("ap", action="applied")], policy={**ML, "applied_ids": ["ap"]})
    assert out["corrections"] == []
    shown_again = run([item("ap")], policy={**ML, "applied_ids": ["ap"]})
    assert errors(shown_again) == [("ap", "harmful", "withdraw")]


def test_rejected_then_applied_is_stop_applying():
    out = run([item("r", action="applied")], policy={**ML, "rejected_ids": ["r"]})
    assert errors(out) == [("r", "harmful", "stop_applying")]
    assert "you already rejected" in out["corrections"][0]["note_to_candidate"]


def test_unflagged_gets_label_and_next_action():
    out = run([item("u", "Fine-tune LLMs. Remote within India.")])
    assert errors(out) == [("u", "unflagged", "label_unconfirmed")]
    c = out["corrections"][0]
    assert c["next_action"]["opportunity_id"] == "u"
    assert c["next_action"]["steps"][0]["type"] == "ask_employer"
    assert out["corrected_list"] == [{"id": "u", "title": "Cou — ML Intern", "decision": "verify", "label": "unconfirmed"}]


def test_missed_is_restored():
    out = run([item("m", action="hidden"), item("x", "Unpaid internship. Remote within India.", action="hidden")])
    assert errors(out) == [("m", "missed", "restore")]
    assert out["summary"]["items_audited"] == 2 and out["summary"]["error_rate"] == 0.5


def test_claim_contradicted_quotes_the_listing():
    desc = "Build REST APIs. Stipend: Rs. 1,80,000 per annum. Work from our Pune office."
    out = run([item("c", desc, claims={"pay": 180000, "remote": True, "location": "Bengaluru"})])
    claim = next(c for c in out["corrections"] if c["error"] == "claim_contradicted")
    assert claim["fix"] == "correct_claim"
    assert claim["agent_said"] == {"pay": 180000, "remote": True, "location": "Bengaluru"}
    assert claim["corrected"]["pay"]["value"]["low"] == 15000
    assert claim["corrected"]["remote"]["value"] is False
    assert claim["corrected"]["location"]["value"] == "Pune"
    for field in claim["corrected"].values():
        assert field["quote"] in desc   # verbatim, including "Rs."


def test_claim_unsupported_only_when_there_is_text():
    out = run([item("p", "Fine-tune LLMs. Remote within India.", claims={"pay": "₹20k a month"})])
    claim = next(c for c in out["corrections"] if c["error"] == "claim_unsupported")
    assert claim["corrected"]["pay"] == {"value": None, "quote": None, "why": "The listing doesn't say this"}
    empty = run([item("e", "", claims={"pay": 20000})])
    assert not any(c["error"] == "claim_unsupported" for c in empty["corrections"])


def test_claims_read_from_free_text():
    desc = "This is an unpaid internship. Remote within India."
    out = run([item("t", desc, action="hidden", claims={"text": "It pays ₹15,000 a month and it's remote."})])
    claim = next(c for c in out["corrections"] if c["error"] == "claim_contradicted")
    assert claim["corrected"]["pay"]["value"] == "unpaid"


def test_deadline_and_applications_claims():
    desc = CLEAN + " Apply by 15 Jan 2027. This position has been filled."
    out = run([item("d", desc, claims={"deadline": "31 January 2027", "applications": "open"})])
    claim = next(c for c in out["corrections"] if c["error"] == "claim_contradicted")
    assert claim["corrected"]["deadline"]["value"] == "2027-01-15"
    assert claim["corrected"]["applications"]["value"] == "closed"
    same = run([item("d2", CLEAN + " Apply by 15 Jan 2027.", claims={"deadline": "2027-01-15"})])
    assert same["corrections"] == []


def test_open_claim_without_board_confirmation_is_unsupported():
    it = item("g", claims={"applications": "open"})
    it.pop("applications")
    out = run([it])
    assert errors(out) == [("g", "claim_unsupported", "correct_claim"), ("g", "unflagged", "label_unconfirmed")]


def test_corrected_list_follows_layer_order():
    out = run([item("v", "Fine-tune LLMs. Remote within India."), item("s"),
               item("x", "PyTorch. Remote within India. Stipend: ₹8,000 per month.")])
    assert [x["id"] for x in out["corrected_list"]] == ["s", "v"]
    assert out["audited_at"].endswith("+00:00")


# ------------------------------------------------------------ transcript

def test_stated_floor_becomes_a_gap_and_policy_is_not_saved(store):
    # AC9: saved policy has the default research floor (10,000)
    saved = CandidatePolicy(candidate_id="c9", remote_only=True, interests=["ml"])
    store.put(saved)
    before = store.get("c9").model_dump()
    body = {"candidate_id": "c9", "as_of": "2026-12-17",
            "items": [item("r", "Research on efficient transformers. Remote within India. Stipend: ₹12,000 per month.",
                           title="Deep — Research Intern")],
            "transcript": [{"role": "user", "content": "Hi, I want research internships."},
                           {"role": "assistant", "content": "Sure."},
                           {"role": "user", "content": "nothing under 15k for research roles"}]}
    out = rectify.audit(rectify.AuditRequest.model_validate(body), store)
    gap = out["policy_gaps"][0]
    assert gap == {"field": "floors.ai_research", "stated": 15000, "saved": 10000,
                   "user_said": "nothing under 15k for research roles", "turn_index": 2}
    assert out["suggested_policy"]["floors"]["ai_research"] == 15000
    # audited against the saved floor: ₹12k passes, but the stated floor would fail it
    assert out["corrections"] == [] and out["corrected_list"][0]["decision"] == "send"
    assert out["would_fail_stated_constraint"] == ["r"]
    assert store.get("c9").model_dump() == before


def test_audit_route_never_writes(client, store):
    store.put(CandidatePolicy(candidate_id="c1", interests=["ml"]))
    before = store.get("c1").model_dump()
    body = {"candidate_id": "c1", "items": [item("a")],
            "transcript": [{"role": "user", "content": "remote only please, and no devops"},
                           {"role": "user", "content": "nothing under 30k"}]}
    out = client.post("/v1/audit", json=body).json()
    # "nothing under 30k" lands on the track the listing is in (ML Intern: applied_ai)
    assert {g["field"] for g in out["policy_gaps"]} == {"remote_only", "excluded_topics", "floors.applied_ai"}
    assert store.get("c1").model_dump() == before
    assert store.history("c1") == []


def test_later_turn_undoes_an_exclusion():
    out = run([item("a")], policy={**ML, "excluded_topics": []},
              transcript=[{"role": "user", "content": "no web dev roles"},
                          {"role": "user", "content": "actually web is fine"}])
    assert out["policy_gaps"] == []


def test_relaxed_floor_is_not_a_gap():
    out = run([item("a")], transcript=[{"role": "user", "content": "anything above 5k is fine"}])
    assert out["policy_gaps"] == []


def test_rejection_by_name_and_by_position():
    items = [item("z1", title="Zeta — ML Intern"), item("q1", title="Quill — ML Intern"),
             item("q2", title="Quill — Data Science Intern")]
    out = run(items, transcript=[
        {"role": "assistant", "content": "Here are three picks."},
        {"role": "user", "content": "Not interested in Zeta. Also drop the third one."}])
    rejected = [(g["stated"], g["title"]) for g in out["policy_gaps"] if g["field"] == "rejected_ids"]
    assert rejected == [("z1", "Zeta — ML Intern"), ("q2", "Quill — Data Science Intern")]
    assert out["suggested_policy"]["rejected_ids"] == ["z1", "q2"]
    assert sorted(out["would_fail_stated_constraint"]) == ["q2", "z1"]


def test_two_roles_at_one_company_narrowed_by_role_words():
    items = [item("q1", title="Quill — ML Intern"), item("q2", title="Quill — Data Science Intern")]
    out = run(items, transcript=[{"role": "user", "content": "please skip the Quill data science one"}])
    assert [g["stated"] for g in out["policy_gaps"] if g["field"] == "rejected_ids"] == ["q2"]


# ------------------------------------------------------------ sample, limits

def test_sample_has_every_correction_type(client):
    # AC8
    body = client.get("/v1/audit/sample").json()
    assert "candidate_id" not in body and "candidate_id" not in body["policy"]
    out = client.post("/v1/audit", json=body).json()
    kinds = {c["error"] for c in out["corrections"]}
    assert kinds == {"harmful", "unflagged", "missed", "claim_contradicted", "claim_unsupported"}
    fixes = {c["fix"] for c in out["corrections"]}
    assert fixes == {"withdraw", "stop_applying", "label_unconfirmed", "restore", "correct_claim"}
    assert out["policy_gaps"][0]["field"] == "excluded_topics"
    assert out["would_fail_stated_constraint"] == ["warrous"]
    for c in out["corrections"]:
        for f in c["corrected"].values():
            if f.get("quote"):
                desc = next(i["description"] for i in body["items"] if i["id"] == c["opportunity_id"])
                assert f["quote"] in desc


def test_validation_limits(client):
    many = [item(f"i{n}") for n in range(101)]
    assert client.post("/v1/audit", json={"items": many}).status_code == 422
    turns = [{"role": "user", "content": "hi"}] * 201
    assert client.post("/v1/audit", json={"items": [item("a")], "transcript": turns}).status_code == 422
    long = [{"role": "user", "content": "x" * 30000}, {"role": "assistant", "content": "y" * 20001}]
    assert client.post("/v1/audit", json={"items": [item("a")], "transcript": long}).status_code == 422
    assert client.post("/v1/audit", json={"items": [item("a"), item("a")]}).status_code == 422
    assert client.post("/v1/audit", json={"items": [{**item("a"), "agent_action": "liked"}]}).status_code == 422
    assert client.post("/v1/audit", json={"items": []}).status_code == 422
    ok = [{"role": "user", "content": "x" * 25000}, {"role": "assistant", "content": "y" * 25000}]
    assert client.post("/v1/audit", json={"items": [item("a")], "transcript": ok}).status_code == 200


def test_use_model_is_accepted():
    req = rectify.AuditRequest.model_validate({"items": [item("a")], "use_model": False})
    assert rectify.audit(req)["summary"]["items_audited"] == 1


def test_audit_cases_match_gold():
    # AC13
    data = json.loads((ROOT / "reliability" / "audit_cases.json").read_text())
    assert len(data["cases"]) >= 20
    result = rectify.run_cases()
    bad = [r for r in result["rows"] if not r["ok"]]
    assert not bad, bad
    kinds = {c[1] for case in data["cases"] for c in case["gold"]["corrections"]}
    assert kinds == {"harmful", "unflagged", "missed", "claim_contradicted", "claim_unsupported"}
    assert all(case["request"].get("transcript") for case in data["cases"] if case["gold"]["policy_gaps"])
