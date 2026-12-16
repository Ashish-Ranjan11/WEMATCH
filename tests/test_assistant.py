from fastapi.testclient import TestClient
from pitch_app import app

client = TestClient(app)


def test_assistant_search(monkeypatch):
    monkeypatch.setenv("WEMATCH_OLLAMA", "0")

    response = client.post(
        "/api/assistant/chat",
        json={"message": "Find ML systems internships"}
    )

    assert response.status_code == 200

    data = response.json()

    assert data["mode"] == "deterministic"
    assert len(data["results"]) == 5
    assert data["reasoning"]
    assert data["model_explanation"] is None


def test_counterfactual():
    response = client.post(
        "/api/assistant/chat",
        json={
            "message": "Reduce engineering stipend by 5000"
        }
    )

    assert response.status_code == 200

    for row in response.json()["results"]:
        assert "before" in row
        assert "after" in row


def test_assistant_assets():
    assert client.get(
        "/assistant-assets/assistant.js"
    ).status_code == 200

    assert client.get(
        "/assistant-assets/assistant.css"
    ).status_code == 200

    assert client.get(
        "/assistant-assets/unknown.js"
    ).status_code == 404


def test_private_routes_remain_unavailable():
    assert client.get("/comparison/catalog").status_code == 404


def test_invalid_request():
    response = client.post(
        "/api/assistant/chat",
        json={"message": ""}
    )

    assert response.status_code == 422
