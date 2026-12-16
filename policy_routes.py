import json
from pathlib import Path
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from policy_engine import Policy, Job, evaluate_all
ROOT=Path(__file__).parent
router=APIRouter()
class Request(BaseModel):
    policy: Policy
    jobs: list[Job] = Field(max_length=500)
@router.get('/policy-lab')
def lab(): return FileResponse(ROOT/'static/policy.html')
@router.get('/api/policy/fixtures')
def fixtures(): return json.loads((ROOT/'data/policy_cases.json').read_text())
@router.post('/api/policy/evaluate')
def run(req:Request):
    try: return evaluate_all(req.policy,req.jobs)
    except ValueError as e: raise HTTPException(422,str(e)) from e
