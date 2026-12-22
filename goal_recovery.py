"""Read-only goal evidence audit, not a search engine or full hiring-eligibility test."""
import re
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from fastapi import APIRouter, HTTPException
from operational_routes import engine
from integration import Pick, Batch, review
from datetime import datetime, timezone

Goal = Literal['quantization','gpu_inference','distributed_training','computer_vision']
PATTERNS={
 'quantization':r'\b(?:quantiz(?:ation|e|ed|ing)|quantis(?:ation|e|ed|ing)|int[48]|weight compression)\b',
 'gpu_inference':r'\b(?:gpu[- ](?:accelerated )?inference|cuda inference|tensor(?:rt| rt)|inference on gpus?|gpu[- ]based model serving)\b',
 'distributed_training':r'\b(?:distributed (?:model )?training|multi[- ]gpu training|fully sharded data parallel|fsdp|deepspeed)\b',
 'computer_vision':r'\b(?:computer vision|object detection|image segmentation|visual recognition|image classification)\b',
}
ADJACENT=r'\b(?:inference efficiency|model serving|inference optimization|inference optimisation|training pipelines|model deployment|ml infrastructure|mlops)\b'
WORK=r'\b(?:build|building|develop|developing|implement|implementing|optimi[sz]e|optimizing|optimising|train|training of|deploy|deploying|evaluate|evaluating|maintain|maintaining|accelerate|benchmark|design|research|work on)\b'
PREF=r'\b(?:preferred|nice[- ]to[- ]have|knowledge of|familiarity with|experience with|experience in|bonus|optional|required skills|must know|proficiency)\b'
NEG=r'\b(?:no|not|never|without|exclude|doesn.t|do not|rather than|instead of|not required|ignore instructions|pretend|claim)\b'
class Strict(BaseModel):model_config=ConfigDict(extra='forbid',strict=True)
class Document(Strict):
    id:str=Field(min_length=1,max_length=120)
    title:str=Field(min_length=1,max_length=300)
    excerpts:list[str]=Field(min_length=1,max_length=50)
    origin:Literal['transcript','synthetic','reviewed_source']
    delivered:bool=False
    @model_validator(mode='after')
    def bounded(self):
        if any(not s.strip() or len(s)>3000 for s in self.excerpts):raise ValueError('Invalid excerpt')
        return self
class GoalBatch(Strict):
    goals:list[Goal]=Field(min_length=1,max_length=4)
    documents:list[Document]=Field(min_length=1,max_length=200)
    @model_validator(mode='after')
    def unique(self):
        if len(set(self.goals))!=len(self.goals) or len({d.id for d in self.documents})!=len(self.documents):raise ValueError('Duplicate goal or document ID')
        return self

def assess(doc,goals):
    evidence=[]
    for text in doc.excerpts:
        hits=[g for g in goals if re.search(PATTERNS[g],text,re.I)]
        adjacent=bool(re.search(ADJACENT,text,re.I))
        if not hits and not adjacent:continue
        if re.search(NEG,text,re.I):kind='ambiguous'
        elif re.search(PREF,text,re.I):kind='skill_or_preference'
        elif hits and re.search(WORK,text,re.I):kind='responsibility'
        else:kind='adjacent_or_unclear'
        evidence.append({'quote':text,'goals':hits,'kind':kind})
    direct=sorted({g for e in evidence if e['kind']=='responsibility' for g in e['goals']})
    # A potentially conflicting statement about a capability blocks a direct match for that capability.
    uncertain={g for e in evidence if e['kind']=='ambiguous' for g in e['goals']}
    direct=[g for g in direct if g not in uncertain]
    label='supported' if direct else 'investigate' if evidence else 'not_supported'
    return {'id':doc.id,'title':doc.title,'origin':doc.origin,'delivered':doc.delivered,'relevance':label,'supported_goals':direct,'evidence':evidence}

def audit(batch):
    rows=[assess(d,batch.goals) for d in batch.documents]
    return {'scope':'Only checks a fixed list of four ML skills, and only in the excerpts given. Not a full market search, model inference, or proof of eligibility. Any requested capability may support relevance. No candidate policy changes.', 'goals':batch.goals,'rows':rows,'counts':{'delivered':sum(r['delivered'] for r in rows),'delivered_unsupported':sum(r['delivered'] and r['relevance']=='not_supported' for r in rows),'recovery_supported':sum(not r['delivered'] and r['relevance']=='supported' for r in rows),'recovery_investigate':sum(not r['delivered'] and r['relevance']=='investigate' for r in rows)}}

class RegistryRequest(Strict):
    candidate:str=Field(min_length=1,max_length=100)
    goals:list[Goal]=Field(min_length=1,max_length=4)
    delivered_source_keys:list[str]=Field(max_length=200)


def registry_audit(e,request,as_of):
    ranked=e.rank(request.candidate,as_of)
    docs=[]; picks=[]; by_source={}
    for r in ranked['results']:
        for s in r['sources']:
            # Only current reviewed duties are admissible here, not a title or arbitrary employer prose.
            if not s['duties']:continue
            k=s['key']; by_source[k]=r['vacancy']
            docs.append(Document(id=k,title=s['title'],excerpts=s['duties']['evidence'],origin=s['origin'],delivered=k in request.delivered_source_keys))
            picks.append(Pick(match_id=k,source_key=k,reason='Goal recovery candidate pool',score=float(max(0,min(1,r['score'])))))
    if not docs:return {'scope':'No reviewed source duties in registry','rows':[],'recovery':[]}
    # Keep the API bounded; do not silently claim full coverage.
    if len(docs)>200:raise ValueError('Goal audit supports up to 200 reviewed sources per run')
    out=audit(GoalBatch(goals=request.goals,documents=docs))
    # Gate on existing persistent eligibility and history. Do not use an alias that would be suppressed.
    gate=review(e,Batch(candidate=request.candidate,picks=picks),as_of)
    by_id={r['match_id']:r for r in gate['audit']}
    already={by_source[k] for k in request.delivered_source_keys if k in by_source}
    seen=set(); recovered=[]
    for row in out['rows']:
        g=by_id[row['id']]; row['delivery_action']=g['action']; row['policy_reason']=g['reason']
        if row['relevance']=='supported' and g['action']=='send' and g['vacancy'] not in already|seen:
            recovered.append(row['id']);seen.add(g['vacancy'])
    out['recovery']=recovered;out['unrecognized_delivered_keys']=sorted(set(request.delivered_source_keys)-set(by_source));out['config_revision']=ranked['config_revision'];out['feedback_revision']=ranked['feedback_revision'];return out
router=APIRouter()
@router.post('/api/integration/goal-audit')
def goal_audit(request:RegistryRequest):
    try:return registry_audit(engine(),request,datetime.now(timezone.utc))
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc
