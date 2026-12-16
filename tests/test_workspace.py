from fastapi.testclient import TestClient
from app import app
from workspace_seed import seed
from operational_routes import engine


def test_workspace_workflow(tmp_path,monkeypatch):
    seed(tmp_path)
    for env,key in [('WEMATCH_LIFECYCLE_DB','identity'),('WEMATCH_FEEDBACK_DB','feedback'),('WEMATCH_HISTORY_DB','history'),('WEMATCH_OPERATIONAL_DB','reviews')]:monkeypatch.setenv(env,str(tmp_path/f'{key}.sqlite'))
    c=TestClient(app); assert c.get('/workspace').status_code==200
    def state():return c.get('/api/workspace/demo').json()
    def get(title):return next(r for r in state()['ranking']['results'] if r['title']==title)
    assert get('Software Engineering Intern')['state']=='eligible'
    msg='For AI research internships I require at least ₹10,000 per month, but for software engineering internships I require ₹20,000 per month.'
    p=c.post('/api/operational/pay-preview',json={'candidate':'demo','message':msg}).json()
    assert c.post('/api/operational/pay-confirm',json={k:p[k] for k in ('candidate','message','revision','token')}|{'approved':True}).status_code==200
    assert get('Software Engineering Intern')['state']=='excluded'
    r=get('ML Research Intern');assert len(r['sources'])==2 and r['state']=='eligible'
    assert c.post('/api/lifecycle/state',json={'candidate':'demo','vacancy':r['vacancy'],'revision':0,'state':'applied','reason':'Submitted'}).status_code==200
    assert get('ML Research Intern')['state']=='suppressed'
    msg='Never recommend sales internships.'
    p=c.post('/api/feedback/preview',json={'candidate':'demo','revision':0,'message':msg,'proposal':{'category':'nontechnical_sales_marketing','action':'exclude','quote':msg,'reason':'User-approved role exclusion'}}).json()
    assert c.post('/api/feedback/confirm',json={k:p[k] for k in ('candidate','revision','message','proposal','token')}|{'approved':True}).status_code==200
    assert get('AI Engineer Intern')['state']=='suppressed'
    assert get('Platform Engineering Intern')['state']=='eligible'
    assert engine().config('demo')['revision']==2
    assert len(state()['config_history'])==2


def test_workspace_intake(tmp_path,monkeypatch):
    seed(tmp_path)
    for env,key in [('WEMATCH_LIFECYCLE_DB','identity'),('WEMATCH_FEEDBACK_DB','feedback'),('WEMATCH_HISTORY_DB','history'),('WEMATCH_OPERATIONAL_DB','reviews')]:monkeypatch.setenv(env,str(tmp_path/f'{key}.sqlite'))
    c=TestClient(app);l={'portal':'fixture-c','external_id':'new','employer':'Example','title':'New software','location':'India','source':'Synthetic new','origin':'synthetic','text':'Software engineering internship. Remote within India. INR 25000 per month. Applications are open. Build backend software.'}
    p=c.post('/api/workspace/intake/preview',json={'listing':l}).json(); assert p['extraction']['facts']['salary']['low']==25000
    b={'listing':l,'token':p['token'],'approved':True,'duties':{'category':'technical_engineering','evidence':['Build backend software.'],'explanation':'Reviewed'}}
    assert c.post('/api/workspace/intake/commit',json=b|{'approved':False}).status_code==422
    assert c.post('/api/workspace/intake/commit',json=b|{'listing':l|{'text':l['text']+' Unpaid.'}}).status_code==422
    assert c.post('/api/workspace/intake/commit',json=b|{'duties':b['duties']|{'evidence':['Invented quote']}}).status_code==422
    result=c.post('/api/workspace/intake/commit',json=b);assert result.status_code==200,result.text
    r=next(x for x in c.get('/api/workspace/demo').json()['ranking']['results'] if x['vacancy']==result.json()['vacancy']);assert r['state']=='eligible'
    assert c.post('/api/workspace/intake/commit',json=b).status_code==422
    from public_demo import app as public
    assert TestClient(public).get('/workspace').status_code==404
