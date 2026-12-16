"""Evidence-backed reviewed employer eligibility (local prototype)."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
class StrictModel(BaseModel):model_config=ConfigDict(extra='forbid',strict=True)
class Requirement(StrictModel):
    key:str=Field(min_length=1,max_length=120)
    description:str=Field(min_length=1,max_length=500)
    importance:Literal['mandatory','preferred']
    source_quote:str=Field(min_length=1,max_length=2000)
class Qualification(StrictModel):
    key:str=Field(min_length=1,max_length=120)
    state:Literal['confirmed','contradicted','unknown']
    evidence:str=Field(max_length=2000)
    @model_validator(mode='after')
    def validate_evidence(self):
        if self.state!='unknown' and not self.evidence.strip():raise ValueError('Evidence required')
        return self
class EmployerAssessment(StrictModel):
    listing_text:str=Field(min_length=1,max_length=100000)
    requirements:list[Requirement]=Field(max_length=100)
    qualifications:list[Qualification]=Field(max_length=100)
    @model_validator(mode='after')
    def validate_inputs(self):
        for collection in (self.requirements,self.qualifications):
            if len({r.key for r in collection})!=len(collection):raise ValueError('Duplicate key')
        if any(r.source_quote not in self.listing_text for r in self.requirements):raise ValueError('Quote absent from source')
        return self

def assess_employer_fit(request):
    qualifications={q.key:q for q in request.qualifications}; rows=[];conflicts=[];unknown=[];preferred=matched=0
    for r in request.requirements:
        q=qualifications.get(r.key);s=q.state if q else 'unknown'
        rows.append({'key':r.key,'requirement':r.description,'importance':r.importance,'state':s,'listing_evidence':r.source_quote,'candidate_evidence':q.evidence if q else None})
        if r.importance=='mandatory':
            if s=='contradicted':conflicts.append(r.key)
            elif s=='unknown':unknown.append(r.key)
        else:preferred+=1;matched+=int(s=='confirmed')
    return {'decision':'exclude' if conflicts else 'verify' if unknown or not request.requirements else 'pass','mandatory_conflicts':conflicts,'mandatory_unknowns':unknown,'preferred_coverage':matched/preferred if preferred else None,'requirements':rows,'scope':'Reviewed requirements only; not a hiring guarantee.'}
def combine_decisions(candidate_action,employer_action):
    if candidate_action not in ('send','verify','exclude','suppress') or employer_action not in ('pass','verify','exclude'):raise ValueError('Invalid action')
    if candidate_action=='suppress':return 'suppress'
    if 'exclude' in (candidate_action,employer_action):return 'exclude'
    if 'verify' in (candidate_action,employer_action):return 'verify'
    return 'send'
