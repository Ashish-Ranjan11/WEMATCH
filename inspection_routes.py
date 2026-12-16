import json
from pathlib import Path
from typing import Literal
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from policy_engine import Policy,Job
from inspection_engine import PolicyProposal,ClaimProposal,preview_policy,confirm_policy,audit_claims,llm_compile,llm_claims
ROOT=Path(__file__).parent
router=APIRouter()
class CompileRequest(BaseModel):
    policy:Policy
    message:str=Field(min_length=1,max_length=5000)
    provider:Literal['ollama','fixture']='fixture'
    proposal:PolicyProposal|None=None
class ConfirmRequest(BaseModel):
    policy:Policy
    message:str=Field(min_length=1,max_length=5000)
    proposal:PolicyProposal
    revision:str
    approved:bool=False
class AuditRequest(BaseModel):
    policy:Policy
    job:Job
    active_track:Literal['remote','onsite']
    explanation:str=Field(min_length=1,max_length=6000)
    provider:Literal['ollama','fixture']='fixture'
    proposal:ClaimProposal|None=None
@router.get('/inspection-lab')
def page(): return FileResponse(ROOT/'static/inspection.html')
@router.get('/api/inspection/fixtures')
def fixtures():
    result=json.loads((ROOT/'data/inspection_cases.json').read_text())
    result['jobs']=json.loads((ROOT/'data/policy_cases.json').read_text())['observed']
    return result
@router.post('/api/inspection/compile')
def compile_(r:CompileRequest):
    try:
        p=llm_compile(r.policy,r.message) if r.provider=='ollama' else r.proposal
        if p is None: raise ValueError('Fixture proposal required')
        return {**preview_policy(r.policy,r.message,p),'provider':r.provider}
    except ValueError as e: raise HTTPException(422,str(e)) from e
    except Exception as e: raise HTTPException(503,'Local model unavailable or invalid response. Check Ollama; no fixture fallback.') from e
@router.post('/api/inspection/confirm')
def confirm(r:ConfirmRequest):
    try: return {'policy':confirm_policy(r.policy,r.message,r.proposal,r.revision,r.approved)}
    except ValueError as e: raise HTTPException(422,str(e)) from e
@router.post('/api/inspection/audit')
def audit(r:AuditRequest):
    try:
        p=llm_claims(r.explanation,r.job,r.active_track) if r.provider=='ollama' else r.proposal
        if p is None: raise ValueError('Fixture proposal required')
        return {**audit_claims(r.policy,r.job,r.active_track,r.explanation,p),'provider':r.provider,'extraction':p.model_dump()}
    except ValueError as e: raise HTTPException(422,str(e)) from e
    except Exception as e: raise HTTPException(503,'Local model unavailable or invalid response. No fixture fallback.') from e
