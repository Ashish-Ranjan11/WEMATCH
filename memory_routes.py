import json
from pathlib import Path
from typing import Literal
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from memory_agent import Event, Proposal, compare, replay, revision, validate_proposal, ollama_propose

ROOT=Path(__file__).parent
CASES=json.loads((ROOT/'data/memory_cases.json').read_text())
FIXTURES={c['message']:c['proposal'] for c in CASES['cases']}

def make_router(Profile,jobs):
    router=APIRouter()
    class State(BaseModel):
        initial: Profile
        events:list[Event]=Field(default_factory=list,max_length=100)
    class ProposeRequest(State):
        message:str=Field(min_length=1,max_length=2000)
        provider:Literal['fixture','ollama']='fixture'
    class ConfirmRequest(State):
        base_revision:str
        event:Event
    def payload(req):
        return req.initial.model_dump(mode='json')
    @router.get('/memory-lab')
    def home(): return FileResponse(ROOT/'static/memory.html')
    @router.get('/api/memory/cases')
    def cases(): return CASES
    @router.post('/api/memory/state')
    def state(req:State):
        try: return compare(payload(req),req.events,jobs)
        except ValueError as e: raise HTTPException(422,str(e)) from e
    @router.post('/api/memory/propose')
    def propose(req:ProposeRequest):
        initial=payload(req)
        try:
            profile=replay(initial,req.events)
            if req.provider=='fixture':
                p=Proposal.model_validate(FIXTURES.get(req.message,{'edits':[],'clarification':'No scripted response. Choose a demo turn or enable local Ollama.'}))
                validate_proposal(req.message,p)
            else: p=ollama_propose(req.message,profile)
        except ValueError as e: raise HTTPException(422,'Invalid proposal: '+str(e)) from e
        except (OSError,KeyError) as e: raise HTTPException(503,'Local model unavailable or response invalid; no changes applied.') from e
        return {'proposal':p.model_dump(),'base_revision':revision(initial,req.events),'origin':req.provider}
    @router.post('/api/memory/confirm')
    def confirm(req:ConfirmRequest):
        initial=payload(req)
        if req.base_revision!=revision(initial,req.events): raise HTTPException(409,'Stale proposal; regenerate using current memory.')
        if len(req.events)>=100: raise HTTPException(422,'Event limit reached')
        try:
            events=[*req.events,req.event]
            result=compare(initial,events,jobs)
            Profile.model_validate(result['profile'])
        except ValueError as e: raise HTTPException(422,str(e)) from e
        return {**result,'events':[e.model_dump() for e in events]}
    return router
