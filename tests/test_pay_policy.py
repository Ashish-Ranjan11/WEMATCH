import pytest
from datetime import datetime,timezone
from operational import Operational,Config
from operational_benchmark import exercise
from pay_policy import parse,preview,confirm
from fastapi.testclient import TestClient
from app import app

MSG='For AI research internships I require at least ₹10,000 per month, but for software engineering internships I require ₹20,000 per month. Save these as separate requirements.'
def eng(p):return Operational(*(p/f'{x}.sqlite' for x in ('identity','feedback','history','reviews')))
def test_real_request():assert [(x['field'],x['value']) for x in parse(MSG)]==[('ai_research',10000),('software_engineering',20000)]
@pytest.mark.parametrize('text',['Could I set research pay to INR 12000 monthly?','Set research pay to INR 12000 monthly and exclude sales','Set research pay to INR 12000 monthly and research pay to INR 13000 monthly','Set research pay to INR 12000 monthly if funding permits','Set software pay to USD 25000 monthly','Do not set research pay to INR 12000 monthly'])
def test_no_partial_or_speculative_edit(text):assert parse(text)==[]
def test_persist_and_revalidate(tmp_path):
    exercise(tmp_path);e=eng(tmp_path);now=datetime.now(timezone.utc)
    assert e.rank('demo',now)['counts']['eligible']==1
    m='Set research pay to INR 30000 monthly';p=preview(e,'demo',m)
    assert p['after']['floors']['software_engineering']==20000
    assert p['after']['intent']==p['before']['intent']
    assert e.rank('demo',now)['counts']['eligible']==1
    with pytest.raises(ValueError):confirm(e,'demo',m,p['revision'],p['token'],False)
    confirm(e,'demo',m,p['revision'],p['token'],True)
    e=eng(tmp_path);assert e.rank('demo',now)['counts']['eligible']==0
    assert e.config_history('demo')[-1]['provenance']['message']==m
    with pytest.raises(ValueError):confirm(e,'demo',m,p['revision'],p['token'],True)
    assert e.config_history('other')==[]
def test_api(tmp_path,monkeypatch):
    for env,db in [('WEMATCH_LIFECYCLE_DB','identity'),('WEMATCH_FEEDBACK_DB','feedback'),('WEMATCH_HISTORY_DB','history'),('WEMATCH_OPERATIONAL_DB','reviews')]:monkeypatch.setenv(env,str(tmp_path/f'{db}.sqlite'))
    e=eng(tmp_path);e.save_config('demo',0,Config(intent='ML'),True);c=TestClient(app)
    r=c.post('/api/operational/pay-preview',json={'candidate':'demo','message':MSG});assert r.status_code==200;p=r.json()
    r=c.post('/api/operational/pay-confirm',json={'candidate':'demo','message':MSG,'revision':p['revision'],'token':p['token'],'approved':True});assert r.status_code==200
    assert c.get('/api/operational/config-history/demo').json()[-1]['provenance']['edits'][1]['value']==20000
