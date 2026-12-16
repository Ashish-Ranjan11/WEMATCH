"""Independent remote and overseas onsite tracks; explicit clauses only.
Authorization is a candidate-approved input, never inferred from a listing.
"""
from datetime import date
import re
from pydantic import BaseModel, ConfigDict, Field, model_validator

class OnsitePolicy(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    start_month: str=Field(default='2027-06',pattern=r'^\d{4}-(0[1-9]|1[0-2])$')
    duration_months: int=Field(default=12,ge=1,le=60)
    authorized_countries: list[str]=Field(default_factory=list,max_length=100)
    @model_validator(mode='after')
    def validate_countries(self):
        date.fromisoformat(self.start_month+'-01')
        if any(not re.fullmatch(r'[A-Z]{2}',c) or c=='IN' for c in self.authorized_countries) or len(set(self.authorized_countries))!=len(self.authorized_countries):raise ValueError('Use unique two-letter overseas country codes')
        return self

FIELDS=('onsite_country','start_date','duration_months')
def parse_track_fact(field,span):
    s=span.strip().rstrip('.').strip()
    if field=='onsite_country':
        m=re.fullmatch(r'Onsite in ([A-Z]{2})',s,re.I)
        return m[1].upper() if m else None
    if field=='start_date':
        m=re.fullmatch(r'(?:start date|joining date)\s*:?\s*(\d{4}-\d{2}-\d{2})',s,re.I)
        if m:
            try:return date.fromisoformat(m[1]).isoformat()
            except ValueError:return None
    if field=='duration_months':
        m=re.fullmatch(r'(?:duration\s*:?\s*)?(\d{1,2})\s+months',s,re.I)
        if m and 1<=int(m[1])<=60:return int(m[1])
    return None

def branch_decisions(facts,cfg,as_of):
    from temporal_engine import decision
    tracks={}
    if cfg.remote_enabled:
        base=decision(facts,cfg.floors,as_of)
        if cfg.remote_start_by is not None:
            c=list(base['conflicts']); u=list(base['unknowns']); r=list(base['reasons'])
            if facts.onsite_country is not None:u.append('Remote-specific start date not established for dual-mode listing')
            elif facts.start_date is None:u.append('Remote start date unknown')
            elif date.fromisoformat(facts.start_date)<date.fromisoformat(as_of):u.append('Stated remote start date has passed; confirm flexibility')
            elif date.fromisoformat(facts.start_date)>date.fromisoformat(cfg.remote_start_by):c.append('Remote start is later than candidate limit')
            else:r.append('Remote start meets candidate limit')
            base={**base,'conflicts':c,'unknowns':u,'reasons':r,'decision':'excluded' if c else 'verify' if u else 'pass'}
        tracks['remote']=base
    if cfg.onsite is not None:
        # Reuse shared pay/deadline/closure checks without imposing remote geography.
        base=decision(facts.model_copy(update={'remote_india':True}),cfg.floors,as_of)
        c=list(base['conflicts']); u=list(base['unknowns']); r=list(base['reasons']); p=cfg.onsite
        def require(value,expected,label):
            if value is None:u.append(label+' unknown')
            elif value!=expected:c.append(label+' does not match')
            else:r.append(label+' matches')
        country=facts.onsite_country
        if country is None:u.append('Overseas onsite country unconfirmed')
        elif country=='IN':c.append('Onsite role is in India')
        elif country not in p.authorized_countries:u.append('Candidate work authorization not confirmed for '+country)
        else:r.append('Candidate has recorded work authorization for '+country)
        if facts.remote_india is True:
            u.append('Onsite-specific joining and duration not established for dual-mode listing')
        else:
            require(facts.start_date[:7] if facts.start_date else None,p.start_month,'Onsite joining month')
            require(facts.duration_months,p.duration_months,'Onsite duration')
        if facts.start_date and date.fromisoformat(facts.start_date)<date.fromisoformat(as_of):c.append('Onsite joining date has passed')
        tracks['onsite']={**base,'conflicts':c,'unknowns':u,'reasons':r,'decision':'excluded' if c else 'verify' if u else 'pass'}
    return tracks

def select(tracks):
    order={'pass':0,'verify':1,'excluded':2}
    return min(tracks.values(),key=lambda x:order[x['decision']])
