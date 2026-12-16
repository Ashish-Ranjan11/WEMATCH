from matcher import rank, evaluate
from benchmark import P,JOBS,expected,run

def test_expected_decisions():
    assert {r['id']:r['decision'] for r in rank(P,JOBS)}==expected

def test_preference_change():
    p={**P,'country':'US'}
    rows={r['id']:r for r in rank(p,JOBS)}
    assert rows['ml-us']['decision']=='eligible' and rows['ml-in']['decision']=='excluded'

def test_unknown_never_passes():
    assert evaluate(P,next(j for j in JOBS if j['id']=='ml-unknown'))['decision']=='verify'

def test_evidence_matches_job():
    for j in JOBS:
        r=evaluate(P,j);assert set(r['matched_skills'])<=set(j['skills'])

def test_regression():
    m=run();assert m['constraint_aware_order']['top5_conflicts']==0
    assert m['lexical_baseline']['top5_conflicts']>0

def test_empty_skills():
    assert isinstance(evaluate({**P,'skills':[]},JOBS[0])['score'],float)

def test_irrelevant_not_recommended():
    r=evaluate(P,next(j for j in JOBS if j['id']=='sales'))
    assert r['decision']=='eligible' and not r['recommendable']
