import json
from pathlib import Path
from itertools import product
import pytest
from policy_engine import Policy, Job, evaluate, evaluate_all
from policy_routes import router
from fastapi import FastAPI
from fastapi.testclient import TestClient
FIX=json.loads((Path(__file__).parents[1]/'data/policy_cases.json').read_text())
def job(**kw):
    return Job.model_validate({'id':'j','title':'Job',**kw})
def test_transcript():
    out=evaluate_all(Policy(),[Job.model_validate(j) for j in FIX['observed']]); assert out['counts']=={'pass':3,'manual':0,'verify':4,'excluded':1}
def test_branch_isolation():
    j=job(mode='remote',remote_countries=['IN'],start_date='2026-12-16',duration_months=2,pay='explicit_amount'); assert evaluate(Policy(),j)['decision']=='pass'
def test_onsite_date_and_duration():
    for month,duration in product(['2027-06-01','2027-01-01'],[12,3]):
        j=job(mode='onsite',onsite_country='DE',start_date=month,duration_months=duration,pay='explicit_amount',work_authorized=True); assert evaluate(Policy(),j)['decision']==('pass' if month=='2027-06-01' and duration==12 else 'excluded')
def test_unknown_authorization():
    j=job(mode='onsite',onsite_country='DE',start_date='2027-06-01',duration_months=12,pay='explicit_amount'); assert evaluate(Policy(),j)['decision']=='verify'
def test_compensation_exception_matrix():
    for exception,role,pay in product([True,False],['industry','research_fellowship',None],['explicit_amount','paid_unspecified','unknown','unpaid']):
        j=job(mode='remote',remote_countries=['IN'],role_type=role,pay=pay)
        expect='pass' if pay=='explicit_amount' else 'verify' if pay in ['unknown','paid_unspecified'] else 'manual' if exception and role=='research_fellowship' else 'verify' if exception and role is None else 'excluded'
        assert evaluate(Policy(consider_unpaid_research=exception),j)['decision']==expect
def test_unknown_geo():
    assert evaluate(Policy(),job(mode='remote',pay='explicit_amount'))['decision']=='verify'
def test_foreign_remote_excluded():
    assert evaluate(Policy(),job(mode='remote',remote_countries=['US'],pay='explicit_amount'))['decision']=='excluded'
def test_paid_unspecified_explicit_toggle():
    j=job(mode='remote',remote_countries=['IN'],pay='paid_unspecified'); assert evaluate(Policy(require_explicit_pay_amount=False),j)['decision']=='pass'
def test_duplicate_ids():
    with pytest.raises(ValueError): evaluate_all(Policy(),[job(),job()])
def test_persist_roundtrip():
    p=Policy(onsite_months=6); assert Policy.model_validate_json(p.model_dump_json())==p
def test_api():
    app=FastAPI(); app.include_router(router); c=TestClient(app); assert c.get('/policy-lab').status_code==200; assert c.get('/api/policy/fixtures').status_code==200; r=c.post('/api/policy/evaluate',json={'policy':{},'jobs':FIX['observed']}); assert r.status_code==200 and r.json()['counts']['pass']==3
