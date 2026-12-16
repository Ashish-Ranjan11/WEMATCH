from fastapi.testclient import TestClient
from pitch_app import app

client = TestClient(app)


def ask(message):
    response = client.post(
        "/api/assistant/conversation",
        json={"message": message}
    )

    assert response.status_code == 200
    return response.json()


def test_independent_decisions(monkeypatch):
    monkeypatch.setenv("WEMATCH_OLLAMA", "0")

    data = ask("Check employer eligibility")

    assert len(data["cards"]) == 3

    for card in data["cards"]:
        assert "candidate_policy" in card
        assert "employer_fit" in card
        assert "requirements" in card
        assert "explanation" in card


def test_specific_employer(monkeypatch):
    monkeypatch.setenv("WEMATCH_OLLAMA", "0")

    data = ask("Explain FlatUIUX eligibility")

    assert len(data["cards"]) == 1

    card = data["cards"][0]

    assert "FlatUIUX" in card["title"]
    assert card["candidate_policy"] == "excluded"
    assert card["employer_fit"] == "verify"
    assert len(card["confirmed"]) == 2
    assert len(card["unknown"]) == 1


def test_preferred_is_not_mandatory(monkeypatch):
    monkeypatch.setenv("WEMATCH_OLLAMA", "0")

    data = ask("Explain Warrous eligibility")
    card = data["cards"][0]

    assert card["employer_fit"] == "verify"
    assert len(card["preferred"]) == 1
    assert len(card["conflicts"]) == 0


def test_missing_requirements(monkeypatch):
    monkeypatch.setenv("WEMATCH_OLLAMA", "0")

    data = ask("Explain Knowledgesprint eligibility")
    card = data["cards"][0]

    assert card["employer_fit"] == "verify"
    assert not card["requirements"]
