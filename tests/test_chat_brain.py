"""Chat parsing and multi-turn behaviour."""
from fastapi.testclient import TestClient

from chat_brain import job_topics, parse_amounts
from case_study import policies
from pitch_app import app

client = TestClient(app)


def turn(message, state=None):
    payload = {"message": message}
    if state:
        payload["state"] = state
    response = client.post("/api/assistant/conversation", json=payload)
    assert response.status_code == 200
    return response.json()


def test_amount_formats():
    assert parse_amounts("at least 15k") == [15000]
    assert parse_amounts("₹12,500 per month") == [12500]
    assert parse_amounts("1.5 lakh") == [150000]
    assert parse_amounts("2nd year student") == []


def test_negated_duties_are_not_tagged():
    rows = {row["id"]: row for row in policies(10000, 20000)}
    assert "ml" not in job_topics(rows["knowledge"])
    assert "ml" not in job_topics(rows["vaiu-software"])  # vaiu.ai is a name
    assert "ml" in job_topics(rows["vaiu-research"])


def test_one_message_captures_every_constraint():
    r = turn("i know python and pytorch, want a remote ML internship "
             "paying at least 15k")
    s = r["state"]
    assert s["research_floor"] == s["engineering_floor"] == 15000
    assert s["remote_only"] is True
    assert {"python", "pytorch"} <= set(s["skills"])
    assert "ml" in s["interests"]
    assert r["cards"][0]["title"] == "vaiu.ai — AI Engineer"
    assert all("DevOps" not in c["title"] for c in r["cards"])


def test_negative_preference_sticks_across_turns():
    s = turn("ML internships")["state"]
    s = turn("no devops pls", s)["state"]
    r = turn("anything with python?", s)
    assert "devops" in r["state"]["excluded_topics"]
    assert all("DevOps" not in c["title"] for c in r["cards"])


def test_track_specific_floor_and_ordinal_reference():
    first = turn("ML research roles")
    s = turn("my minimum is 15000 for research", first["state"])["state"]
    assert s["research_floor"] == 15000 and s["engineering_floor"] == 20000
    assert "research" not in s["interests"] or "research" in first["state"]["interests"]
    detail = turn("why is the first one verify?", s)
    assert detail["intent"] == "detail"
    assert len(detail["cards"]) == 1


def test_counterfactual_set_to_value_does_not_mutate():
    r = turn("what if my engineering floor were 5k?")
    assert r["intent"] == "counterfactual"
    assert r["state"]["engineering_floor"] == 20000
    assert any(c["before"] == "excluded" for c in r["cards"])


def test_hide_and_show_everything():
    s = turn("data roles")["state"]
    s = turn("not interested in flatuiux", s)["state"]
    assert "flat" in s["excluded_ids"]
    r = turn("show me everything", s)
    assert r["state"]["excluded_ids"] == []
    assert len(r["cards"]) == 5


def test_greeting_is_conversational():
    r = turn("hi")
    assert r["intent"] == "greet" and not r["cards"]
