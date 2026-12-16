from fastapi.testclient import TestClient
from pitch_app import app

def test_public_demo_boundaries():
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        assert client.get("/presentation").status_code == 200
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/comparison/catalog").status_code == 404
        assert client.post("/comparison/session").status_code == 404
        payload = client.get("/api/case-study").json()
        assert len(payload["turns"]) == 7
        by_id = {r["id"]: r for r in payload["turns"][4]["rows"]}
        assert by_id["flat"]["decision"] == "excluded"
        assert by_id["vaiu-research"]["decision"] == "verify"
        assert client.get("/api/case-study?engineering=0").status_code == 422

def test_controlled_replay():
    with TestClient(app) as client:
        for path in ("/api/replay","/api/delivery/goal-replay","/api/delivery/counterfactual"):
            assert client.get(path).status_code == 200
        r = client.post("/api/delivery/replay", json={})
        assert r.status_code == 200
        assert r.json()["monitor"]["capture_preserved"] is True
