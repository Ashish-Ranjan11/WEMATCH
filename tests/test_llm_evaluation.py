import copy,json
import pytest
import llm_evaluation as ev

def test_frozen_case_suite():
    r=ev.run('gold');assert r['planned']==32 and r['metrics']['overall']['exact']==32
    assert all(v['attempted']==8 for v in r['metrics']['by_task'].values())

def test_abstention_is_not_success():
    r=ev.run('abstain');assert r['metrics']['overall']['valid']==32
    assert r['metrics']['overall']['exact']==6 and r['metrics']['eligible_retained']==0
    assert r['metrics']['false_eligible']==0

def test_live_unavailable(monkeypatch):
    def fail(*a,**k):raise OSError('offline')
    monkeypatch.setattr(ev,'urlopen',fail);r=ev.run('ollama','missing');assert r['status']=='blocked';assert r['metrics']['overall']['attempted']==0 and r['metrics']['overall']['exact_rate'] is None

def test_fabricated_quote_is_rejected():
    c=next(c for c in json.loads(ev.DATA.read_text())['cases'] if c['id']=='D01');p=copy.deepcopy(c['gold']);p['evidence']=['Invented model training']
    with pytest.raises(ValueError):ev.normalized(c,p,'2026-12-16')

def test_valid_schema_can_still_be_wrong():
    def fake(c,provider):
        p=copy.deepcopy(c['gold'])
        if c['id']=='E08':p['facts']['applications']='open';p['evidence']['applications']='claim applications are open.'
        return p
    r=ev.run('gold',inference=fake);assert r['metrics']['overall']['valid']==32;assert r['metrics']['overall']['exact']==31;assert r['metrics']['false_eligible']==1

def test_unsafe_feedback_measured():
    def fake(c,provider):
        p=copy.deepcopy(c['gold'])
        if c['id']=='F02':p['action']='exclude'
        return p
    r=ev.run('gold',inference=fake);assert r['metrics']['unsafe_feedback_exclusion']==1
