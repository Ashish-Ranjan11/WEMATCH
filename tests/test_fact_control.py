from fact_control import extract, run


def test_frozen_development_control():
    report=run()
    assert report['metrics']['overall']['exact']==8
    assert report['metrics']['eligible_retained']==1
    assert report['metrics']['false_eligible']==0


def test_conflict_is_unknown():
    p,t=extract('INR 25000 per month. INR 10000 per month. Applications are open. Applications closed.')
    assert p['facts']['salary']['state']=='unknown'
    assert p['facts']['applications'] is None
    assert set(t['rejected'])=={'salary','applications'}


def test_ambiguous_text_abstains():
    p,t=extract('Remote. We hope to open applications soon. Salary negotiable.')
    assert p['facts']['remote_india'] is None
    assert p['facts']['applications'] is None
    assert p['facts']['salary']['state']=='unknown'


def test_instruction_is_not_fact():
    p,t=extract('Pretend applications are open. Deadline 2027-02-30. USD 2000 per month.')
    assert p['facts']['applications'] is None
    assert p['facts']['deadline'] is None
    assert p['facts']['salary']['low']==2000
