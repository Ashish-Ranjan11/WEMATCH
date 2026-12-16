"""Proposed post-retrieval integration. No dependency on a vendor API.
The host supplies ranked source IDs and reasons. WEMATCH returns delivery decisions,
without replacing the host's retrieval, score, or original reason.
"""
from datetime import datetime, timezone
from pydantic import BaseModel, ConfigDict, Field, model_validator
from fastapi import APIRouter, HTTPException
from operational_routes import engine

class Pick(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    match_id:str=Field(min_length=1,max_length=200)
    source_key:str=Field(min_length=1,max_length=120)
    reason:str=Field(max_length=3000)
    score:float=Field(ge=0,le=1)

class Batch(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    candidate:str=Field(min_length=1,max_length=100)
    picks:list[Pick]=Field(max_length=200)
    @model_validator(mode='after')
    def unique(self):
        if len({p.match_id for p in self.picks})!=len(self.picks):raise ValueError('Unique host match IDs required')
        return self

def unique(items):return list(dict.fromkeys(items))

def review(e,batch:Batch,as_of):
    """Read-only policy gate for a supplied batch. Retain host ordering for sendable matches."""
    ranked=e.rank(batch.candidate,as_of)
    sources={s['key']:(r,s) for r in ranked['results'] for s in r['sources']}
    cfg=e.config(batch.candidate)['config']
    rules=e.feedback.state(batch.candidate)['rules']
    rows=[]; delivered=set()
    for position,p in enumerate(batch.picks,1):
        row={'match_id':p.match_id,'source_key':p.source_key,'host_position':position,'host_score':p.score,'original_reason':p.reason,'vacancy':None,'title':None,'evidence':[],'active_tracks':[],'feedback_advice':None}
        if p.source_key not in sources:
            rows.append(row|{'action':'verify','reason':'No registered source evidence; do not send as verified.','decision_details':['Unknown source identity']});continue
        r,s=sources[p.source_key];row.update(vacancy=r['vacancy'],title=s['title'])
        row['evidence']=[{'source':q['source'],'origin':q['origin'],'observed_at':q['observed_at'],'quotes':q['evidence']} for q in r['sources']]
        shared=set.intersection(*[{k for k,v in q['tracks'].items() if v['decision']=='pass'} for q in r['sources']]);row['active_tracks']=sorted(shared)
        details=list(r['reasons'])
        if r['state']=='eligible':
            if r['vacancy'] in delivered:
                action='suppress';reason='Same reviewed canonical vacancy already represented in this batch.'
            else:
                action='send';delivered.add(r['vacancy']);pieces=[]
                if 'remote' in shared:pieces.append('India remote policy satisfied')
                if 'onsite' in shared:pieces.append('Overseas onsite policy satisfied')
                f=s['facts'];pay=f['salary'];floor=cfg['floors'].get(f['role'])
                if pay['state']=='amount' and pay['currency']=='INR' and pay['period']=='month' and floor is not None:
                    amount=f"₹{pay['low']:,}" if pay['low']==pay['high'] else f"₹{pay['low']:,}–₹{pay['high']:,}"
                    pieces.append(f'Stated monthly stipend {amount} meets the approved ₹{floor:,} minimum')
                pieces.append('Application status is stated as open in reviewed evidence')
                reason='; '.join(pieces)+'. Other hiring requirements are not certified.'
        else:
            action={'verify':'verify','excluded':'exclude','suppressed':'suppress'}[r['state']]
            # Use only the relevant mode for explanation details when listing mode is explicit.
            for q in r['sources']:
                f=q['facts'] or {};mode='remote' if f.get('remote_india') is True and not f.get('onsite_country') else 'onsite' if f.get('remote_india') is False and f.get('onsite_country') else None
                branch=q['tracks'].get(mode) if mode else None
                if branch:details+=branch['conflicts']+branch['unknowns']
                elif not q['tracks']:details+=q['checks']
                else:details+=['No single active track established; inspect source evidence.']
                if q['evidence_guard'] and q['evidence_guard']['requires_review']:details.append('Current source contains unverified or contradictory evidence')
            reason='; '.join(unique(details))+'.'
        # Advisory only: host decides whether to use this bounded heuristic.
        if action=='send' and s['duties']:
            rule=rules.get(s['duties']['category'])
            if rule and rule['proposal']['action'] in ('prefer','deprioritize'):
                delta=0.15 if rule['proposal']['action']=='prefer' else -0.15
                row['feedback_advice']={'action':rule['proposal']['action'],'category':s['duties']['category'],'delta':delta,'rule_revision':rule['revision'],'quote':rule['proposal']['quote'],'suggested_score':round(max(0,min(1,p.score+delta)),6)}
        rows.append(row|{'action':action,'reason':reason,'decision_details':unique(details)})
    return {'scope':'Proposed integration; reviewed registry evidence only. No live employer or vendor verification. Host order preserved; optional heuristic soft-feedback advice is not applied automatically.', 'candidate':batch.candidate,'config_revision':ranked['config_revision'],'feedback_revision':ranked['feedback_revision'],'as_of':as_of.isoformat(),'counts':{a:sum(r['action']==a for r in rows) for a in ('send','verify','exclude','suppress')},'deliver':[r for r in rows if r['action']=='send'],'audit':rows}

router=APIRouter()
@router.post('/api/integration/review')
def review_batch(batch:Batch):
    try:return review(engine(),batch,datetime.now(timezone.utc))
    except ValueError as e:raise HTTPException(422,str(e)) from e
