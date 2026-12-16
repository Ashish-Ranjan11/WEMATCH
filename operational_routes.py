import os
from datetime import datetime, timezone
from pathlib import Path
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel,Field
from operational import Operational,Config,source_key
from temporal_engine import Snapshot
from lifecycle_engine import Duties,Listing
ROOT=Path(__file__).parent
router=APIRouter()
def engine():
    def db(env,name):return os.environ.get(env,str(ROOT/'data'/name))
    return Operational(db('WEMATCH_LIFECYCLE_DB','vacancy_lifecycle.sqlite3'),db('WEMATCH_FEEDBACK_DB','feedback.sqlite3'),db('WEMATCH_HISTORY_DB','listing_history.sqlite3'),db('WEMATCH_OPERATIONAL_DB','operational.sqlite3'))
class Setup(BaseModel):
    candidate:str=Field(min_length=1,max_length=100)
    revision:int=Field(ge=0)
    config:Config
    approved:bool=False
class Evidence(BaseModel):
    source_key:str
    snapshot:Snapshot
    duties:Duties
    approved:bool=False
@router.get('/operational')
def page():return FileResponse(ROOT/'static/operational.html')
@router.post('/api/operational/source-key')
def key(l:Listing):return {'source_key':source_key(l)}
@router.get('/api/operational/config/{candidate}')
def config(candidate:str):return engine().config(candidate)
@router.post('/api/operational/config')
def setup(r:Setup):
    try:return engine().save_config(r.candidate,r.revision,r.config,r.approved,provenance={"kind":"explicit_structured_config","submitted_config":r.config.model_dump()})
    except ValueError as e:raise HTTPException(422,str(e)) from e
@router.post('/api/operational/evidence')
def evidence(r:Evidence):
    try:return engine().approve_evidence(r.source_key,r.snapshot,r.duties,r.approved)
    except ValueError as e:raise HTTPException(422,str(e)) from e
@router.get('/api/operational/rank/{candidate}')
def rank(candidate:str):
    try:return engine().rank(candidate,datetime.now(timezone.utc))
    except ValueError as e:raise HTTPException(422,str(e)) from e

@router.get('/api/operational/monitor-events')
def monitor_events():
    from listing_monitor import events
    return events(engine())

@router.post('/api/operational/review-capture')
def review_capture(r:Evidence):
    try:return engine().approve_capture(r.source_key,r.snapshot,r.duties,r.approved)
    except ValueError as e:raise HTTPException(422,str(e)) from e

class PayRequest(BaseModel):
    candidate:str=Field(min_length=1,max_length=100)
    message:str=Field(min_length=1,max_length=3000)
class PayConfirm(PayRequest):
    revision:int=Field(ge=0)
    token:str=Field(min_length=64,max_length=64)
    approved:bool=False
@router.post('/api/operational/pay-preview')
def pay_preview(r:PayRequest):
    from pay_policy import preview
    try:return preview(engine(),r.candidate,r.message)
    except ValueError as e:raise HTTPException(422,str(e)) from e
@router.post('/api/operational/pay-confirm')
def pay_confirm(r:PayConfirm):
    from pay_policy import confirm
    try:return confirm(engine(),r.candidate,r.message,r.revision,r.token,r.approved)
    except ValueError as e:raise HTTPException(422,str(e)) from e
@router.get('/api/operational/config-history/{candidate}')
def config_history(candidate:str):return engine().config_history(candidate)
