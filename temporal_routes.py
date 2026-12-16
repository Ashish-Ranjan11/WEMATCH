import os,json
from pathlib import Path
from fastapi import APIRouter,HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel,Field
from temporal_engine import Snapshot,Floors,Ledger,compare,decision,extract
ROOT=Path(__file__).parent
router=APIRouter()
def ledger(): return Ledger(os.environ.get('WEMATCH_HISTORY_DB',str(ROOT/'data/listing_history.sqlite3')))
class Save(BaseModel):
    snapshot:Snapshot
    approved:bool=False
class Evaluate(BaseModel):
    snapshot:Snapshot
    floors:Floors=Field(default_factory=Floors)
    as_of:str='2026-12-16'
class Diff(BaseModel):
    old:Snapshot
    new:Snapshot
    floors:Floors=Field(default_factory=Floors)
    as_of:str='2026-12-16'
class Extract(BaseModel):
    text:str=Field(min_length=1,max_length=30000)
@router.get('/timeline-lab')
def page(): return FileResponse(ROOT/'static/timeline.html')
@router.get('/api/timeline/fixtures')
def fixtures(): return json.loads((ROOT/'data/timeline_cases.json').read_text())
@router.post('/api/timeline/extract')
def extraction(r:Extract):
    try:return {'proposal':extract(r.text).model_dump(),'requires_review':True}
    except Exception as e:raise HTTPException(503,'Ollama unavailable or returned invalid structured output; no fallback.') from e
@router.post('/api/timeline/save')
def save(r:Save):
    if not r.approved:raise HTTPException(422,'Human approval required')
    try:return ledger().append(r.snapshot)
    except ValueError as e:raise HTTPException(422,str(e)) from e
@router.get('/api/timeline/history/{listing_id}')
def history(listing_id:str):return ledger().history(listing_id)
@router.post('/api/timeline/evaluate')
def evaluate(r:Evaluate):
    try:return decision(r.snapshot.facts,r.floors,r.as_of)
    except ValueError as e:raise HTTPException(422,str(e)) from e
@router.post('/api/timeline/diff')
def diff(r:Diff):
    try:return compare(r.old,r.new,r.floors,r.as_of)
    except ValueError as e:raise HTTPException(422,str(e)) from e
