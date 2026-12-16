"""Local reviewer workspace; intentionally not mounted by public_demo.py."""
from datetime import datetime, timezone
from pathlib import Path
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from operational_routes import engine
from operational import source_key
from lifecycle_engine import Listing, Duties, validate_duties
from temporal_engine import Snapshot, Facts
from grounded_facts import spans
from track_policy import FIELDS, parse_track_fact
from fact_control import extract
from inspection_engine import fingerprint
from operational_guard import check
from listing_monitor import events

router=APIRouter()
ROOT=Path(__file__).parent

def now():return datetime.now(timezone.utc)

@router.get('/workspace')
def page():return FileResponse(ROOT/'static/workspace.html')

@router.get('/api/workspace/{candidate}')
def state(candidate:str):
    e=engine(); cfg=e.config(candidate)
    if cfg['config'] is None:raise HTTPException(404,'Initialize a candidate configuration first.')
    ranking=e.rank(candidate,now()); identities=e.identity.evaluate(candidate)
    metadata={}
    for r in identities:metadata.setdefault(r['vacancy'],r)
    for r in ranking['results']:
        m=metadata[r['vacancy']]; r['employer']=m['listing']['employer'];r['location']=m['listing']['location'];r['lifecycle']={k:m[k] for k in ('state','revision','reason')};r['decision_history']=e.identity.events(candidate,r['vacancy'])
        for s in r['sources']:
            s['history']=e.history.history(s['key'])
            s['capture_reviewed']=s['duties'] is not None
    return {'candidate':candidate,'config':cfg,'config_history':e.config_history(candidate),'feedback':e.feedback.state(candidate),'ranking':ranking,'monitor_events':events(e),'scope':'Local single-user workspace; reviewed supplied sources only. No live job discovery.'}

class Intake(BaseModel):
    listing:Listing
    model:bool=False

class Commit(BaseModel):
    listing:Listing
    duties:Duties
    token:str
    approved:bool=False
    alias_target:str|None=None
    alias_reason:str=Field(default='',max_length=2000)


def facts_for(l):
    proposed,trace=extract(l.text)
    for field in FIELDS:
        pairs=[(parse_track_fact(field,p),p) for p in spans(l.text)]
        pairs=[(v,p) for v,p in pairs if v is not None]
        if pairs and len({v for v,_ in pairs})==1:
            proposed['facts'][field],proposed['evidence'][field]=pairs[0]
    return proposed,trace

def packet(l):
    proposed,trace=facts_for(l)
    return {'listing':l.model_dump(),'extraction':proposed,'trace':trace}

@router.post('/api/workspace/intake/preview')
def intake(r:Intake):
    l=r.listing; e=engine(); p=packet(l); d=None; error=None
    if r.model:
        try:
            from semantic_compact import duties
            d=duties(l)['proposal']
        except Exception as exc:error='Local model unavailable or invalid output: '+type(exc).__name__
    return {**p,'token':fingerprint(p),'duty_proposal':d,'model_error':error,'identity_candidates':e.identity.suggestions(l),'requires_review':True}

@router.post('/api/workspace/intake/commit')
def commit(r:Commit):
    e=engine();l=r.listing;p=packet(l)
    try:
        if not r.approved or r.token!=fingerprint(p):raise ValueError('Approve current preview before import')
        validate_duties(l,r.duties)
        key=source_key(l)
        if e.history.history(key):raise ValueError('Source already imported; use monitored capture/review for updates')
        snap=Snapshot(listing_id=key,title=l.title,source=l.source,origin=l.origin,text=l.text,observed_at=now().isoformat(),**p['extraction'])
        guard=check(snap,r.duties)
        # A reviewed alias must be selected explicitly; the store checks identity conflicts.
        reg=e.identity.register(l,target=r.alias_target,approved=bool(r.alias_target and r.approved),reason=r.alias_reason)
        e.approve_evidence(key,snap,r.duties,True)
        return {'vacancy':reg['vacancy'],'source_key':key,'evidence_guard':guard,'note':'Imported source; eligibility is evaluated separately.'}
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc

