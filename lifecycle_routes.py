import os,json
from pathlib import Path
from fastapi import APIRouter,HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel,Field
from typing import Literal
from lifecycle_engine import Store,Listing,extract_duties
ROOT=Path(__file__).parent
router=APIRouter()
def store():return Store(os.environ.get('WEMATCH_LIFECYCLE_DB',str(ROOT/'data/vacancy_lifecycle.sqlite3')))
class Register(BaseModel):
    listing:Listing
    target:str|None=None
    approved:bool=False
    reason:str=Field(default='',max_length=2000)
class Change(BaseModel):
    candidate:str=Field(min_length=1,max_length=100)
    vacancy:str
    state:Literal['active','applied','rejected']
    reason:str=Field(min_length=1,max_length=2000)
    revision:int=Field(ge=0)
@router.get('/lifecycle-lab')
def page():return FileResponse(ROOT/'static/lifecycle.html')
@router.get('/api/lifecycle/fixtures')
def fixtures():return json.loads((ROOT/'data/lifecycle_cases.json').read_text())
@router.post('/api/lifecycle/suggest')
def suggest(l:Listing):return store().suggestions(l)
@router.post('/api/lifecycle/register')
def register(r:Register):
    try:return store().register(r.listing,r.target,r.approved,r.reason)
    except ValueError as e:raise HTTPException(422,str(e)) from e
@router.post('/api/lifecycle/state')
def state(r:Change):
    try:return store().set_state(r.candidate,r.vacancy,r.state,r.reason,r.revision)
    except ValueError as e:raise HTTPException(422,str(e)) from e
@router.get('/api/lifecycle/evaluate/{candidate}')
def evaluate(candidate:str):return store().evaluate(candidate)
@router.get('/api/lifecycle/history/{candidate}/{vacancy}')
def history(candidate:str,vacancy:str):return store().events(candidate,vacancy)
@router.post('/api/lifecycle/duties')
def duties(l:Listing):
    try:return extract_duties(l)
    except Exception as e:raise HTTPException(503,'Model unavailable or invalid evidence; no automatic classification.') from e
