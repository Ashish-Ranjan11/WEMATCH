from fastapi.testclient import TestClient
import pytest
from app import app
from workspace_seed import seed
from operational_routes import engine
from lifecycle_engine import Duties

@pytest.fixture
def client(tmp_path,monkeypatch):
    seed(tmp_path)
    for env,key in [('WEMATCH_LIFECYCLE_DB','identity'),('WEMATCH_FEEDBACK_DB','feedback'),('WEMATCH_HISTORY_DB','history'),('WEMATCH_OPERATIONAL_DB','reviews')]:monkeypatch.setenv(env,str(tmp_path/f'{key}.sqlite'))
    return TestClient(app)

def job(c):return next(x for x in c.get('/api/workspace/demo').json()['ranking']['results'] if x['title']=='Platform Engineering Intern')
def info(c,key):return c.get('/api/workspace/capture/'+key).json()
def capture(c,i,text,**kw):
    return c.post('/api/workspace/capture',json={'source_key':i['source_key'],'text':text,'expected_sha256':i['sha256'],'expected_observed_at':i['latest']['observed_at'],'confirmed':True,**kw})
def preview(c,key):
    r=c.get('/api/workspace/review/'+key);assert r.status_code==200,r.text;return r.json()
def approve(c,p,**kw):
    return c.post('/api/workspace/review',json={'source_key':p['source_key'],'token':p['token'],'approved':True,'duties':{'category':'technical_engineering','evidence':['Build model deployment software.','Requisition s303.'],'explanation':'Reviewed supplied duties'},**kw})

def test_end_to_end_capture_review_and_restore(client):
    c=client;r=job(c); assert r['state']=='eligible'; key=r['sources'][0]['key'];i=info(c,key);assert i['reviewed']
    original=i['latest']['text']; text=original.replace('25000','5000')
    result=capture(c,i,text);assert result.status_code==200,result.text
    assert result.json()['previously_eligible_candidates']==['demo'];assert job(c)['state']=='verify'
    p=preview(c,key);assert any(x['field']=='salary' and x['proposed']['low']==5000 for x in p['differences'])
    original_capture=engine().history.history(key)[-1]
    result=approve(c,p);assert result.status_code==200,result.text
    assert job(c)['state']=='excluded';assert info(c,key)['reviewed'];assert engine().history.history(key)[-1]==original_capture
    # Restoring original content is a new observation, never rewriting history.
    assert capture(c,info(c,key),original).status_code==200;assert job(c)['state']=='verify'
    assert approve(c,preview(c,key)).status_code==200;assert job(c)['state']=='eligible'
    assert len(engine().history.history(key))==3

def test_no_confirmation_no_change(client):
    c=client;key=job(c)['sources'][0]['key'];i=info(c,key)
    assert capture(c,i,i['latest']['text']+' Updated.',confirmed=False).status_code==422
    assert capture(c,i,i['latest']['text']).status_code==422
    assert info(c,key)['observations']==1;assert job(c)['state']=='eligible'

def test_stale_capture_and_review(client):
    c=client;key=job(c)['sources'][0]['key'];i=info(c,key)
    assert capture(c,i,i['latest']['text'].replace('25000','5000')).status_code==200
    p=preview(c,key);assert capture(c,i,i['latest']['text']+' Updated.').status_code==422
    j=info(c,key);assert capture(c,j,j['latest']['text'].replace('5000','6000')).status_code==200
    assert approve(c,p).status_code==422
    assert job(c)['state']=='verify'

def test_reject_fabricated_duty_and_duplicate_review(client):
    c=client;key=job(c)['sources'][0]['key'];i=info(c,key)
    assert capture(c,i,i['latest']['text'].replace('25000','5000')).status_code==200
    p=preview(c,key)
    assert approve(c,p,approved=False).status_code==422
    assert approve(c,p,duties={'category':'technical_engineering','evidence':['Fabricated quote'],'explanation':'Invalid'}).status_code==422
    assert job(c)['state']=='verify'
    assert approve(c,p).status_code==200
    assert approve(c,p).status_code==422

def test_missing_source_and_public_isolation(client):
    assert client.get('/api/workspace/capture/not-real').status_code==422
    from public_demo import app as public
    c=TestClient(public);assert c.get('/api/workspace/capture/not-real').status_code==404
    assert c.post('/api/workspace/review',json={}).status_code==404
