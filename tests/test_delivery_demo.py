from fastapi.testclient import TestClient
from public_demo import app
from delivery_demo import Controls, run

def by_id(d,stage='after'):
    return {r['match_id']:r for r in d[stage]['audit']}

def test_role_floors_and_feedback_advice():
    d=run(Controls());b=by_id(d,'before');a=by_id(d)
    assert b['s202']['action']=='send' and a['s202']['action']=='exclude'
    assert a['r101']['action']=='send' and a['r101-alt']['action']=='suppress'
    assert a['a404']['action']=='suppress' and a['s303']['action']=='send'
    assert a['u505']['action']=='verify'
    assert a['r101']['feedback_advice']['delta']==.15
    assert a['r101']['feedback_advice']['quote'] in d['feedback_history'][-1]['message']
    assert a['s303']['feedback_advice'] is None
    assert a['r101']['host_score']==b['r101']['host_score']
    assert [r['match_id'] for r in d['after']['deliver']]==['r101','s303']
    assert 'June' not in a['r101']['reason']

def test_alternate_controls_and_persistence():
    d=run(Controls(research_floor=10000,software_floor=10000,exclude_sales=False,research_preference=False,lifecycle='rejected'))
    a=by_id(d)
    assert a['s202']['action']=='send' and a['a404']['action']=='send'
    assert a['r101']['action']==a['r101-alt']['action']=='suppress'
    assert 'Candidate rejected this specific vacancy' in a['r101']['reason']
    assert a['s303']['action']=='send' and not d['feedback_history']
    assert d['lifecycle_history'][-1]['state']=='rejected'
    assert not by_id(run(Controls()))['r101']['action']=='suppress'

def test_public_endpoint_validation_and_scope():
    c=TestClient(app);assert c.get('/').status_code==200
    assert 'Decision replay' in c.get('/').text
    for body in ({'candidate':'private'},{'software_floor':0},{'exclude_sales':'yes'},{'lifecycle':'arbitrary'}):
        assert c.post('/api/delivery/replay',json=body).status_code==422
    data=c.post('/api/delivery/replay',json={'lifecycle':'applied'}).json()
    assert by_id(data)['r101']['action']=='suppress' and data['monitor']['after']=='excluded'
    assert c.post('/api/integration/review',json={}).status_code==404
    assert c.get('/api/operational/rank/demo').status_code==404
