from datetime import datetime,timezone
from fastapi.testclient import TestClient
from app import app
from workspace_seed import seed
from operational import source_key
from lifecycle_engine import Listing
from integration import review,Batch,Pick
from integration_replay import run


def test_full_host_replay(tmp_path):
    r=run(tmp_path);assert r['passed']==r['total'],r['checks'];assert r['total']==10
    assert r['other_workflows']['monitor']['after']=='excluded'

def test_unknown_source_not_delivered(tmp_path):
    e=seed(tmp_path);r=review(e,Batch(candidate='demo',picks=[Pick(match_id='a',source_key='unknown',reason='Guaranteed open',score=1.0)]),datetime.now(timezone.utc))
    assert r['counts']['verify']==1 and not r['deliver']
    assert r['audit'][0]['original_reason']=='Guaranteed open'

def test_subset_does_not_inject_matches(tmp_path):
    e=seed(tmp_path);l=Listing.model_validate(next(x['listing'] for x in e.identity.list() if x['listing']['external_id']=='s303'))
    r=review(e,Batch(candidate='demo',picks=[Pick(match_id='one',source_key=source_key(l),reason='Original',score=0.75)]),datetime.now(timezone.utc))
    assert len(r['audit'])==len(r['deliver'])==1
    assert r['deliver'][0]['host_score']==0.75 and r['deliver'][0]['original_reason']=='Original'

def test_api_and_missing_candidate(tmp_path,monkeypatch):
    e=seed(tmp_path)
    for env,key in [('WEMATCH_LIFECYCLE_DB','identity'),('WEMATCH_FEEDBACK_DB','feedback'),('WEMATCH_HISTORY_DB','history'),('WEMATCH_OPERATIONAL_DB','reviews')]:monkeypatch.setenv(env,str(tmp_path/f'{key}.sqlite'))
    c=TestClient(app);assert c.post('/api/integration/review',json={'candidate':'missing','picks':[]}).status_code==422
    assert c.post('/api/integration/review',json={'candidate':'demo','picks':[]}).json()['deliver']==[]
    p={'match_id':'one','source_key':'unknown','reason':'','score':0.5}
    assert c.post('/api/integration/review',json={'candidate':'demo','picks':[p,p]}).status_code==422
