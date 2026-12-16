import json
from pathlib import Path
import pytest
from feedback_engine import FeedbackStore,Proposal,preview,RankedInput,rerank,compare_sources
from lifecycle_engine import Listing,Duties
from temporal_engine import Snapshot
from fastapi.testclient import TestClient
from app import app
F=json.loads((Path(__file__).parents[1]/'data/lifecycle_cases.json').read_text())
M='Never accept sales jobs.'
P=Proposal(category='nontechnical_sales_marketing',action='exclude',quote=M,reason='Exclude sales duties, not employer')
def save(s,c='a',p=P,m=M):
    rev=s.state(c)['revision'];v=preview(c,rev,m,p);return s.confirm(c,rev,m,p,v['token'],True)
def test_durable_and_isolated(tmp_path):
    s=FeedbackStore(tmp_path/'f.db');save(s);t=FeedbackStore(s.path);assert t.state('a')['rules'][P.category]['proposal']['quote']==M;assert t.state('b')['rules']=={}
def test_revocation(tmp_path):
    s=FeedbackStore(tmp_path/'f.db');save(s);m='Clear sales rule.';save(s,p=Proposal(category=P.category,action='clear',quote=m,reason=m),m=m);assert not s.state('a')['rules'];assert len(s.history('a'))==2
@pytest.mark.parametrize('approved,token',[ (False,'correct'),(True,'wrong')])
def test_confirmation(tmp_path,approved,token):
    s=FeedbackStore(tmp_path/'f.db');v=preview('a',0,M,P)
    with pytest.raises(ValueError):s.confirm('a',0,M,P,v['token'] if token=='correct' else token,approved)
    assert not s.history('a')
def test_stale_and_quote(tmp_path):
    s=FeedbackStore(tmp_path/'f.db');v=preview('a',0,M,P);save(s)
    with pytest.raises(ValueError):s.confirm('a',0,M,P,v['token'],True)
    with pytest.raises(ValueError):preview('a',1,'different',P)
def item(i,category,quote,score=.5,reviewed=True,lifecycle='active'):
    return RankedInput(vacancy=str(i),listing=Listing.model_validate(F[i]),base_score=score,duties=Duties(category=category,evidence=[quote],explanation='reviewed fixture'),reviewed=reviewed,lifecycle=lifecycle)
def test_role_not_employer(tmp_path):
    s=FeedbackStore(tmp_path/'f.db');save(s);a=item(4,P.category,'Generate leads, make cold calls and sell subscriptions.');b=item(5,'technical_engineering','Develop and test ML inference APIs for marketing analytics.');b.listing.employer=a.listing.employer
    rows=rerank([a,b],s.state('a')['rules']);assert [(r['vacancy'],r['state']) for r in rows]==[('5','retained'),('4','suppressed')]
def test_review_and_lifecycle(tmp_path):
    s=FeedbackStore(tmp_path/'f.db');save(s);a=item(4,P.category,'Generate leads, make cold calls and sell subscriptions.',reviewed=False);b=item(5,'technical_engineering','Develop and test ML inference APIs for marketing analytics.',lifecycle='applied');rows=rerank([a,b],s.state('a')['rules']);assert [r['state'] for r in rows]==['review','suppressed']
def test_soft_feedback(tmp_path):
    s=FeedbackStore(tmp_path/'f.db');m='Prefer model research.';save(s,p=Proposal(category='technical_research',action='prefer',quote=m,reason=m),m=m);assert s.state('a')['rules']['technical_research']['proposal']['action']=='prefer'
    m='Prefer engineering.';save(s,p=Proposal(category='technical_engineering',action='prefer',quote=m,reason=m),m=m);b=item(5,'technical_engineering','Develop and test ML inference APIs for marketing analytics.');assert rerank([b],s.state('a')['rules'])[0]['adjusted_score']==.65

def snapshot(source,pay):
    text=f'INR {pay} per month';return Snapshot(listing_id='same',title='Intern',observed_at='2026-12-16T10:00:00+00:00',source=source,origin='synthetic',text=text,facts={'salary':{'state':'amount','currency':'INR','period':'month','low':pay,'high':pay}},evidence={'salary':text})
def test_disputed_sources():
    a=snapshot('portal A',10000);b=snapshot('portal B',20000);r=compare_sources(a,b,True);f=next(x for x in r['fields'] if x['field']=='salary');assert f['status']=='disputed' and len(f['sources'])==2 and r['requires_review'];assert f['sources'][0]['value']['low']==10000
    with pytest.raises(ValueError):compare_sources(a,b,False)
def test_api(tmp_path,monkeypatch):
    monkeypatch.setenv('WEMATCH_FEEDBACK_DB',str(tmp_path/'api.db'));c=TestClient(app);assert c.get('/feedback-lab').status_code==200
    d=dict(candidate='a',revision=0,message=M,proposal=P.model_dump());r=c.post('/api/feedback/preview',json=d);assert r.status_code==200
    assert c.post('/api/feedback/confirm',json={**d,'token':r.json()['token'],'approved':True}).status_code==200;assert c.get('/api/feedback/a').json()['revision']==1
