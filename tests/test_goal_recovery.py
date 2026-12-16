from goal_replay import run,d,GOALS
from goal_recovery import assess,GoalBatch,audit,RegistryRequest,registry_audit
from workspace_seed import seed
from datetime import datetime,timezone
from fastapi.testclient import TestClient
from public_demo import app

def test_transcript_mismatch_and_older_lead():
    r=run()['transcript'];assert r['counts']['delivered_unsupported']==5
    assert r['counts']['recovery_supported']==0 and r['counts']['recovery_investigate']==1
    assert r['rows'][-1]['id']=='vaiu-ai'

def test_title_independent():
    r=run()['synthetic'];assert r['counts']['recovery_supported']==3
    assert r['counts']['delivered_unsupported']==1

def test_no_title_only_match():
    assert assess(d('x','GPU Inference Engineer',['Build dashboards.']),GOALS)['relevance']=='not_supported'

def test_preferred_is_not_work():
    r=assess(d('x','Engineer',['Experience with distributed training preferred.']),GOALS)
    assert r['relevance']=='investigate' and not r['supported_goals']

def test_negation_not_support():
    r=assess(d('x','Engineer',['Build GPU inference software.','No GPU inference work will be assigned.']),GOALS)
    assert r['relevance']=='investigate'

def test_original_quote():
    quote='Implement distributed training.';r=assess(d('x','Engineer',[quote]),GOALS)
    assert r['evidence'][0]['quote']==quote

def test_no_silent_goal_change():
    r=audit(GoalBatch(goals=['computer_vision'],documents=[d('x','Engineer',['Build GPU inference.'])]));assert r['rows'][0]['relevance']=='not_supported'

def test_registry_read_only(tmp_path):
    e=seed(tmp_path);before=e.config('demo');r=registry_audit(e,RegistryRequest(candidate='demo',goals=GOALS,delivered_source_keys=[]),datetime.now(timezone.utc));assert e.config('demo')==before and r['recovery']==[]

def test_public_endpoint():
    r=TestClient(app).get('/api/delivery/goal-replay');assert r.status_code==200 and r.json()['transcript']['counts']['delivered_unsupported']==5

def test_counterfactual_changes_only_one_floor():
    from goal_replay import counterfactual
    r=counterfactual();a,b=r['alternatives'];assert a['newly_sendable']==[] and b['newly_sendable']==['s202'];assert b['counts']['send']==r['baseline']['send']+1

def test_registry_recovery_respects_history_and_pay(tmp_path):
    from lifecycle_engine import Listing,Duties
    from operational import source_key,Config
    from temporal_engine import Snapshot
    from workspace_routes import facts_for
    e=seed(tmp_path)
    def add(i,pay):
        work='Build GPU inference services using TensorRT.'
        text=f'Requisition {i}. Software engineering internship. Remote within India. INR {pay} per month. Applications are open. {work}'
        l=Listing(portal='fixture-a',external_id=i,employer='Synthetic Systems',title='Platform Intern',location='India remote',source='Synthetic '+i,origin='synthetic',text=text,requisition=i,requisition_quote=f'Requisition {i}.')
        vid=e.identity.register(l)['vacancy'];k=source_key(l);p,_=facts_for(l)
        e.approve_evidence(k,Snapshot(listing_id=k,title=l.title,source=l.source,origin=l.origin,text=text,observed_at=datetime.now(timezone.utc).isoformat(),**p),Duties(category='technical_engineering',evidence=[work,f'Requisition {i}.'],explanation='Reviewed synthetic role'),True)
        return vid,k
    v,k=add('target',25000);_,low=add('low',5000);request=RegistryRequest(candidate='demo',goals=GOALS,delivered_source_keys=[])
    r=registry_audit(e,request,datetime.now(timezone.utc));assert r['recovery']==[k];assert low not in r['recovery']
    e.identity.set_state('demo',v,'applied','Applied to this role',0);assert registry_audit(e,request,datetime.now(timezone.utc))['recovery']==[]
