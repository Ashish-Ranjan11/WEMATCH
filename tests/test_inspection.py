import json
from pathlib import Path
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from policy_engine import Policy, Job
from inspection_engine import *
from inspection_benchmark import run
from inspection_routes import router

def test_replay():
    r=run('fixture'); assert r['passed']==r['total']==9

def test_fabricated_quote():
    with pytest.raises(ValueError): preview_policy(Policy(),'hello',PolicyProposal(edits=[PolicyEdit(field='onsite_months',value=6,quote='six months')]))

def test_type():
    with pytest.raises(ValueError): preview_policy(Policy(),'six months',PolicyProposal(edits=[PolicyEdit(field='onsite_months',value='6',quote='six months')]))

def test_duplicate():
    e=PolicyEdit(field='onsite_months',value=6,quote='six months')
    with pytest.raises(ValueError): preview_policy(Policy(),'six months',PolicyProposal(edits=[e,e]))

def test_confirmation_revision():
    p=Policy(); msg='six months'; prop=PolicyProposal(edits=[PolicyEdit(field='onsite_months',value=6,quote=msg)])
    r=preview_policy(p,msg,prop)
    with pytest.raises(ValueError): confirm_policy(p,msg,prop,r['revision'],False)
    with pytest.raises(ValueError): confirm_policy(Policy(remote_country='US'),msg,prop,r['revision'],True)
    assert confirm_policy(p,msg,prop,r['revision'],True)['onsite_months']==6

def test_wrong_active_track():
    with pytest.raises(ValueError): audit_claims(Policy(),Job(id='a',title='Job',mode='remote'),'onsite','Reason',ClaimProposal(claims=[]))

def test_no_claims_not_pass():
    r=audit_claims(Policy(),Job(id='a',title='Job',mode='remote'),'remote','Reason',ClaimProposal(claims=[]))
    assert r['active_decision']=='verify' and not r['claims'] and 'does not establish' in r['coverage_warning']

def test_unknown_claim():
    j=Job(id='a',title='Job',mode='remote',remote_countries=['IN']); r=audit_claims(Policy(),j,'remote','Paid.',ClaimProposal(claims=[Claim(track='remote',field='compensation',verdict='pass',quote='Paid.')]))
    assert r['claims'][0]['finding']=='unverified'

def test_route_and_no_fallback(monkeypatch):
    import inspection_routes
    app=FastAPI();app.include_router(router);c=TestClient(app); assert c.get('/inspection-lab').status_code==200
    assert c.get('/api/inspection/fixtures').status_code==200
    def fail(*a): raise OSError('offline')
    monkeypatch.setattr(inspection_routes,'llm_compile',fail)
    r=c.post('/api/inspection/compile',json={'policy':{},'message':'six months','provider':'ollama'}); assert r.status_code==503

def test_live_adapter_mock(monkeypatch):
    import inspection_engine as e
    def fake(schema,system,data):
        assert 'latest_message' in data
        return schema.model_validate({'edits':[{'field':'onsite_months','value':6,'quote':'six months'}]})
    monkeypatch.setattr(e,'ollama_json',fake)
    assert e.llm_compile(Policy(),'six months').edits[0].value==6

def test_clarification_and_edit_rejected():
    p=PolicyProposal(clarification='Which?',edits=[PolicyEdit(field='onsite_months',value=6,quote='six months')])
    with pytest.raises(ValueError): preview_policy(Policy(),'six months',p)
