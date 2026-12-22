from qa import audit_output,rank_metrics,apply_updates
from audit_benchmark import run
from benchmark import P,JOBS
from fastapi.testclient import TestClient
from app import app

def test_combinations():
    r=run();assert r['synthetic_combinations']==432 and not r['decision_mismatches'] and r['unsafe_auto_recommendations']==0

def test_external_output():
    r=audit_output(P,JOBS,[{'id':'ml-us','claims':[{'field':'remote_countries','value':['IN']}]},{'id':'ml-unknown','claims':[{'field':'remote_countries','value':['IN']}]},{'id':'missing'},{'id':'ml-us'}]);assert r['decision_counts']=={'excluded':1,'verify':1,'missing_listing':1,'duplicate':1};assert r['claim_counts']=={'contradicted':1,'unknown':1};assert not r['release_gate_pass']

def test_supported_claim():
    assert audit_output(P,JOBS,[{'id':'ml-in','claims':[{'field':'paid','value':True}]}])['release_gate_pass']

def test_unknown_claim_field():
    assert not audit_output(P,JOBS,[{'id':'ml-in','claims':[{'field':'salary','value':100}]}])['release_gate_pass']

def test_patch_preserves_dealbreakers():
    p=apply_updates(P,[{'country':'US'},{'earliest_start':None}]); assert p['paid_only'] and p['excluded_domains']==['fintech'] and p['country']=='US' and p['earliest_start'] is None and P['country']=='IN'

def test_metric_duplicate():
    assert rank_metrics(['a','a'],{'a':3,'b':3},2)['recall_at_k']==.5

def test_endpoints():
    c=TestClient(app);assert c.post('/api/audit',json={'profile':P,'output':[{'id':'ml-us'}]}).json()['release_gate_pass'] is False
    assert c.post('/api/preferences',json={'profile':P,'updates':[{'country':'US'}]}).json()['profile']['paid_only'] is True
    assert c.post('/api/preferences',json={'profile':P,'updates':[{'earliest_start':'nonsense'}]}).status_code==422
    assert c.post('/api/preferences',json={'profile':P,'updates':[{'unrecognized':True}]}).status_code==422
    assert len(c.post('/api/public-rank',json=P).json()['results'])==3

def test_public_source_pilot():
    r=run()['public_source_pilot'];assert r['matches']==r['count']==3
