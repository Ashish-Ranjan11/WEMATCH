"""Reader fixtures against the reliability sets, and the ingest model pass."""
import json
from datetime import datetime, timezone

import pytest

import model_reader as mr
from ingest import model_pass
from layer import CandidatePolicy, listing_to_pick
from listing_facts import extract
from model_reader import listing_key
from reliability import run
from store import Store

SETS = ["cases.json", "heldout.json", "heldout2.json", "heldout3.json"]


@pytest.fixture(autouse=True)
def _clean_cache():
    mr.CACHE.clear()
    yield
    mr.CACHE.clear()


@pytest.mark.parametrize("name", SETS)
def test_four_sets_stay_clean_with_fixture_reader(name):
    s = run.main(name, "fixture", write=False)
    assert s["wematch_errors"] == 0, s["wematch_by_type"]
    assert s["reader"]["calls"] > 0


def test_fixture_file_covers_every_case_where_rules_abstain():
    fixtures = json.loads(mr.FIXTURES.read_text())
    covered = {v["case"] for v in fixtures.values()}

    class Spy:
        provider, model = "spy", "spy"

        def __init__(self):
            self.keys = []

        def complete(self, prompt):
            self.keys.append(listing_key(mr.TITLE_RX.search(prompt).group(1), mr.TEXT_RX.search(prompt).group(1)))
            return '{"facts": []}'

    for name in SETS + ["reader_cases.json"]:
        data = json.loads((run.HERE / name).read_text())
        for case in data["cases"]:
            spy = Spy()
            run.wematch_result(case, CandidatePolicy.model_validate(data["policies"][case["policy"]]), spy)
            for key in spy.keys:
                assert key in fixtures, f"{name}:{case['id']} has no recorded answer"
                assert fixtures[key]["case"] == f"{name}:{case['id']}"
    errors = [v["response"] for v in fixtures.values() if isinstance(v["response"], dict)]
    assert {"timeout", "http_429"} <= {e["error"] for e in errors}
    assert any(isinstance(v["response"], str) and not v["response"].rstrip().endswith("}")
               for v in fixtures.values())  # a malformed answer
    assert len(covered) == len(fixtures)


def test_reader_cases_reach_gold_with_quoted_model_evidence():
    data = json.loads((run.HERE / "reader_cases.json").read_text())
    assert "not blind" in data["note"].lower() and len(data["cases"]) >= 8
    client = mr.FixtureClient()
    flipped = 0
    for case in data["cases"]:
        policy = CandidatePolicy.model_validate(data["policies"][case["policy"]])
        off, _ = run.wematch_result(case, policy.model_copy(deep=True), None)
        on, reader = run.wematch_result(case, policy.model_copy(deep=True), client)
        assert on["decision"] == case["gold"], case["id"]
        model_ev = [e for e in on["evidence"] if e["source"] == "model"]
        for e in model_ev:
            assert mr.norm(e["quote"]) in mr.norm(case["listing"]["description"])
        if off["decision"] == "verify" and on["decision"] != "verify" and model_ev:
            flipped += 1
    assert flipped >= 3


def test_reader_cases_are_errors_without_the_reader():
    s = run.main("reader_cases.json", "off", write=False)
    assert s["wematch_errors"] >= 5   # the point of the set: wording the rules miss
    s = run.main("reader_cases.json", "fixture", write=False)
    assert s["wematch_errors"] == 0 and s["reader"]["used"] >= 8


ITEM = {"id": "lever:vyom:1", "external_id": "1", "company": "Vyom Labs", "title": "Machine Learning Intern",
        "location": "India", "workplace": None, "url": "https://jobs.lever.co/vyom/1",
        "description": "Train PyTorch models for speech. You can do this job from your home anywhere in India. "
                       "The stipend is twenty-two thousand rupees every month.",
        "content_hash": "h1"}


def test_model_pass_saves_verified_facts_and_listing_to_pick_uses_them(tmp_path):
    store = Store(url="", path=str(tmp_path / "w1.db"))
    store.upsert_board("lever", "vyom", [ITEM], extract)
    row = store.open_listings()[0]
    assert row["facts"]["pay"] is None and row["facts"]["remote_india"] is None
    title = "Vyom Labs — Machine Learning Intern"
    fixtures = {listing_key(title, ITEM["description"]): {"case": "test", "response": json.dumps({"facts": [
        {"field": "pay", "value": 22000, "quote": "The stipend is twenty-two thousand rupees every month."},
        {"field": "remote_india", "value": True, "quote": "You can do this job from your home anywhere in India"},
        {"field": "fee_required", "value": True, "quote": "We charge nothing, ever, to anyone at all."},
    ]})}}
    totals = model_pass(store, mr.FixtureClient(fixtures))
    assert totals["saved"] == 1 and totals["calls"] == 1 and totals["rejected"] == 1
    facts = store.open_listings()[0]["facts"]
    assert facts["model"]["pay"] == {"low": 22000, "high": 22000} and facts["model"]["remote_india"] is True
    assert facts["model"]["model"] == "fixture" and len(facts["model"]["evidence"]) == 2
    assert "fee_required" not in facts["model"]
    p = listing_to_pick(store.open_listings()[0], now=datetime.now(timezone.utc))
    assert p["pay"] == {"low": 22000, "high": 22000} and p["remote"] is True
    # already read: a second pass skips it
    assert model_pass(store, mr.FixtureClient(fixtures))["checked"] == 0


def test_model_value_never_replaces_a_rule_value():
    row = {"id": "x", "company": "C", "title": "ML Intern", "description": "d", "location": None, "url": None,
           "last_seen": datetime.now(timezone.utc).isoformat(),
           "facts": {"pay": {"low": 30000, "high": 30000, "period": "month", "currency": "INR"},
                     "remote_india": False, "internship": True,
                     "model": {"pay": {"low": 12000, "high": 12000}, "remote_india": True}}}
    p = listing_to_pick(row)
    assert p["pay"] == {"low": 30000, "high": 30000} and p["remote"] is False


def test_model_pass_needs_a_reader(tmp_path, monkeypatch):
    monkeypatch.delenv("WEMATCH_READER", raising=False)
    with pytest.raises(SystemExit):
        model_pass(Store(url="", path=str(tmp_path / "x.db")))
