import pytest
from fastapi.testclient import TestClient
from app import app
from workspace_seed import seed
from operational_routes import engine
@pytest.fixture
def client(tmp_path,monkeypatch):
    seed(tmp_path)
    for env,key in [('WEMATCH_LIFECYCLE_DB','identity'),('WEMATCH_FEEDBACK_DB','feedback'),('WEMATCH_HISTORY_DB','history'),('WEMATCH_OPERATIONAL_DB','reviews')]:monkeypatch.setenv(env,str(tmp_path/f'{key}.sqlite'))
    return TestClient(app)
def send(c,text):
    r=c.post('/api/conversation/message',json={'message':text});assert r.status_code==200,r.text;return r.json()
def confirm(c,p,approved=True):return c.post('/api/conversation/approve',json={'id':p['id'],'approved':approved})
def job(s,t):return next(r for r in s['ranking']['results'] if r['title']==t)
def test_conversation_persistent_pay(client):
    c=client; assert 'What matters' in c.get('/').text
    s=send(c,'For AI research internships I require at least ₹10,000 per month, but for software engineering internships I require ₹20,000 per month.')
    assert job(s,'Software Engineering Intern')['state']=='eligible';p=s['pending'][0]
    r=confirm(c,p);assert r.status_code==200,r.text;s=r.json();assert job(s,'Software Engineering Intern')['state']=='excluded';assert job(s,'ML Research Intern')['state']=='eligible';assert 'eligible → excluded' in s['messages'][-1]['text'];assert not s['pending']
    assert confirm(c,p).status_code==409
    assert engine().config('demo')['config']['floors']['software_engineering']==20000
    assert TestClient(app).get('/api/conversation').json()['messages']==s['messages']
def test_role_rule_not_company(client):
    s=send(client,'Never recommend sales internships.');r=confirm(client,s['pending'][0]);assert r.status_code==200,r.text;s=r.json();assert job(s,'AI Engineer Intern')['state']=='suppressed';assert job(s,'ML Research Intern')['state']=='eligible'
def test_no_mutation_on_read_or_dismiss(client):
    s=send(client,'Show my opportunities');assert not s['pending'];s=send(client,'Set software engineering minimum pay to ₹20,000 per month.');r=confirm(client,s['pending'][0],False);assert r.status_code==200;assert job(r.json(),'Software Engineering Intern')['state']=='eligible'
def test_superseded(client):
    p=send(client,'Never recommend sales internships.')['pending'][0];q=send(client,'Set software engineering minimum pay to ₹20,000 per month.')['pending'][0];assert confirm(client,p).status_code==409;assert confirm(client,q).status_code==200
def test_model_failure_no_change(client,monkeypatch):
    def fail(*a):raise RuntimeError('offline')
    monkeypatch.setattr('conversation.extract_feedback',fail);s=send(client,'I prefer model experiments to application development');assert not s['pending'];assert 'No preference was changed' in s['messages'][-1]['text']
