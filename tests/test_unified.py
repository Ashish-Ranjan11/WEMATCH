from unified import run_demo
from fastapi.testclient import TestClient
from app import app

def test_transcript_not_claimed_open():
    r=run_demo(); assert len(r['jobs'])==8; assert all(x['final']!='pass' for x in r['jobs']); assert next(x for x in r['jobs'] if x['id']=='evnek')['final']=='excluded'
def test_context_and_unknowns():
    r=run_demo(); assert r['audit']['claims'][0]['finding']=='out_of_scope'; assert r['audit']['active_track']=='remote'
def test_alias_and_feedback_replay():
    r=run_demo(); assert sum(x['state']=='rejected' for x in r['lifecycle'])==2; assert sum(x['state']=='retained' for x in r['ranking'])==1; assert r['history'][0]['revision']==1

def test_change_and_conflict():
    r=run_demo(); assert len(r['changes'])==5; assert next(x for x in r['changes'] if x['name']=='closure')['after']['decision']=='excluded'; assert next(x for x in r['dispute']['fields'] if x['field']=='salary')['status']=='disputed'
def test_api_floor_adjustment():
    c=TestClient(app); r=c.post('/api/demo/replay',json={'software_floor':60000}); assert r.status_code==200; assert next(x for x in r.json()['jobs'] if x['id']=='ums')['final']=='excluded'; assert c.get('/demo').status_code==200
