"""Executable opportunity policy. Evaluates declared facts, not live vacancies."""
from datetime import date
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)

class Policy(Strict):
    remote_enabled: bool = True
    remote_country: str = Field(default='IN', pattern=r'^[A-Z]{2}$')
    onsite_enabled: bool = True
    onsite_start_month: str = Field(default='2027-06', pattern=r'^\d{4}-(0[1-9]|1[0-2])$')
    onsite_months: int = Field(default=12, ge=1, le=36)
    consider_unpaid_research: bool = True
    require_explicit_pay_amount: bool = True
    @model_validator(mode='after')
    def tracks(self):
        if not (self.remote_enabled or self.onsite_enabled):
            raise ValueError('Enable at least one track')
        return self

class Job(Strict):
    id: str = Field(min_length=1, max_length=100)
    title: str = Field(min_length=1, max_length=250)
    mode: Literal['remote','onsite','hybrid'] | None = None
    remote_countries: list[str] | None = None
    onsite_country: str | None = None
    start_date: str | None = None
    duration_months: int | None = Field(default=None, ge=1, le=60)
    role_type: Literal['industry','research_fellowship'] | None = None
    pay: Literal['explicit_amount','paid_unspecified','unpaid','unknown'] = 'unknown'
    pay_text: str = Field(default='', max_length=500)
    work_authorized: bool | None = None
    source: str = Field(default='', max_length=1000)
    evidence_note: str = Field(default='', max_length=1200)
    @model_validator(mode='after')
    def dates(self):
        if self.start_date is not None:
            date.fromisoformat(self.start_date)
        return self

def check(field, status, evidence):
    return dict(field=field, status=status, evidence=evidence)

def eq(field, actual, expected):
    return check(field, 'unknown' if actual is None else 'pass' if actual==expected else 'conflict', actual)

def status(checks):
    states={c['status'] for c in checks}
    return 'excluded' if 'conflict' in states else 'verify' if 'unknown' in states else 'manual' if 'manual' in states else 'pass'

def compensation(p,j):
    if j.pay=='explicit_amount': return check('compensation','pass',j.pay_text or j.pay)
    if j.pay=='paid_unspecified': return check('compensation','unknown' if p.require_explicit_pay_amount else 'pass',j.pay_text or j.pay)
    if j.pay=='unknown': return check('compensation','unknown',j.pay_text or 'No verified compensation')
    if j.role_type is None: return check('compensation','unknown' if p.consider_unpaid_research else 'conflict','Unpaid; role classification unknown')
    if p.consider_unpaid_research and j.role_type=='research_fellowship': return check('compensation','manual','Unpaid research exception: candidate review required')
    return check('compensation','conflict','Unpaid role outside permitted exception')

def evaluate(p:Policy,j:Job):
    branches={}
    if p.remote_enabled:
        countries=j.remote_countries
        geo=check('remote geography','unknown' if countries is None else 'pass' if p.remote_country in countries or 'WORLDWIDE' in countries else 'conflict',countries)
        branches['remote']=[eq('work mode',j.mode,'remote'),geo,compensation(p,j)]
    if p.onsite_enabled:
        abroad=check('outside home country','unknown' if j.onsite_country is None else 'conflict' if j.onsite_country==p.remote_country else 'pass',j.onsite_country)
        branches['onsite']=[eq('work mode',j.mode,'onsite'),abroad,eq('joining month',j.start_date[:7] if j.start_date else None,p.onsite_start_month),eq('duration months',j.duration_months,p.onsite_months),eq('work authorization',j.work_authorized,True),compensation(p,j)]
    tracks={k:{'decision':status(v),'checks':v} for k,v in branches.items()}
    order={'pass':0,'manual':1,'verify':2,'excluded':3}
    decision=min((v['decision'] for v in tracks.values()),key=order.get)
    return {'id':j.id,'title':j.title,'decision':decision,'tracks':tracks,'source':j.source,'evidence_note':j.evidence_note}

def evaluate_all(p,jobs):
    if len({j.id for j in jobs})!=len(jobs): raise ValueError('Duplicate listing IDs')
    rows=[evaluate(p,j) for j in jobs]
    return {'scope':'Configured policy checks only; not full hiring eligibility or live verification','policy':p.model_dump(),'counts':{s:sum(r['decision']==s for r in rows) for s in ['pass','manual','verify','excluded']},'results':rows}
