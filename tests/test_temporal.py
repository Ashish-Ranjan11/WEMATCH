import json
from pathlib import Path
import pytest
from temporal_engine import *
from fastapi.testclient import TestClient
from app import app
F=json.loads((Path(__file__).parents[1]/'data/timeline_cases.json').read_text()); P=Floors()
@pytest.mark.parametrize('c',F['pairs'],ids=lambda c:c['name'])
def test_replay(c):
    a,b=map(Snapshot.model_validate,(c['old'],c['new']));r=compare(a,b,P,'2026-12-16');assert r['before']['decision']=='pass';assert r['after']['decision']==c['expected'];assert r['decision_changed']
    if 'missing' in c['name']: assert r['changes'][0]['kind']=='evidence_missing'
def test_snapshot_integrity(tmp_path):
    a,b=map(Snapshot.model_validate,(F['pairs'][0]['old'],F['pairs'][0]['new']));l=Ledger(tmp_path/'x.db'); assert l.append(a)['inserted']; assert not l.append(a)['inserted'];l.append(b);assert len(Ledger(tmp_path/'x.db').history(a.listing_id))==2
    with pytest.raises(ValueError): l.append(a.model_copy(update={'text':a.text+' edited'}))
def test_evidence():
    s=F['pairs'][0]['old'].copy();s['evidence']={'salary':'fabricated'}
    with pytest.raises(ValueError):Snapshot.model_validate(s)
def test_salary_range():
    s=Salary(state='amount',currency='INR',period='month',low=10000,high=50000); f=Facts(role='software_engineering',salary=s,remote_india=True,applications='open'); assert decision(f,P,'2026-12-16')['decision']=='verify'
    assert decision(f,Floors(software_engineering=5000),'2026-12-16')['decision']=='pass'
def test_role_ambiguity():
    s=Snapshot.model_validate(F['observed'][0])
    # applied AI has a ₹10,000 default like research; applications are still unknown
    assert decision(s.facts,P,'2026-12-16')['floor']==10000;assert decision(s.facts,P,'2026-12-16')['decision']=='verify'
    assert decision(s.facts,Floors(applied_ai=None),'2026-12-16')['floor'] is None
    assert decision(s.facts,Floors(applied_ai=None),'2026-12-16')['decision']=='verify'
def test_deadline_not_open():
    f=Facts(role='ai_research',salary=Salary(state='amount',currency='INR',period='month',low=10000,high=15000),remote_india=True,deadline='2027-01-01');assert decision(f,P,'2026-12-16')['decision']=='verify';assert decision(f,P,'2027-01-02')['decision']=='excluded'
def test_api(tmp_path,monkeypatch):
    monkeypatch.setenv('WEMATCH_HISTORY_DB',str(tmp_path/'db')); c=TestClient(app);s=F['pairs'][0]['old']; assert c.get('/timeline-lab').status_code==200;assert c.post('/api/timeline/save',json={'snapshot':s}).status_code==422;assert c.post('/api/timeline/save',json={'snapshot':s,'approved':True}).status_code==200;assert len(c.get('/api/timeline/history/demo-pay').json())==1; assert c.post('/api/timeline/diff',json={'old':s,'new':F['pairs'][0]['new']}).json()['after']['decision']=='excluded'