# Complete the capture -> review -> rerank loop in the existing workspace.
# This is a local reviewer interface, not a public multi-tenant endpoint.
import sqlite3
from listing_monitor import record, affected_candidates, digest

class CaptureRequest(BaseModel):
    source_key:str=Field(min_length=1,max_length=120)
    text:str=Field(min_length=1,max_length=30000)
    expected_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    expected_observed_at:str
    confirmed:bool=False

class ReviewRequest(BaseModel):
    source_key:str=Field(min_length=1,max_length=120)
    token:str=Field(pattern=r'^[0-9a-f]{64}$')
    duties:Duties
    approved:bool=False


def capture_status(e,key):
    l=e.registered(key)
    history=e.history.history(key)
    if not history:raise ValueError('Source has no captured text')
    latest=Snapshot.model_validate(history[-1]); stamp=datetime.fromisoformat(latest.observed_at).astimezone(timezone.utc).isoformat()
    with sqlite3.connect(e.reviews) as db:
        row=db.execute('SELECT stamp FROM reviews WHERE key=?',(key,)).fetchone()
    return l,history,latest,bool(row and row[0]==stamp)


def review_packet(e,key):
    l,history,latest,reviewed=capture_status(e,key)
    if reviewed:raise ValueError('Current capture already reviewed')
    # Parse the captured text, not the originally registered description.
    proposed,trace=facts_for(l.model_copy(update={'text':latest.text}))
    previous=e.reviewed_snapshot(Snapshot.model_validate(history[-2])) if len(history)>1 else None
    old=previous.facts.model_dump() if previous else Facts().model_dump()
    new=proposed['facts']
    diffs=[{'field':k,'previous':old.get(k),'proposed':new.get(k),'quote':proposed['evidence'].get(k)} for k in sorted(old.keys()|new.keys()) if old.get(k)!=new.get(k)]
    # A capture may be a portal-unavailability observation, not an employer statement.
    packet={'source_key':key,'capture':latest.model_dump(),'extraction':proposed,'previous':previous.model_dump() if previous else None,'differences':diffs,'trace':trace}
    return {**packet,'token':fingerprint(packet),'requires_review':True}


@router.get('/api/workspace/capture/{key}')
def capture_info(key:str):
    try:
        e=engine();l,h,s,reviewed=capture_status(e,key)
        return {'source_key':key,'title':l.title,'source':l.source,'origin':l.origin,'latest':s.model_dump(),'sha256':digest(s.text),'reviewed':reviewed,'observations':len(h)}
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc


@router.post('/api/workspace/capture')
def capture_update(r:CaptureRequest):
    try:
        e=engine();l,h,old,reviewed=capture_status(e,r.source_key)
        if not r.confirmed:raise ValueError('Confirm this is a new supplied observation of the same source')
        if digest(old.text)!=r.expected_sha256 or old.observed_at!=r.expected_observed_at:raise ValueError('Source changed after opening; refresh before capture')
        if old.text==r.text:raise ValueError('Unchanged text; no new observation recorded')
        stamp=now()
        impacted=affected_candidates(e,r.source_key,stamp)
        snap=Snapshot(listing_id=r.source_key,title=l.title,source=l.source,origin=l.origin,observed_at=stamp.isoformat(),text=r.text,facts=Facts(),evidence={})
        e.history.append(snap)
        return record(e,r.source_key,stamp.isoformat(),'review_required',{'retrieval':'manual_supplied','previous_sha256':digest(old.text),'sha256':digest(r.text),'previously_eligible_candidates':impacted,'note':'Reviewer supplied updated text. No external retrieval or independent verification occurred.'})
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc


@router.get('/api/workspace/review/{key}')
def review_preview(key:str):
    try:return review_packet(engine(),key)
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc


@router.post('/api/workspace/review')
def review_confirm(r:ReviewRequest):
    try:
        e=engine(); p=review_packet(e,r.source_key)
        if not r.approved or r.token!=p['token']:raise ValueError('Approve the current capture preview; refresh stale proposals')
        snap=Snapshot.model_validate({**p['capture'],**p['extraction']})
        result=e.approve_capture(r.source_key,snap,r.duties,True)
        return {**result,'evidence_guard':check(snap,r.duties)}
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc
