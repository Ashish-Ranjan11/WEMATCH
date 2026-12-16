from fastapi.testclient import TestClient
from app import app
from benchmark import P


def test_api():
    client=TestClient(app)
    assert client.get('/').status_code==200
    response=client.post('/api/rank',json=P)
    assert response.status_code==200
    assert len(response.json()['results'])==15
    assert client.post('/api/rank',json={**P,'earliest_start':'invalid'}).status_code==422


def test_workbench_assets():
    client=TestClient(app)
    assert 'workbench.js' in client.get('/legacy').text
    assert client.get('/static/workbench.js').status_code==200
    assert client.get('/static/styles.css').status_code==200
