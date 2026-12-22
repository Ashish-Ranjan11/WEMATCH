"""Opt-in Greenhouse polling worker. Never interprets missing pages as closure.
New source text invalidates prior approval via an unreviewed ledger snapshot.
Run only against explicitly registered public sources. No host-agent scraping.
"""
import argparse, hashlib, html, json, re, sqlite3, time
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.request import Request, urlopen, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError
from operational_routes import engine
from operational import source_key
from temporal_engine import Snapshot, Facts
from pydantic import BaseModel, ConfigDict, Field

class Target(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    board: str=Field(pattern=r'^[a-zA-Z0-9_-]{1,100}$')
    job_id: int=Field(gt=0)
    key: str
    @property
    def url(self):return f'https://boards-api.greenhouse.io/v1/boards/{self.board}/jobs/{self.job_id}'

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

class Text(HTMLParser):
    def __init__(self):super().__init__(convert_charrefs=True);self.parts=[];self.skip=0
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style'):self.skip+=1
        if tag in ('p','li','br','div','h1','h2','h3','h4','tr'):self.parts.append('\n')
    def handle_endtag(self,tag):
        if tag in ('script','style'):self.skip=max(0,self.skip-1)
        if tag in ('p','li','div','tr'):self.parts.append('\n')
    def handle_data(self,data):
        if not self.skip:self.parts.append(data)

def render(payload, target):
    if payload.get('id')!=target.job_id or not isinstance(payload.get('content'),str) or not isinstance(payload.get('title'),str):raise ValueError('Unexpected job response')
    parser=Text();parser.feed(html.unescape(payload['content']));parser.close()
    body='\n'.join(' '.join(s.split()) for s in ''.join(parser.parts).splitlines() if s.strip())
    if not body:raise ValueError('Empty job content')
    location=payload.get('location') or {}; loc=location.get('name','') if isinstance(location,dict) else ''
    text=f"{payload['title']}\nLocation: {loc}\n{body}"
    if len(text)>30000:raise ValueError('Source too long for current schema; manual review')
    return text

def fetch(target):
    req=Request(target.url,headers={'Accept':'application/json','User-Agent':'WEMATCH-public-job-monitor/1.0'})
    try:
        with build_opener(NoRedirect()).open(req,timeout=15) as r:
            raw=r.read(2_000_001)
            if len(raw)>2_000_000:raise ValueError('Response too large')
            return ('retrieved',json.loads(raw))
    except HTTPError as e:
        if e.code in (404,410):return ('unavailable',None)
        raise

def digest(text):return hashlib.sha256(text.encode()).hexdigest()

def events(e):
    with sqlite3.connect(e.reviews) as db:
        db.execute('CREATE TABLE IF NOT EXISTS monitor_event(id INTEGER PRIMARY KEY, source_key TEXT, stamp TEXT, state TEXT, detail TEXT)')
        return [{'id':r[0],'key':r[1],'observed_at':r[2],'state':r[3],'detail':json.loads(r[4])} for r in db.execute('SELECT * FROM monitor_event ORDER BY id')]

def record(e,key,stamp,state,detail):
    events(e)
    with sqlite3.connect(e.reviews) as db:db.execute('INSERT INTO monitor_event(source_key,stamp,state,detail) VALUES(?,?,?,?)',(key,stamp,state,json.dumps(detail)))
    return {'key':key,'observed_at':stamp,'state':state,**detail}

def affected_candidates(e,key,now):
    # Local prototype: scan configured candidates; a production system would use an inverse recommendation index.
    with sqlite3.connect(e.reviews) as db:
        candidates=[r[0] for r in db.execute('SELECT DISTINCT candidate FROM config_event ORDER BY candidate')]
    out=[]
    for candidate in candidates:
        result=e.rank(candidate,now)
        if any(any(s['key']==key for s in r['sources']) for r in result['recommendations']):out.append(candidate)
    return out

def poll(e,target,fetcher=fetch,now=None):
    l=e.registered(target.key)
    if l.origin!='reviewed_source' or l.source!=target.url or l.portal!='greenhouse:'+target.board or l.external_id!=str(target.job_id):raise ValueError('Target must match a registered reviewed-source Greenhouse identity')
    now=now or datetime.now(timezone.utc)
    if now.tzinfo is None:raise ValueError('Timezone required')
    stamp=now.astimezone(timezone.utc).isoformat()
    old=e.history.history(target.key); latest=old[-1] if old else None
    if latest and datetime.fromisoformat(latest['observed_at'])>=now:raise ValueError('Poll timestamp must follow last observation')
    try:
        state,payload=fetcher(target)
        if state=='retrieved':text=render(payload,target)
        elif state=='unavailable':text='Monitor observation: public source unavailable (HTTP 404 or 410). Application status is unconfirmed.'
        else:raise ValueError('Unknown fetch status')
    except Exception as exc:
        return record(e,target.key,stamp,'fetch_error',{'error':type(exc).__name__,'note':'Prior evidence unchanged; freshness budget still applies.'})
    old_hash=digest(latest['text']) if latest else None; new_hash=digest(text)
    if old_hash==new_hash:return record(e,target.key,stamp,'unchanged',{'sha256':new_hash,'note':'Does not extend human approval or verified freshness.'})
    # Snapshot is deliberately unknown: external text has NOT been reviewed.
    snapshot=Snapshot(listing_id=target.key,title=l.title,source=l.source,origin=l.origin,observed_at=stamp,text=text,facts=Facts(),evidence={})
    impacted=affected_candidates(e,target.key,now)
    e.history.append(snapshot)
    # Explicit-clause extraction is a suggestion only, not an approved snapshot.
    from fact_control import extract
    proposal,trace=extract(text) if state=='retrieved' else ({'facts':Facts().model_dump(),'evidence':{}},{})
    if state=='retrieved':
        from track_policy import FIELDS, parse_track_fact
        from grounded_facts import spans
        for field in FIELDS:
            matches=[(parse_track_fact(field,part),part) for part in spans(text)]
            matches=[(v,q) for v,q in matches if v is not None]
            if matches and len({v for v,q in matches})==1:
                proposal['facts'][field],proposal['evidence'][field]=matches[0]
    previous=e.reviewed_snapshot(Snapshot.model_validate(latest)).facts.model_dump() if latest else Facts().model_dump()
    differences=[{'field':k,'previous':previous.get(k),'proposed':proposal['facts'].get(k),'quote':proposal['evidence'].get(k)} for k in sorted(previous.keys() | proposal['facts'].keys()) if previous.get(k)!=proposal['facts'].get(k)]
    return record(e,target.key,stamp,'review_required',{'retrieval':state,'previous_sha256':old_hash,'sha256':new_hash,'previously_eligible_candidates':impacted,'proposed_differences':differences,'note':'New unreviewed snapshot invalidates prior approval. Proposed differences require human review; unknown does not establish an employer change.'})

def main():
    p=argparse.ArgumentParser();p.add_argument('--targets',help='JSON list of explicitly registered Target objects');p.add_argument('--interval',type=int,default=0,help='Seconds between polls; 0 runs once');p.add_argument('--events',action='store_true');a=p.parse_args();e=engine()
    if a.events:print(json.dumps(events(e),indent=2));return
    if not a.targets:p.error('--targets required')
    if a.interval and a.interval<300:p.error('Minimum repeat interval is 300 seconds')
    with open(a.targets) as f: targets=[Target.model_validate(t) for t in json.load(f)]
    if not 1<=len(targets)<=50:p.error('Configure 1–50 targets per worker')
    if len({t.key for t in targets})!=len(targets):p.error('Duplicate targets')
    while True:
        for t in targets:
            try:print(json.dumps(poll(e,t)),flush=True)
            except ValueError as exc:print(json.dumps({'key':t.key,'error':str(exc)}),flush=True)
            if len(targets)>1:time.sleep(1)
        if not a.interval:break
        time.sleep(a.interval)
if __name__=='__main__':main()
