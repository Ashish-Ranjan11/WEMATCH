from fastapi.testclient import TestClient
from public_demo import app

def test_public_replay():
    c=TestClient(app)
    assert c.get('/').status_code==200
    data=c.get('/api/replay').json()
    assert data['correct']==data['total']==6
    assert data['guard']['before']=='eligible' and data['guard']['after']=='verify'
    assert data['guard']['trace']['requires_review']
    assert c.get('/api/operational/rank/demo').status_code==404
    assert c.post('/api/replay',json={}).status_code==405
    assert c.get('/docs').status_code==404
