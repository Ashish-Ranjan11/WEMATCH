from fastapi.testclient import TestClient
from pitch_app import app

def test_public_demo_boundaries():
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        assert client.get("/presentation").status_code == 200
        health = client.get("/health").json()
        assert health["status"] == "ok" and health["ok"] is True
        assert {"db", "reader", "listings", "last_collected"} <= set(health)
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


def test_case_study_presentation_assets():
    with TestClient(app) as client:
        html = client.get("/case-study")
        assert html.status_code == 200
        assert "WEMATCH | Case study" in html.text
        assert "/api/case-study?" in html.text
        for name in ("gsap.min.js",):
            response = client.get(f"/case-assets/{name}")
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("application/javascript")
        assert client.get("/case-assets/README.md").status_code == 404
        assert client.get("/case-assets/case_study.py").status_code == 404


def test_homepage_and_typography_assets():
    with TestClient(app) as client:
        home = client.get("/", follow_redirects=False)
        assert home.status_code == 200
        assert "WEMATCH decides" in home.text
        assert 'href="/case-study"' in home.text
        assert "/v1/evaluate" in home.text and 'href="/docs"' in home.text
        assert client.get("/docs").status_code == 200
        for name in ("inter.woff2", "instrument-sans.woff2"):
            response = client.get(f"/case-assets/{name}")
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("font/woff2")
        assert client.get("/case-assets/INTER-LICENSE.txt").status_code == 404
