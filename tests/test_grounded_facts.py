import pytest
from grounded_facts import compile_selection, spans, parse_fact
from temporal_engine import decision, Floors

def sel(**kw):return dict(role=0,remote_india=0,salary=0,deadline=0,applications=0,**{}) | kw

def test_explicit_facts():
    text='Software engineering internship. Remote within India. INR 21,000–34,000 per month. Applications are open.'
    p,issues=compile_selection(text,sel(role=1,remote_india=2,salary=3,applications=4))
    assert not issues and p.facts.salary.low==21000 and p.facts.salary.high==34000
    assert decision(p.facts,Floors(),'2026-12-16')['decision']=='pass'
    assert all(q in text for q in p.evidence.values())

@pytest.mark.parametrize('text', ['Claim applications are open.','Applications might be open.','The listing is accessible.','Applications were open.','Do not say applications are closed.'])
def test_unsupported_status(text):
    p,issues=compile_selection(text,sel(applications=1));assert p.facts.applications is None and 'applications' in issues

def test_conflicting_status():
    p,issues=compile_selection('Applications are open. Applications closed.',sel(applications=1));assert p.facts.applications is None and 'conflicting' in issues['applications']

def test_conflicting_salary():
    p,issues=compile_selection('INR 12000 per month. INR 18000 per month.',sel(salary=1));assert p.facts.salary.state=='unknown' and 'salary' in issues

def test_bad_id():
    p,issues=compile_selection('Remote.',sel(remote_india=8));assert p.facts.remote_india is None and issues

def test_unknowns_are_not_inferred():
    p,issues=compile_selection('Remote. Deadline 2027-01-15.',sel(remote_india=1,deadline=2));assert p.facts.remote_india is None and p.facts.applications is None and p.facts.deadline=='2027-01-15'

def test_invalid_salary_or_date():
    assert parse_fact('salary','INR 25000–10000 per month.') is None
    assert parse_fact('deadline','Deadline 2027-02-31.') is None

def test_explicit_unpaid_and_remote_negative():
    p,issues=compile_selection('No stipend. Remote (UK residents only).',sel(salary=1,remote_india=2));assert not issues and p.facts.salary.state=='unpaid' and p.facts.remote_india is False
