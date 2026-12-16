import pytest
from fact_review_gate import assess
BASE='AI research internship. Remote within India. INR 18,000 per month. Applications are open.'
@pytest.mark.parametrize('extra', ['Update: we have stopped accepting applications.', 'Correction: stipend has been reduced to INR 2,000 per month.', 'India-based applicants are not eligible for this vacancy.', 'The quoted stipend is only available if a funding grant is approved.', 'We have a lovely office.'])
def test_unparsed_pass_requires_review(extra):
    r=assess(BASE+' '+extra,'2026-12-16')
    assert r['base_decision']=='pass' and r['decision']=='verify' and r['unparsed']==[extra]
def test_fully_parsed_pass():
    assert assess(BASE,'2026-12-16')['decision']=='pass'
def test_gate_never_promotes_excluded():
    assert assess('AI research internship. Unpaid internship. Some other text.','2026-12-16')['decision']=='excluded'
