import json
from pathlib import Path
from datetime import date
from typing import Literal
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from matcher import rank

ROOT=Path(__file__).parent
app=FastAPI(title='WEMATCH',version='0.1.0')
app.mount('/static', StaticFiles(directory=ROOT/'static'), name='static')
JOBS=json.loads((ROOT/'data/jobs.json').read_text())
class Profile(BaseModel):
    intent:str=Field(default='AI machine learning backend engineering',max_length=2000)
    skills:list[str]=Field(default_factory=list,max_length=100)
    remote_only:bool=True
    country:str='IN'
    paid_only:bool=True
    graduation_year:int|None=2028
    earliest_start:date|None=None
    excluded_domains:list[str]=Field(default_factory=list,max_length=100)

@app.get('/')
def home(): return FileResponse(ROOT/'static/conversation.html')
@app.get('/legacy')
def legacy(): return FileResponse(ROOT/'static/index.html')
@app.get('/api/jobs')
def jobs(): return JOBS
@app.post('/api/rank')
def ranking(profile:Profile):
    return {'dataset':'synthetic demonstration fixtures, not live vacancies','results':rank(profile.model_dump(mode='json'),JOBS)}

from typing import Any
from qa import audit_output, apply_updates
PUBLIC_JOBS=json.loads((ROOT/'data/public_jobs.json').read_text())
class Claim(BaseModel):
    field:str=Field(max_length=50)
    value:Any
class RankedItem(BaseModel):
    id:str=Field(max_length=120)
    claims:list[Claim]=Field(default_factory=list,max_length=20)
class AuditRequest(BaseModel):
    profile:Profile
    dataset:Literal['synthetic','public']='synthetic'
    output:list[RankedItem]=Field(max_length=100)
class PreferenceRequest(BaseModel):
    profile:Profile
    updates:list[dict[str,Any]]=Field(max_length=20)
@app.post('/api/audit')
def audit(req:AuditRequest):
    return audit_output(req.profile.model_dump(mode='json'),PUBLIC_JOBS if req.dataset=='public' else JOBS,[x.model_dump() for x in req.output])
@app.post('/api/preferences')
def preferences(req:PreferenceRequest):
    from fastapi import HTTPException
    from pydantic import ValidationError
    p=req.profile.model_dump(mode='json')
    try:
        for patch in req.updates:
            if set(patch)-set(Profile.model_fields):
                raise ValueError('Unknown preference field')
            p=Profile.model_validate(apply_updates(p,[patch])).model_dump(mode='json')
    except (ValueError,ValidationError) as e:
        raise HTTPException(status_code=422,detail='Invalid preference update') from e
    return {'profile':p,'results':rank(p,JOBS)}
@app.post('/api/public-rank')
def public_rank(profile:Profile):
    results=rank(profile.model_dump(mode='json'),PUBLIC_JOBS)
    source={j['id']:j for j in PUBLIC_JOBS}
    for r in results:
        r.update(source=source[r['id']]['source'],source_note=source[r['id']]['source_note'])
    return {'dataset':'Four manually structured public YC listings, accessed 2026-12-16; not a live feed','results':results}

# Independent, optional preference-memory evaluation workbench.
from memory_routes import make_router
app.include_router(make_router(Profile,JOBS))

# Conditional opportunity policy workbench
from policy_routes import router as policy_router
app.include_router(policy_router)

from inspection_routes import router as inspection_router
app.include_router(inspection_router)

from temporal_routes import router as temporal_router
app.include_router(temporal_router)

from lifecycle_routes import router as lifecycle_router
app.include_router(lifecycle_router)

from feedback_routes import router as feedback_router
app.include_router(feedback_router)

from unified import run_demo
@app.get('/demo')
def unified_page():return FileResponse(ROOT/'static/demo.html')
class DemoConfig(BaseModel):
    research_floor:int=Field(default=10000,ge=0,le=1000000)
    software_floor:int=Field(default=20000,ge=0,le=1000000)
@app.post('/api/demo/replay')
def unified_replay(config:DemoConfig):return run_demo(config.research_floor,config.software_floor)

from operational_routes import router as operational_router
app.include_router(operational_router)

from workspace_routes import router as workspace_router
app.include_router(workspace_router)

from conversation import router as conversation_router
app.include_router(conversation_router)

# Proposed host-agent integration boundary; local trusted development only.
from integration import router as integration_router
app.include_router(integration_router)

from goal_recovery import router as goal_router
app.include_router(goal_router)
