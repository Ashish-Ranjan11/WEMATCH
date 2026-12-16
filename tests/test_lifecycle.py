import json
from pathlib import Path
import pytest
from lifecycle_engine import Listing,Store,compare,Duties,validate_duties
from fastapi.testclient import TestClient
from app import app
F=[Listing.model_validate(x) for x in json.loads((Path(__file__).parents[1]/'data/lifecycle_cases.json').read_text())]
@pytest.fixture
def store(tmp_path):return Store(tmp_path/'life.db')
def test_identity():
    assert compare(F[0],F[1])['state']=='strong_candidate'
    assert compare(F[0],F[2])['state']=='distinct'
    assert compare(F[0],F[3])['state']=='review'
def test_link_requires_approval(store):
    v=store.register(F[0])['vacancy']
    with pytest.raises(ValueError):store.register(F[1],v,False,'same req')
    assert store.register(F[1],v,True,'same req')['vacancy']==v
def test_distinct_guard(store):
    v=store.register(F[0])['vacancy']
    with pytest.raises(ValueError):store.register(F[2],v,True,'wrong')
def test_suppression_restart(store):
    v=store.register(F[0])['vacancy'];store.set_state('a',v,'rejected','not interested',0);store.register(F[1],v,True,'same req')
    store.register(F[2]);new=Store(store.path)
    assert sum(x['suppressed'] for x in new.evaluate('a'))==2
    assert not any(x['suppressed'] for x in new.evaluate('b'))
    assert new.events('a',v)[0]['reason']=='not interested'
def test_revision_and_reversal(store):
    v=store.register(F[0])['vacancy'];store.set_state('a',v,'applied','sent',0)
    with pytest.raises(ValueError):store.set_state('a',v,'active','undo',0)
    store.set_state('a',v,'active','reconsider',1)
    assert len(store.events('a',v))==2 and not store.evaluate('a')[0]['suppressed']
def test_same_source(store):
    v=store.register(F[0])['vacancy']; assert store.register(F[0])=={'vacancy':v,'created':False}
    with pytest.raises(ValueError):store.register(F[0].model_copy(update={'title':'changed'}))
def test_provenance(store):
    v=store.register(F[0])['vacancy']
    with pytest.raises(ValueError):store.register(F[1].model_copy(update={'origin':'transcript'}),v,True,'same')
def test_duty_evidence():
    for idx,cat,quote in [(4,'nontechnical_sales_marketing','Generate leads, make cold calls and sell subscriptions.'),(5,'technical_engineering','Develop and test ML inference APIs for marketing analytics.')]:
        assert validate_duties(F[idx],Duties(category=cat,evidence=[quote],explanation='fixture'))['requires_review']
    with pytest.raises(ValueError):validate_duties(F[4],Duties(category='technical_research',evidence=['not present'],explanation='fabricated'))
def test_api(tmp_path,monkeypatch):
    monkeypatch.setenv('WEMATCH_LIFECYCLE_DB',str(tmp_path/'api.db'));c=TestClient(app)
    assert c.get('/lifecycle-lab').status_code==200
    v=c.post('/api/lifecycle/register',json={'listing':F[0].model_dump()}).json()['vacancy']
    assert c.post('/api/lifecycle/register',json={'listing':F[1].model_dump(),'target':v}).status_code==422
    assert c.post('/api/lifecycle/state',json=dict(candidate='a',vacancy=v,state='applied',reason='sent',revision=0)).status_code==200
    assert c.get('/api/lifecycle/evaluate/a').json()[0]['suppressed']
