from fastapi.testclient import TestClient
import comparison_chat as c
from comparison_app import app

def setup(tmp_path,monkeypatch):
    monkeypatch.setattr(c,'STATE',tmp_path)
    def model(schema,*args):
        if schema is c.Answer:return c.Answer(text='Test double, not live inference')
        return c.Plan(action='reject',target='r101',quote='Reject vacancy r101')
    monkeypatch.setattr(c,'ollama_json',model)
    client=TestClient(app);sid=client.post('/comparison/session').json()['session'];return client,sid

def test_memory_and_approval(tmp_path,monkeypatch):
    client,sid=setup(tmp_path,monkeypatch)
    t=client.post('/comparison/message',json={'session':sid,'text':'Reject vacancy r101'}).json()['turn'];assert t['elip'] is None
    assert t['result']['approval']; assert not any(x['events'] for x in client.get('/comparison/session/'+sid).json()['state']['history'])
    r=client.post('/comparison/approve',json={'session':sid,'token':t['result']['approval'],'approved':True}).json()
    a={x['id']:x['action'] for x in r['turn']['result']['rows']};assert a['r101']==a['r101-alt']=='suppress';assert a['s202']=='send'
    assert len(client.get('/comparison/session/'+sid).json()['turns'])==2

def test_exact_record_and_compare(tmp_path,monkeypatch):
    client,sid=setup(tmp_path,monkeypatch);record=next(x for x in c.RECORDS if x['tool']=='compare')
    before=client.get('/comparison/session/'+sid).json()['state']
    r=client.post('/comparison/message',json={'session':sid,'text':record['prompt']}).json();assert r['turn']['elip']==record['reply'];assert r['turn']['result']['rows'];assert r['state']==before

def test_model_unavailable_no_fake_answer(tmp_path,monkeypatch):
    client,sid=setup(tmp_path,monkeypatch)
    def fail(*args):raise OSError('offline')
    monkeypatch.setattr(c,'ollama_json',fail)
    r=client.post('/comparison/message',json={'session':sid,'text':'Find roles'}).json()['turn'];assert r['answer'] is None and r['result'] is None

def test_goal_no_false_eligibility(tmp_path,monkeypatch):
    client,sid=setup(tmp_path,monkeypatch);monkeypatch.setattr(c,'rank_text',lambda q,d:(list(d),{k:.1 for k in d}))
    record=c.RECORDS[0];r=client.post('/comparison/message',json={'session':sid,'text':record['prompt']}).json()['turn']['result'];assert r['counts']['delivered_unsupported']==5;assert all(x['action']!='send' for x in r['rows'])

def test_pay_and_career_direction(tmp_path,monkeypatch):
    client,sid=setup(tmp_path,monkeypatch)
    text='For AI research internships I require at least ₹10,000 per month, but for software engineering internships I require ₹20,000 per month.'
    r=client.post('/comparison/message',json={'session':sid,'text':text}).json();token=r['turn']['result']['approval'];assert r['state']['config']['config']['floors']['software_engineering']==10000
    r=client.post('/comparison/approve',json={'session':sid,'token':token,'approved':True}).json();assert r['state']['config']['config']['floors']['software_engineering']==20000
    assert next(x for x in r['turn']['result']['rows'] if x['id']=='s202')['action']=='exclude'
    record=next(r for r in c.RECORDS if r['tool']=='intent');r=client.post('/comparison/message',json={'session':sid,'text':record['prompt']}).json();token=r['turn']['result']['approval'];r=client.post('/comparison/approve',json={'session':sid,'token':token,'approved':True}).json();assert 'ML systems and infrastructure' in r['state']['config']['config']['intent']

def test_reviewed_employer_cases(tmp_path,monkeypatch):
    client,sid=setup(tmp_path,monkeypatch);record=next(r for r in c.RECORDS if r['tool']=='eligibility');r=client.post('/comparison/message',json={'session':sid,'text':record['prompt']}).json()['turn']['result'];assert len(r['rows'])==3;assert all(x['action']=='verify' for x in r['rows']);assert r['rows'][2]['employer_assessment']['preferred_coverage']==0
