"""Conversation orchestration over the existing operational engine. Local single-user only."""
import json, sqlite3, re, uuid
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from operational_routes import engine
from workspace_routes import state as workspace_state
import pay_policy
from feedback_engine import Proposal, preview as feedback_preview, extract_feedback

router=APIRouter(); ROOT=Path(__file__).parent; LOCK=RLock(); CANDIDATE='demo'

def db_for(e):
    db=sqlite3.connect(e.reviews)
    db.execute('CREATE TABLE IF NOT EXISTS conversation_event(id INTEGER PRIMARY KEY AUTOINCREMENT, candidate TEXT, stamp TEXT, speaker TEXT, text TEXT, proposal_id TEXT)')
    db.execute('CREATE TABLE IF NOT EXISTS conversation_proposal(id TEXT PRIMARY KEY, candidate TEXT, kind TEXT, payload TEXT, status TEXT)')
    return db

def log(e,speaker,text,proposal_id=None):
    with db_for(e) as db:db.execute('INSERT INTO conversation_event(candidate,stamp,speaker,text,proposal_id) VALUES(?,?,?,?,?)',(CANDIDATE,datetime.now(timezone.utc).isoformat(),speaker,text,proposal_id))

def snapshot(e):
    with db_for(e) as db:
        messages=[dict(id=i,stamp=s,speaker=a,text=t,proposal_id=p) for i,s,a,t,p in db.execute('SELECT id,stamp,speaker,text,proposal_id FROM conversation_event WHERE candidate=? ORDER BY id DESC LIMIT 150',(CANDIDATE,)).fetchall()[::-1]]
        pending=[dict(id=i,kind=k,payload=json.loads(p)) for i,k,p in db.execute("SELECT id,kind,payload FROM conversation_proposal WHERE candidate=? AND status='pending'",(CANDIDATE,))]
    return {'messages':messages,'pending':pending,**workspace_state(CANDIDATE)}

def propose(e,kind,payload,text):
    id=uuid.uuid4().hex
    with db_for(e) as db:
        db.execute("UPDATE conversation_proposal SET status='superseded' WHERE candidate=? AND status='pending'",(CANDIDATE,))
        db.execute('INSERT INTO conversation_proposal VALUES(?,?,?,?,?)',(id,CANDIDATE,kind,json.dumps(payload),'pending'))
    log(e,'assistant',text,id)

def differences(before,after):
    old={r['vacancy']:r for r in before['results']}
    return [dict(title=r['title'],before=old[r['vacancy']]['state'],after=r['state']) for r in after['results'] if r['vacancy'] in old and old[r['vacancy']]['state']!=r['state']]

def approved_summary(changes):
    if not changes:return 'Saved. No current opportunity changed eligibility.'
    return 'Saved. '+ ' '.join(f"{x['title']}: {x['before']} → {x['after']}." for x in changes)

class Message(BaseModel):
    message:str=Field(min_length=1,max_length=3000)
class Approval(BaseModel):
    id:str=Field(pattern=r'^[0-9a-f]{32}$')
    approved:bool

@router.get('/conversation')
def page():return FileResponse(ROOT/'static/conversation.html')
@router.get('/api/conversation')
def get():return snapshot(engine())
@router.post('/api/conversation/message')
def message(req:Message):
    with LOCK:
        e=engine(); m=req.message.strip(); norm=m.lower().rstrip('.!?').strip()
        if not m:raise HTTPException(422,'Enter a message')
        log(e,'user',m)
        # Read-only requests never pass through a preference-mutating model.
        if norm in {'show my opportunities','show my recommendations','show my preferences','what changed','what changed since yesterday','show my history','find internships','show jobs'}:
            if 'changed' in norm or 'history' in norm:
                from listing_monitor import events
                ev=events(e); log(e,'assistant',f'There are {len(ev)} recorded source events. See Intelligence for captured changes. I have not fetched new external listings in this request.')
            elif 'preferences' in norm:log(e,'assistant','Your approved preferences are displayed in Intelligence, with the original messages and revisions.')
            else:
                r=e.rank(CANDIDATE,datetime.now(timezone.utc)); n=sum(x['state']=='eligible' for x in r['results']);log(e,'assistant',f'{n} opportunities pass the current reviewed policy. Other listings are kept for verification or excluded. This is a local registry, not a live job search.')
        else:
            p=pay_policy.preview(e,CANDIDATE,m)
            if p['edits']:
                desc='; '.join(f"{x['field'].replace('_',' ')}: ₹{x['value']:,}/month" for x in p['edits'])
                propose(e,'pay',p,'I can save these separate minimums: '+desc+'. Approve to apply them to future recommendations.')
            elif re.fullmatch(r'(?:set |change )?(?:my )?(?:salary|stipend|pay).*',norm) or re.search(r'₹|\binr\b|\bstipend\b|\bsalary\b',norm):
                log(e,'assistant','I could not safely interpret the entire compensation request. Try “Set software engineering minimum pay to ₹20,000 per month.” No change was made.')
            else:
                s=e.feedback.state(CANDIDATE)
                # Narrow, explicit command is usable without a model; anything broader requires a proposal.
                if norm in {'never recommend sales internships','exclude sales internships','never recommend sales jobs','exclude sales jobs'}:
                    proposal=Proposal(category='nontechnical_sales_marketing',action='exclude',quote=m,reason='Explicit role-level sales exclusion; not a company ban')
                else:
                    try:proposal=extract_feedback(m,s['rules'])
                    except Exception:
                        log(e,'assistant','I could not interpret this safely with the local model. No preference was changed. Try an explicit salary or sales-exclusion command, or start Ollama for broader feedback.');return snapshot(e)
                if proposal.action=='clarify':log(e,'assistant','This request needs clarification before it can become a saved rule. No preference was changed.')
                else:
                    try:p=feedback_preview(CANDIDATE,s['revision'],m,proposal)
                    except ValueError:
                        log(e,'assistant','The proposed rule lacks valid source evidence. No preference was changed.');return snapshot(e)
                    propose(e,'feedback',p,f"Proposed rule: {proposal.action} {proposal.category.replace('_',' ')}. {proposal.reason}. Review before saving.")
        return snapshot(e)

@router.post('/api/conversation/approve')
def approve(req:Approval):
    with LOCK:
        e=engine()
        with db_for(e) as db:row=db.execute('SELECT kind,payload,status FROM conversation_proposal WHERE id=? AND candidate=?',(req.id,CANDIDATE)).fetchone()
        if not row or row[2]!='pending':raise HTTPException(409,'Proposal no longer pending')
        kind,p,_=row;p=json.loads(p)
        if req.approved:
            before=e.rank(CANDIDATE,datetime.now(timezone.utc))
            try:
                if kind=='pay':pay_policy.confirm(e,CANDIDATE,p['message'],p['revision'],p['token'],True)
                else:e.feedback.confirm(CANDIDATE,p['revision'],p['message'],Proposal.model_validate(p['proposal']),p['token'],True)
            except ValueError as ex:raise HTTPException(409,str(ex)) from ex
            after=e.rank(CANDIDATE,datetime.now(timezone.utc));changes=differences(before,after)
            log(e,'assistant',approved_summary(changes))
        else:log(e,'assistant','Proposal dismissed. No preference was changed.')
        with db_for(e) as db:db.execute('UPDATE conversation_proposal SET status=? WHERE id=?',('approved' if req.approved else 'dismissed',req.id))
        return snapshot(e)
