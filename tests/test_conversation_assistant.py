from fastapi.testclient import TestClient
from pitch_app import app

client = TestClient(app)


def ask(message, state=None):
    payload = {"message": message}

    if state is not None:
        payload["state"] = state

    response = client.post(
        "/api/assistant/conversation",
        json=payload
    )

    assert response.status_code == 200
    return response.json()


def test_counterfactual_preserves_state(monkeypatch):
    monkeypatch.setenv("WEMATCH_OLLAMA", "0")

    result = ask(
        "Reduce engineering stipend by ₹5,000"
    )

    assert result["intent"] == "counterfactual"
    assert result["state"]["engineering_floor"] == 20000


def test_explicit_session_update(monkeypatch):
    monkeypatch.setenv("WEMATCH_OLLAMA", "0")

    result = ask(
        "Set my engineering stipend to ₹15,000"
    )

    assert result["state"]["engineering_floor"] == 15000

    next_result = ask(
        "Explain excluded opportunities",
        result["state"]
    )

    assert (
        next_result["state"]["engineering_floor"]
        == 15000
    )


def test_excluded_results(monkeypatch):
    monkeypatch.setenv("WEMATCH_OLLAMA", "0")

    result = ask("Explain excluded opportunities")

    assert result["intent"] == "excluded"

    assert all(
        card["decision"] == "excluded"
        for card in result["cards"]
    )


def test_session_isolation(monkeypatch):
    monkeypatch.setenv("WEMATCH_OLLAMA", "0")

    first = ask(
        "Set my engineering stipend to ₹15,000"
    )

    second = ask("Find ML systems internships")

    assert first["state"]["engineering_floor"] == 15000
    assert second["state"]["engineering_floor"] == 20000


def test_dynamic_suggestions(monkeypatch):
    monkeypatch.setenv("WEMATCH_OLLAMA", "0")

    a = ask("Explain excluded opportunities")
    b = ask("Find ML systems internships")

    assert a["suggestions"] != b["suggestions"]
