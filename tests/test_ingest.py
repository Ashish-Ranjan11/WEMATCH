"""Collectors, fact extraction, storage lifecycle and /v1/search on real-shaped data."""
from datetime import datetime, timedelta, timezone

from collectors import parse_ashby, parse_greenhouse, parse_lever
from ingest import run
from layer import CandidatePolicy, listing_to_pick, search
from listing_facts import extract, pay_from_text
from store import Store

GREENHOUSE = {"jobs": [{
    "id": 7211528, "title": "Software Development Engineer Intern",
    "location": {"name": "Onsite in Bangalore"},
    "absolute_url": "https://job-boards.greenhouse.io/hackerrank/jobs/7211528",
    "updated_at": "2026-12-01T10:00:00-05:00",
    "content": "&lt;p&gt;Duration: 6 months (Jan-June 2026). Apply only if you are available full-time "
               "to work from our Bengaluru office for the entire duration.&lt;/p&gt;"
               "&lt;p&gt;Stipend: &amp;#8377;40,000 per month.&lt;/p&gt;",
}]}

LEVER = [{
    "id": "d2c9fa0b", "text": "DS/ML Intern", "workplaceType": "remote",
    "categories": {"commitment": "Intern", "location": "Bangalore", "team": "Engg"},
    "createdAt": 1795675777902,
    "descriptionPlain": "Work on ranking models in PyTorch. Remote within India.",
    "lists": [{"text": "Stipend", "content": "<li>Stipend of 25k/month</li>"}],
    "hostedUrl": "https://jobs.lever.co/epifi/d2c9fa0b", "applyUrl": "https://jobs.lever.co/epifi/d2c9fa0b/apply",
}, {
    "id": "aa11", "text": "area collections manager - jaipur", "workplaceType": "onsite",
    "categories": {"commitment": "full time", "location": "multiple"},
    "descriptionPlain": "loan offerings ranging from ₹50,000 to ₹5 Lakh, disbursed within minutes.",
    "hostedUrl": "https://jobs.lever.co/cred/aa11",
}]

ASHBY = {"jobs": [{
    "id": "86ae80f8", "title": "Software Development Engineer 2", "employmentType": "FullTime",
    "location": "Delhi", "publishedAt": "2026-12-08T05:09:14.709+00:00", "isListed": True,
    "isRemote": False, "workplaceType": "OnSite", "jobUrl": "https://jobs.ashbyhq.com/sarvam/86ae80f8",
    "descriptionPlain": "Design backend systems: MCP servers, FastAPI, Postgres.",
    "compensation": {"compensationTierSummary": None, "scrapeableCompensationSalarySummary": None},
}, {"id": "hidden", "title": "Unlisted", "isListed": False, "descriptionPlain": ""}]}


def test_parsers_normalise_each_ats():
    gh = parse_greenhouse("hackerrank", "HackerRank", GREENHOUSE)[0]
    assert gh["id"] == "greenhouse:hackerrank:7211528"
    assert "Bengaluru office" in gh["description"] and "<" not in gh["description"]
    lv = parse_lever("epifi", "Fi", LEVER)
    assert lv[0]["workplace"] == "remote" and "25k/month" in lv[0]["description"]
    ab = parse_ashby("sarvam", "Sarvam AI", ASHBY)
    assert len(ab) == 1 and ab[0]["workplace"] == "onsite"


def test_facts_from_real_wording():
    gh = extract(parse_greenhouse("hackerrank", "HackerRank", GREENHOUSE)[0])
    assert gh["internship"] and gh["workplace"] == "onsite" and gh["remote_india"] is False
    assert gh["pay"]["low"] == 40000 and gh["pay"]["period"] == "month"
    fi = extract(parse_lever("epifi", "Fi", LEVER)[0])
    assert fi["remote_india"] is True and fi["pay"]["low"] == 25000
    cred = extract(parse_lever("cred", "CRED", LEVER)[1])
    assert cred["pay"] is None  # loan amounts in the company blurb are not pay
    assert not cred["internship"]


