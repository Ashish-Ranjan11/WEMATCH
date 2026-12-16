from datetime import datetime,timezone,timedelta
from operational import Operational, Config
from operational_benchmark import exercise
from fastapi.testclient import TestClient
from app import app
import pytest

def test_end_to_end(tmp_path):
    r=exercise(tmp_path);assert r['correct']==r['total']==6
    assert r['before']['counts']=={'eligible':4,'verify':2,'excluded':0,'suppressed':0}
    assert r['after']['counts']=={'eligible':1,'verify':2,'excluded':1,'suppressed':2}
    assert len(r['after']['recommendations'])==1
    assert any(len(x['sources'])==2 and x['state']=='suppressed' for x in r['after']['results'])
    assert any(x['disputed_fields']==['salary'] and x['state']=='verify' for x in r['after']['results'])

def test_freshness_and_isolation(tmp_path):
    exercise(tmp_path);e=Operational(*(tmp_path/f'{x}.sqlite' for x in ('identity','feedback','history','reviews')))
    assert not e.rank('demo',datetime.now(timezone.utc)+timedelta(days=8))['recommendations']
    with pytest.raises(ValueError):e.rank('other',datetime.now(timezone.utc))
    e.save_config('other',0,Config(intent='AI'),True)
    r=e.rank('other',datetime.now(timezone.utc)); assert r['counts']['suppressed']==0

def test_config_revisions(tmp_path):
    e=Operational(*(tmp_path/f'{x}.sqlite' for x in ('identity','feedback','history','reviews')))
    with pytest.raises(ValueError):e.save_config('demo',0,Config(intent='AI'),False)
    e.save_config('demo',0,Config(intent='AI'),True)
    with pytest.raises(ValueError):e.save_config('demo',0,Config(intent='AI'),True)
    with pytest.raises(ValueError):e.rank('demo',datetime.now())

def test_api(tmp_path,monkeypatch):
    for env,db in [('WEMATCH_LIFECYCLE_DB','identity'),('WEMATCH_FEEDBACK_DB','feedback'),('WEMATCH_HISTORY_DB','history'),('WEMATCH_OPERATIONAL_DB','reviews')]:monkeypatch.setenv(env,str(tmp_path/f'{db}.sqlite'))
    exercise(tmp_path);c=TestClient(app);r=c.get('/api/operational/rank/demo');assert r.status_code==200;assert r.json()['counts']['eligible']==1
    assert c.get('/api/operational/rank/missing').status_code==422
    assert c.get('/operational').status_code==200
