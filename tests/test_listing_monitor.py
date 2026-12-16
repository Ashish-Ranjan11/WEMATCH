from datetime import datetime, timezone, timedelta
import pytest
from listing_monitor import Target,poll,render,events
from operational import Operational, Config,source_key
from temporal_engine import Snapshot,Facts,Salary
from lifecycle_engine import Listing,Duties

@pytest.fixture
def registered(tmp_path):
    e=Operational(*[tmp_path/(n+'.sqlite') for n in ['identity','feedback','history','reviews']]); now=datetime.now(timezone.utc);url='https://boards-api.greenhouse.io/v1/boards/example/jobs/123'
    payload={'id':123,'title':'Software engineering internship.','location':{'name':'India'},'content':'<p>Remote within India.</p><p>INR 25000 per month.</p><p>Applications are open.</p><p>Build software.</p>'}
    t=Target(board='example',job_id=123,key='pending');text=render(payload,t)
    l=Listing(portal='greenhouse:example',external_id='123',employer='Example',title=payload['title'],location='India',source=url,text=text,origin='reviewed_source');e.identity.register(l);t=t.model_copy(update={'key':source_key(l)})
    e.save_config('demo',0,Config(intent='software'),True)
    facts=Facts(role='software_engineering',remote_india=True,applications='open',salary=Salary(state='amount',currency='INR',period='month',low=25000,high=25000))
    s=Snapshot(listing_id=t.key,title=l.title,source=url,origin=l.origin,observed_at=(now-timedelta(hours=1)).isoformat(),text=text,facts=facts,evidence={'role':'Software engineering internship.','remote_india':'Remote within India.','applications':'Applications are open.','salary':'INR 25000 per month.'})
    e.approve_evidence(t.key,s,Duties(category='technical_engineering',evidence=['Location: India','Build software.'],explanation='Reviewed'),True)
    return e,t,payload,now

def test_monitor_invalidates_live_rank(registered):
    e,t,p,now=registered
    assert e.rank('demo',now)['counts']['eligible']==1
    p['content']=p['content'].replace('25000','12000')
    event=poll(e,t,lambda _:('retrieved',p),now)
    assert event['state']=='review_required' and event['previously_eligible_candidates']==['demo']
    assert any(d['field']=='salary' and d['proposed']['low']==12000 for d in event['proposed_differences'])
    assert e.rank('demo',now)['counts']['verify']==1
    assert e.history.history(t.key)[-1]['facts']['salary']['state']=='unknown'
    assert events(e)[-1]['state']=='review_required'
def test_unchanged_does_not_renew(registered):
    e,t,p,now=registered
    assert poll(e,t,lambda _:('retrieved',p),now)['state']=='unchanged'
    assert len(e.history.history(t.key))==1

def test_unavailable_not_closed(registered):
    e,t,p,now=registered
    assert poll(e,t,lambda _:('unavailable',None),now)['retrieval']=='unavailable'
    assert e.history.history(t.key)[-1]['facts']['applications'] is None
    assert e.rank('demo',now)['counts']['verify']==1

def test_failure_preserves_prior(registered):
    e,t,p,now=registered
    def bad(_):raise TimeoutError()
    assert poll(e,t,bad,now)['state']=='fetch_error'
    assert len(e.history.history(t.key))==1

def test_reject_mismatched_identity(registered):
    e,t,p,now=registered
    with pytest.raises(ValueError):poll(e,t.model_copy(update={'board':'other'}),lambda _:('retrieved',p),now)

def test_reject_wrong_job_id(registered):
    e,t,p,now=registered;p['id']=124
    assert poll(e,t,lambda _:('retrieved',p),now)['state']=='fetch_error'

def test_review_preserves_original_capture(registered):
    e,t,p,now=registered;p['content']=p['content'].replace('25000','12000')
    poll(e,t,lambda _:('retrieved',p),now)
    original=e.history.history(t.key)[-1]
    from fact_control import extract
    proposal,_=extract(original['text'])
    reviewed=Snapshot.model_validate({**original,**proposal})
    duties=Duties(category='technical_engineering',evidence=['Location: India','Build software.'],explanation='Reviewed')
    e.approve_capture(t.key,reviewed,duties,True)
    assert e.history.history(t.key)[-1]==original
    assert e.rank('demo',now)['counts']['excluded']==1
    with pytest.raises(ValueError):e.approve_capture(t.key,reviewed,duties,True)