def test_pay_parsing_edge_cases():
    assert pay_from_text("INR 100,000 - 120,000 per annum")["high"] == 10000
    assert pay_from_text("Salary: 3-6 LPA")["low"] == 25000
    assert pay_from_text("Stipend: Rs. 20000")["unclear"] == "period not stated"
    assert pay_from_text("Competitive stipend.") is None
    assert pay_from_text("This is an unpaid internship.")["unpaid"]


def test_intern_does_not_match_international():
    f = extract({"title": "Staff MLE (Credit International ML)", "description": "", "location": "US"})
    assert not f["internship"] and f["senior"]


def test_remote_abroad_only_is_not_remote_for_india():
    f = extract({"title": "ML PhD Intern", "description": "Remote (US residents only).",
                 "location": "US", "workplace": "remote"})
    assert f["remote_india"] is False


def fake_fetchers(state):
    return {"greenhouse": lambda b, c: parse_greenhouse(b, c, state["gh"]),
            "lever": lambda b, c: parse_lever(b, c, state["lever"]),
            "ashby": lambda b, c: (_ for _ in ()).throw(OSError("timeout"))}


def test_ingest_lifecycle(tmp_path):
    store = Store(url="", path=str(tmp_path / "w.db"))
    sources = [{"source": "greenhouse", "board": "hackerrank", "company": "HackerRank"},
               {"source": "lever", "board": "epifi", "company": "Fi"},
               {"source": "ashby", "board": "sarvam", "company": "Sarvam AI"}]
    state = {"gh": GREENHOUSE, "lever": LEVER}
    first = run(store=store, sources=sources, fetchers=fake_fetchers(state))
    assert first["new"] == 3 and first["boards_failed"] == 1
    # a listing disappears from a board that was fetched fine: closed
    state["lever"] = LEVER[:1]
    second = run(store=store, sources=sources, fetchers=fake_fetchers(state))
    assert second["closed"] == 1 and second["unchanged"] == 2
    # it comes back: reopened
    state["lever"] = LEVER
    assert run(store=store, sources=sources, fetchers=fake_fetchers(state))["reopened"] == 1
    assert store.stats()["open"] == 3


def test_search_real_listings_end_to_end(tmp_path):
    store = Store(url="", path=str(tmp_path / "w.db"))
    sources = [{"source": "greenhouse", "board": "hackerrank", "company": "HackerRank"},
               {"source": "lever", "board": "epifi", "company": "Fi"}]
    run(store=store, sources=sources, fetchers=fake_fetchers({"gh": GREENHOUSE, "lever": LEVER}))
    policy = CandidatePolicy(remote_only=True, internships_only=True, interests=["ml"],
                             skills=["pytorch"], floors={"ai_research": 15000, "applied_ai": 15000,
                                                          "software_engineering": 20000})
    r = search(store, policy, "remote ML internship")
    by = {d["id"]: d for d in r["decisions"]}
    assert r["searched"] == 2  # the collections manager isn't an internship
    assert by["lever:epifi:d2c9fa0b"]["decision"] == "send"
    assert r["deliver"] == ["lever:epifi:d2c9fa0b"]
    assert by["greenhouse:hackerrank:7211528"]["decision"] == "excluded"  # onsite
    # seen on the employer's board by the collector: freshness "open", no agent-reported line
    assert by["lever:epifi:d2c9fa0b"]["freshness"] == "open"
    assert not any("according to the agent" in x for x in by["lever:epifi:d2c9fa0b"]["reasons"])


def test_stale_listing_is_not_assumed_open(tmp_path):
    store = Store(url="", path=str(tmp_path / "w.db"))
    run(store=store, sources=[{"source": "lever", "board": "epifi", "company": "Fi"}],
        fetchers=fake_fetchers({"gh": GREENHOUSE, "lever": LEVER}))
    row = store.open_listings()[0]
    later = datetime.now(timezone.utc) + timedelta(days=3)
    assert listing_to_pick(row, later)["applications"] is None
    assert listing_to_pick(row)["applications"] == "open"
