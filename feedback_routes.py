import os
from pathlib import Path
from fastapi import APIRouter,HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel,Field
from feedback_engine import FeedbackStore,Proposal,RankedInput,preview,extract_feedback,rerank,compare_sources
from temporal_engine import Snapshot
ROOT=Path(__file__).parent
router=APIRouter()
def store():return FeedbackStore(os.environ.get('WEMATCH_FEEDBACK_DB',str(ROOT/'data/feedback.sqlite3')))
class Request(BaseModel):
    candidate:str=Field(min_length=1,max_length=100)
    revision:int=Field(ge=0)
    message:str=Field(min_length=1,max_length=15000)
    proposal:Proposal|None=None
class Confirm(Request):
    proposal:Proposal
    token:str
    approved:bool=False
class Ranking(BaseModel):
    candidate:str
    items:list[RankedInput]=Field(max_length=200)
class Sources(BaseModel):
    a:Snapshot
    b:Snapshot
    confirmed_same_vacancy:bool=False
@router.get('/feedback-lab')
def page():return FileResponse(ROOT/'static/feedback.html')
@router.get('/api/feedback/{candidate}')
def state(candidate:str):return store().state(candidate)
@router.post('/api/feedback/preview')
def propose(r:Request):
    s=store().state(r.candidate)
    if s['revision']!=r.revision:raise HTTPException(409,'Stale revision')
    try:p=r.proposal or extract_feedback(r.message,s['rules'])
    except Exception as e:raise HTTPException(503,'LLM unavailable or invalid output; no rule saved') from e
    try:return preview(r.candidate,r.revision,r.message,p)
    except ValueError as e:raise HTTPException(422,str(e)) from e
@router.post('/api/feedback/confirm')
def confirm(r:Confirm):
    try:return store().confirm(r.candidate,r.revision,r.message,r.proposal,r.token,r.approved)
    except ValueError as e:raise HTTPException(422,str(e)) from e
@router.post('/api/feedback/rerank')
def rank(r:Ranking):
    try:return rerank(r.items,store().state(r.candidate)['rules'])
    except ValueError as e:raise HTTPException(422,str(e)) from e
@router.post('/api/feedback/sources')
def sources(r:Sources):
    try:return compare_sources(r.a,r.b,r.confirmed_same_vacancy)
    except ValueError as e:raise HTTPException(422,str(e)) from e
