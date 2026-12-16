from datetime import datetime, timezone, timedelta
import pytest
from operational import Operational,source_key
from operational_benchmark import exercise
from lifecycle_engine import Listing,Duties
from temporal_engine import Snapshot

@pytest.mark.parametrize('extra',[
 'Update: we have stopped accepting applications.',
 'Correction: stipend has been reduced to INR 12,000 per month.',
 'India-based applicants are not eligible for this vacancy.',
 'The quoted stipend is only available if a funding grant is approved.',
 'Applications are closed.',
])
def test_current_rank_guard(tmp_path,extra):
    exercise(tmp_path)
    e=Operational(*(tmp_path/f'{x}.sqlite' for x in ('identity','feedback','history','reviews')))
    before=e.rank('demo',datetime.now(timezone.utc)); r=before['recommendations'][0]
    key=r['sources'][0]['key']; old=Snapshot.model_validate(e.history.history(key)[-1]); d=Duties.model_validate(r['sources'][0]['duties'])
    s=old.model_copy(update={'text':old.text+'. '+extra,'observed_at':datetime.now(timezone.utc).isoformat()})
    e.approve_evidence(key,s,d,True)
    after=e.rank('demo',datetime.now(timezone.utc)); actual=next(x for x in after['results'] if x['vacancy']==r['vacancy'])
    assert actual['state']=='verify'
    assert actual['sources'][0]['evidence_guard']['requires_review']
    assert after['counts']['eligible']==0


def test_fully_reviewed_existing_workflow(tmp_path):
    result=exercise(tmp_path)
    assert result['correct']==6
    guard=result['after']['recommendations'][0]['sources'][0]['evidence_guard']
    assert guard is not None and not guard['requires_review']
