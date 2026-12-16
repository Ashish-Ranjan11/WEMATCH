from fastapi.testclient import TestClient
from public_demo import app
from founder_replay import extended_replay

def test_pay_and_provenance():
    p=extended_replay()['pay'];assert [r['before'] for r in p['rows']]==['eligible','eligible'];assert [r['after'] for r in p['rows']]==['eligible','excluded'];assert p['provenance']['message']==p['message'];assert p['after_floors']['ai_research']==10000 and p['after_floors']['software_engineering']==20000

def test_independent_tracks():
    t=extended_replay()['tracks']['rows'];assert [r['after'] for r in t]==['eligible','eligible','excluded','verify'];assert t[0]['tracks']['remote']['decision']=='pass';assert t[1]['tracks']['onsite']['decision']=='pass'

def test_monitor_workflow():
    m=extended_replay()['monitor'];assert (m['before'],m['pending'],m['after'])==('eligible','verify','excluded');assert m['history_count']==2 and m['capture_preserved'];assert m['event']['previously_eligible_candidates']==['demo']

def test_public_payload():
    c=TestClient(app);d=c.get('/api/replay').json();assert set(d['extended'])=={'pay','tracks','monitor'};assert c.get('/api/operational/monitor-events').status_code==404;assert c.post('/api/operational/pay-confirm',json={}).status_code==404
