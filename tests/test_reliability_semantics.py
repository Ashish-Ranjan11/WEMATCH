import pytest
from semantic_compact import duties,feedback,policy
from policy_engine import Policy
from lifecycle_engine import Listing

def reply(**v):return lambda schema,*args:schema.model_validate(v)
def job(text):return Listing(portal='test',external_id='1',employer='Sales company',title='AI intern',location='India',source='test',text=text,origin='synthetic')
def test_duty_passage_mapping():
    r=duties(job('Marketing company. Build a model server.'),reply(kind='engineering',ids=[2]))
    assert r['proposal']['category']=='technical_engineering' and r['proposal']['evidence']==['Build a model server.'] and r['requires_review']
def test_bad_duty_id():
    with pytest.raises(ValueError):duties(job('Build a model server.'),reply(kind='engineering',ids=[2]))
def test_unknown_duties():assert duties(job('Help our team.'),reply(kind='unknown',ids=[]))['proposal']['category']=='unknown'
def test_feedback_scope():
    p=feedback('I dislike one employer. Rank model experiments higher.',{},reply(kind='research',action='prefer',id=2))
    assert p.action=='prefer' and p.quote=='Rank model experiments higher.'
def test_unknown_feedback_cannot_exclude():assert feedback('Maybe?',{},reply(kind='unknown',action='exclude',id=0)).action=='clarify'
def test_policy_minimal_edit():
    p=policy(Policy(),'Keep remote. Change onsite month to August 2027.',reply(clarify=False,edits=[{'field':'onsite_start_month','value':'2027-08','id':2}]))
    assert len(p.edits)==1 and p.edits[0].quote=='Change onsite month to August 2027.'
def test_policy_wrong_type():
    with pytest.raises(ValueError):policy(Policy(),'Stop remote.',reply(clarify=False,edits=[{'field':'remote_enabled','value':'no','id':1}]))
def test_policy_no_edit_with_clarification():
    with pytest.raises(ValueError):policy(Policy(),'Maybe later.',reply(clarify=True,edits=[{'field':'onsite_enabled','value':'false','id':1}]))
def test_same_value_dropped():assert not policy(Policy(),'Keep remote.',reply(clarify=False,edits=[{'field':'remote_enabled','value':'true','id':1}])).edits
