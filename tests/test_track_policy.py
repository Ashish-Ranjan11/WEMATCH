from datetime import datetime,timezone,timedelta
import pytest
from operational import Operational,Config,source_key
from temporal_engine import Snapshot,Facts,Salary,Ledger,compare,Floors
from lifecycle_engine import Listing,Duties
from track_policy import OnsitePolicy
from fastapi.testclient import TestClient
from app import app
NOW=datetime(2026,12,16,tzinfo=timezone.utc)

def setup(p,**kwargs):
    e=Operational(*(p/f'{x}.sqlite' for x in ('identity','feedback','history','reviews')))
    e.save_config('demo',0,Config(intent='ML research',onsite=OnsitePolicy(authorized_countries=['DE']),**kwargs),True)
    return e

def add(e,id='one',remote=False,country='DE',start='2027-06-01',duration=12,extra='',salary=25000,currency='INR',portal='A',link=None):
    parts={'role':'AI research internship.','salary':f'{currency} {salary} per month.','remote_india':'Remote within India.' if remote else 'Remote in India not allowed.','applications':'Applications are open.'}
    if country:parts['onsite_country']=f'Onsite in {country}.'
    if start:parts['start_date']=f'Start date: {start}.'
    if duration:parts['duration_months']=f'Duration: {duration} months.'
    req='Requisition R1.'; duties='Train models and evaluate experiments.'
    text=' '.join([req,duties,*parts.values(),extra]).strip()
    l=Listing(portal=portal,external_id=id,employer='Example',title='Research intern',location='Unknown',source=f'Synthetic {portal}/{id}',text=text,origin='synthetic',requisition='R1',requisition_quote=req)
    vid=e.identity.register(l,target=link,approved=bool(link),reason='Reviewed alias' if link else '')['vacancy']
    f=Facts(role='ai_research',salary=Salary(state='amount',currency=currency,period='month',low=salary,high=salary),remote_india=remote,applications='open',onsite_country=country,start_date=start,duration_months=duration)
    s=Snapshot(listing_id=source_key(l),title=l.title,source=l.source,origin=l.origin,observed_at=(NOW-timedelta(hours=1)).isoformat(),text=text,facts=f,evidence=parts)
    d=Duties(category='technical_research',evidence=[req,duties],explanation='Reviewed synthetic work')
    e.approve_evidence(source_key(l),s,d,True)
    return vid,s

@pytest.mark.parametrize('params,expected,track',[({},'eligible','onsite'),({'remote':True,'country':None,'start':'2026-12-20','duration':3},'eligible','remote'),({'start':'2027-07-01'},'excluded',None),({'duration':6},'excluded',None),({'country':'US'},'verify',None),({'country':'IN'},'excluded',None),({'start':None},'verify',None),({'currency':'EUR'},'verify',None),({'salary':5000},'excluded',None),({'extra':'Correction: the role is now only six months.'},'verify',None)])
def test_tracks(tmp_path,params,expected,track):
    e=setup(tmp_path);add(e,**params);r=e.rank('demo',NOW)['results'][0];assert r['state']==expected
    if track:assert r['sources'][0]['tracks'][track]['decision']=='pass'

def test_persistent_candidate_authorization(tmp_path):
    e=setup(tmp_path);add(e,country='US');assert e.rank('demo',NOW)['counts']['verify']==1
    cfg=Config.model_validate(e.config('demo')['config']);cfg.onsite.authorized_countries=['US'];e.save_config('demo',1,cfg,True)
    e=Operational(*(tmp_path/f'{x}.sqlite' for x in ('identity','feedback','history','reviews')));assert e.rank('demo',NOW)['counts']['eligible']==1
    e.save_config('other',0,Config(intent='ML',onsite=OnsitePolicy()),True);assert e.rank('other',NOW)['counts']['verify']==1

def test_legacy_config_and_snapshot(tmp_path):
    e=setup(tmp_path);_,s=add(e); cfg=Config(intent='ML');e.save_config('legacy',0,cfg,True);assert e.rank('legacy',NOW)['counts']['excluded']==1
    assert set(Facts().model_dump())=={'role','salary','remote_india','deadline','applications'}
    with pytest.raises(ValueError):Config(intent='ML',remote_enabled=False)
    original=s.model_dump();original['facts']['duration_months']=6
    with pytest.raises(ValueError):Snapshot.model_validate(original)

def test_alias_track_conflict(tmp_path):
    e=setup(tmp_path);vid,_=add(e);add(e,id='two',portal='B',link=vid,remote=True,country=None,start=None,duration=None)
    r=e.rank('demo',NOW)['results'][0];assert r['state']=='verify';assert 'remote_india' in r['disputed_fields']

def test_onsite_history_missing_fields(tmp_path):
    e=setup(tmp_path);_,s=add(e);v=s.model_dump();v['observed_at']=NOW.isoformat();v['facts'].pop('duration_months');v['evidence'].pop('duration_months');new=Snapshot.model_validate(v)
    assert any(c['field']=='duration_months' and c['kind']=='evidence_missing' for c in compare(s,new,Floors(),NOW.date().isoformat())['changes'])

@pytest.mark.parametrize('params,expected',[({'remote':True,'country':None,'start':'2026-12-20','duration':3},'eligible'),({'remote':True,'country':None,'start':'2027-02-01','duration':3},'verify'),({'remote':True,'country':None,'start':None,'duration':3},'verify'),({},'eligible'),({'remote':True},'verify')])
def test_remote_start_limit_independent(tmp_path,params,expected):
    e=setup(tmp_path,remote_start_by='2027-01-01');add(e,**params);assert e.rank('demo',NOW)['results'][0]['state']==expected

def test_late_remote_excluded_when_onsite_disabled(tmp_path):
    e=setup(tmp_path,remote_start_by='2027-01-01');add(e,remote=True,country=None,start='2027-02-01',duration=3)
    cfg=Config.model_validate(e.config('demo')['config']);cfg.onsite=None;e.save_config('demo',1,cfg,True)
    r=e.rank('demo',NOW)['results'][0];assert r['state']=='excluded';assert r['sources'][0]['tracks']['remote']['decision']=='excluded'

def test_config_api_preserves_other_requirements(tmp_path,monkeypatch):
    for env,db in [('WEMATCH_LIFECYCLE_DB','identity'),('WEMATCH_FEEDBACK_DB','feedback'),('WEMATCH_HISTORY_DB','history'),('WEMATCH_OPERATIONAL_DB','reviews')]:monkeypatch.setenv(env,str(tmp_path/f'{db}.sqlite'))
    e=setup(tmp_path);c=TestClient(app);before=c.get('/api/operational/config/demo').json();cfg=before['config'];cfg['onsite']['duration_months']=9
    resp=c.post('/api/operational/config',json={'candidate':'demo','revision':before['revision'],'config':cfg,'approved':True});assert resp.status_code==200
    assert resp.json()['config']['floors']==before['config']['floors']
    assert c.get('/api/operational/config-history/demo').json()[-1]['provenance']['kind']=='explicit_structured_config'
    assert c.post('/api/operational/config',json={'candidate':'demo','revision':before['revision'],'config':cfg,'approved':True}).status_code==422
