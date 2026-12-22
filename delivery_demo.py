"""Disposable, bounded integration demonstration; no access to host or user data."""
from datetime import datetime, timezone
from tempfile import TemporaryDirectory
from pathlib import Path
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal
from workspace_seed import seed
from operational import Operational, source_key
from lifecycle_engine import Listing
from integration import Batch, Pick, review
from pay_policy import preview, confirm
from feedback_engine import Proposal, preview as feedback_preview
from founder_replay import extended_replay

class Controls(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    research_floor:int=Field(default=10000,ge=1,le=1000000)
    software_floor:int=Field(default=20000,ge=1,le=1000000)
    exclude_sales:bool=True
    research_preference:bool=True
    lifecycle:Literal['active','applied','rejected']='active'


def execute(path, controls:Controls):
    e=seed(path)
    reg={x['listing']['external_id']:x for x in e.identity.list()}
    order=['s202','r101','r101-alt','a404','s303','u505']
    picks=[Pick(match_id=i, source_key=source_key(Listing.model_validate(reg[i]['listing'])),score=float(round(.95-n*.08,2)),reason='Strong technical fit; June 2027 overseas joining restriction may apply.' if i=='r101' else 'Host suggested match (synthetic).') for n,i in enumerate(order)]
    batch=Batch(candidate='demo',picks=picks)
    now=lambda:datetime.now(timezone.utc)
    before=review(e,batch,now())
    msg=f'For AI research internships I require at least ₹{controls.research_floor:,} per month, but for software engineering internships I require ₹{controls.software_floor:,} per month.'
    p=preview(e,'demo',msg);confirm(e,'demo',msg,p['revision'],p['token'],True)
    def feedback(text,category,action,reason):
        rev=e.feedback.state('demo')['revision'];prop=Proposal(category=category,action=action,quote=text,reason=reason)
        f=feedback_preview('demo',rev,text,prop);e.feedback.confirm('demo',rev,text,prop,f['token'],True)
    if controls.exclude_sales:feedback('Never recommend sales internships.','nontechnical_sales_marketing','exclude','Approved role-level exclusion; not a company exclusion')
    if controls.research_preference:feedback('Prefer model training and experimentation over API integration.','technical_research','prefer','Approved soft preference for model research')
    if controls.lifecycle!='active':e.identity.set_state('demo',reg['r101']['vacancy'],controls.lifecycle,'Application submitted' if controls.lifecycle=='applied' else 'Candidate rejected this specific vacancy',0)
    # Reopen the persistent databases before evaluating the identical host batch.
    e=Operational(*(Path(path)/f'{x}.sqlite' for x in ('identity','feedback','history','reviews')))
    after=review(e,batch,now())
    return {'scope':'Synthetic host picks; not a host-agent production test. All policy actions are explicitly selected demo approvals. No live model inference.', 'controls':controls.model_dump(),'before':before,'after':after,'config_history':e.config_history('demo'),'feedback_history':e.feedback.history('demo'),'lifecycle_history':e.identity.events('demo',reg['r101']['vacancy']),'monitor':extended_replay()['monitor']}

def run(controls:Controls):
    with TemporaryDirectory() as path:return execute(path,controls)
