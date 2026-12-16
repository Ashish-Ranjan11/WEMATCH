"""Registry-backed remote recommendation path. Local reviewed evidence only."""
import hashlib, json, sqlite3
from datetime import datetime, timezone, timedelta, date
from pathlib import Path
from pydantic import BaseModel, ConfigDict, Field, model_validator
from lifecycle_engine import Listing, Duties, Store, norm, validate_duties
from feedback_engine import FeedbackStore, RankedInput, rerank
from temporal_engine import Ledger, Snapshot, Floors, decision
from matcher import cosine
from operational_guard import check as check_evidence
from track_policy import OnsitePolicy, branch_decisions, select

class Config(BaseModel):
    model_config=ConfigDict(extra='forbid')
    intent: str=Field(min_length=1,max_length=2000)
    floors: Floors=Field(default_factory=Floors)
    max_age_days: int=Field(default=7,ge=1,le=90)
    remote_enabled: bool=True
    remote_start_by: str | None=None
    onsite: OnsitePolicy | None=None
    @model_validator(mode="after")
    def at_least_one(self):
        if not self.remote_enabled and self.onsite is None:raise ValueError("Enable at least one track")
        if self.remote_start_by is not None:
            if date.fromisoformat(self.remote_start_by).isoformat()!=self.remote_start_by:raise ValueError("Use ISO date for remote start limit")
        return self


def source_key(l):
    return 'source-'+hashlib.sha256(json.dumps([norm(l.portal),l.external_id],ensure_ascii=False).encode()).hexdigest()

class Operational:
    def __init__(self, identity, feedback, history, reviews):
        self.identity=Store(identity); self.feedback=FeedbackStore(feedback); self.history=Ledger(history); self.reviews=str(reviews)
        with sqlite3.connect(self.reviews) as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS reviews(key TEXT PRIMARY KEY, payload TEXT NOT NULL, stamp TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS config_event(candidate TEXT, revision INTEGER, payload TEXT NOT NULL, stamp TEXT NOT NULL, PRIMARY KEY(candidate,revision));
            CREATE TABLE IF NOT EXISTS config_provenance(candidate TEXT, revision INTEGER, payload TEXT NOT NULL, PRIMARY KEY(candidate,revision));
            CREATE TABLE IF NOT EXISTS capture_review(key TEXT, stamp TEXT, payload TEXT NOT NULL, reviewed_at TEXT NOT NULL, PRIMARY KEY(key,stamp));''')
    def registered(self,key):
        for row in self.identity.list():
            l=Listing.model_validate(row['listing'])
            if source_key(l)==key:return l
        raise ValueError('Unknown registered source')
    def approve_evidence(self,key,snapshot,duties,approved):
        if not approved:raise ValueError('Review required')
        l=self.registered(key)
        if snapshot.listing_id!=key or snapshot.origin!=l.origin or snapshot.source!=l.source:raise ValueError('Snapshot identity/provenance mismatch')
        # Classify the current captured text, not the original registration text.
        validate_duties(l.model_copy(update={'text':snapshot.text}),duties)
        self.history.append(snapshot)
        stamp=datetime.fromisoformat(snapshot.observed_at).astimezone(timezone.utc).isoformat()
        with sqlite3.connect(self.reviews) as db:
            db.execute('INSERT INTO reviews VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET payload=excluded.payload,stamp=excluded.stamp',(key,duties.model_dump_json(),stamp))
        return {'source_key':key,'observed_at':stamp}
    def reviewed_snapshot(self,s):
        stamp=datetime.fromisoformat(s.observed_at).astimezone(timezone.utc).isoformat()
        with sqlite3.connect(self.reviews) as db:
            row=db.execute('SELECT payload FROM capture_review WHERE key=? AND stamp=?',(s.listing_id,stamp)).fetchone()
        return Snapshot.model_validate_json(row[0]) if row else s
    def approve_capture(self,key,snapshot,duties,approved):
        """Review a captured source without fabricating a new observation time."""
        if not approved:raise ValueError('Review required')
        l=self.registered(key); history=self.history.history(key)
        if not history:raise ValueError('No captured snapshot')
        original=Snapshot.model_validate(history[-1]); stamp=datetime.fromisoformat(original.observed_at).astimezone(timezone.utc).isoformat()
        if any(getattr(original,f)!=getattr(snapshot,f) for f in ('listing_id','source','origin','text','title')) or datetime.fromisoformat(snapshot.observed_at)!=datetime.fromisoformat(original.observed_at):raise ValueError('Review must match latest captured source and time')
        validate_duties(l.model_copy(update={'text':snapshot.text}),duties)
        with sqlite3.connect(self.reviews) as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT 1 FROM capture_review WHERE key=? AND stamp=?',(key,stamp)).fetchone():raise ValueError('Capture already reviewed; new observation required for revision')
            db.execute('INSERT INTO capture_review VALUES(?,?,?,?)',(key,stamp,snapshot.model_dump_json(),datetime.now(timezone.utc).isoformat()))
            db.execute('INSERT INTO reviews VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET payload=excluded.payload,stamp=excluded.stamp',(key,duties.model_dump_json(),stamp))
        return {'source_key':key,'observed_at':stamp,'reviewed':True}
    def config(self,candidate):
        with sqlite3.connect(self.reviews) as db:
            r=db.execute('SELECT revision,payload,stamp FROM config_event WHERE candidate=? ORDER BY revision DESC LIMIT 1',(candidate,)).fetchone()
        return {'revision':r[0],'config':json.loads(r[1]),'recorded_at':r[2]} if r else {'revision':0,'config':None}
    def save_config(self,candidate,revision,config,approved,provenance=None):
        if not approved or not candidate.strip():raise ValueError('Explicit approval and candidate required')
        with sqlite3.connect(self.reviews) as db:
            db.execute('BEGIN IMMEDIATE')
            rev=db.execute('SELECT COALESCE(MAX(revision),0) FROM config_event WHERE candidate=?',(candidate,)).fetchone()[0]
            if rev!=revision:raise ValueError('Stale config revision')
            db.execute('INSERT INTO config_event VALUES(?,?,?,?)',(candidate,rev+1,config.model_dump_json(),datetime.now(timezone.utc).isoformat()))
            if provenance is not None: db.execute('INSERT INTO config_provenance VALUES(?,?,?)',(candidate,rev+1,json.dumps(provenance,ensure_ascii=False)))
        return self.config(candidate)
    def config_history(self,candidate):
        with sqlite3.connect(self.reviews) as db:
            rows=db.execute('SELECT e.revision,e.stamp,e.payload,p.payload FROM config_event e LEFT JOIN config_provenance p ON e.candidate=p.candidate AND e.revision=p.revision WHERE e.candidate=? ORDER BY e.revision',(candidate,)).fetchall()
        return [{'revision':r[0],'recorded_at':r[1],'config':json.loads(r[2]),'provenance':json.loads(r[3]) if r[3] else None} for r in rows]
    def rank(self,candidate,as_of):
        if as_of.tzinfo is None:raise ValueError('Timezone required')
        c=self.config(candidate)
        if c['config'] is None:raise ValueError('Approve candidate config first')
        cfg=Config.model_validate(c['config']); rules=self.feedback.state(candidate)
        groups={}
        for row in self.identity.evaluate(candidate):groups.setdefault(row['vacancy'],[]).append(row)
        with sqlite3.connect(self.reviews) as db:reviews={r[0]:(r[1],r[2]) for r in db.execute('SELECT key,payload,stamp FROM reviews')}
        results=[]
        for vid,aliases in groups.items():
            reasons=[]; source_rows=[]; snapshots=[]; categories=[]; scores=[]; reviewed=[]
            for alias in aliases:
                l=Listing.model_validate(alias['listing']); key=source_key(l); hist=self.history.history(key)
                s=self.reviewed_snapshot(Snapshot.model_validate(hist[-1])) if hist else None
                score=cosine(cfg.intent,l.title+' '+(s.text if s else l.text)); scores.append(score)
                checks=[]; d=None; fact_result=None; usable=False; guard=None; tracks={}
                if s is None:checks.append('No approved source snapshot')
                else:
                    ts=datetime.fromisoformat(s.observed_at)
                    if ts>as_of:checks.append('Snapshot is later than evaluation time')
                    elif as_of-ts>timedelta(days=cfg.max_age_days):checks.append('Snapshot exceeds freshness budget')
                    else:
                        usable=True; snapshots.append(s); tracks=branch_decisions(s.facts,cfg,as_of.date().isoformat()); fact_result=select(tracks)
                        checks+=fact_result['conflicts']+fact_result['unknowns']
                    review=reviews.get(key)
                    if review and review[1]==ts.astimezone(timezone.utc).isoformat():
                        d=Duties.model_validate_json(review[0]);validate_duties(l.model_copy(update={'text':s.text}),d)
                    else:checks.append('Current duties not reviewed')
                    if usable and fact_result['decision']=='pass':
                        guard=check_evidence(s,d)
                        if guard['requires_review']:
                            checks.append('Evidence consistency or coverage requires renewed review')
                            fact_result={**fact_result,'decision':'verify'}
                if usable and d is not None:
                    categories.append(d.category); reviewed.append((l.model_copy(update={'text':s.text}),d))
                source_rows.append({'key':key,'title':l.title,'source':l.source,'origin':l.origin,'observed_at':s.observed_at if s else None,'facts':s.facts.model_dump() if s else None,'evidence':s.evidence if s else {},'checks':checks,'decision':fact_result['decision'] if fact_result else 'verify','duties':d.model_dump() if d else None,'evidence_guard':guard,'tracks':tracks})
            dispute=[]
            for field in ('role','salary','remote_india','deadline','applications','onsite_country','start_date','duration_months'):
                values=[]
                for s in snapshots:
                    val=s.facts.model_dump().get(field)
                    if val is None or (field=='salary' and val['state'] in ('unknown','unspecified')):continue
                    values.append(json.dumps(val,sort_keys=True))
                if len(set(values))>1:dispute.append(field)
            state='verify'; base=max(scores); adjusted=base
            if aliases[0]['state']!='active':state='suppressed';reasons.append('Lifecycle: '+aliases[0]['state']+' — '+aliases[0]['reason'])
            elif dispute:reasons.append('Conflicting fresh source evidence: '+', '.join(dispute))
            elif len(set(categories))>1:reasons.append('Conflicting reviewed duty classifications')
            elif any(r['decision']=='excluded' for r in source_rows):state='excluded';reasons.append('Known policy conflict in current evidence')
            elif reviewed and len(set(categories))==1:
                l,d=reviewed[0]
                # This category affects ranking, not employer identity.
                rr=rerank([RankedInput(vacancy=vid,listing=l,base_score=base,duties=d,reviewed=True)],rules['rules'])[0]
                adjusted=rr['adjusted_score'];reasons.append(rr['reason'])
                if rr['state']=='suppressed':state='suppressed'
                elif rr['state']=='retained' and len(reviewed)==len(aliases) and all(r['decision']=='pass' and not r['checks'] for r in source_rows):
                    common=set.intersection(*[{k for k,v in r['tracks'].items() if v['decision']=='pass'} for r in source_rows])
                    if common:state='eligible'; reasons.append('Shared passing track: '+', '.join(sorted(common)))
                    else:reasons.append('Sources do not establish a shared eligible track')
            if state=='verify' and not reasons:reasons.append('Insufficient reviewed evidence')
            results.append({'vacancy':vid,'title':aliases[0]['listing']['title'],'state':state,'baseline_score':base,'score':adjusted,'reasons':reasons,'disputed_fields':dispute,'sources':source_rows})
        order={'eligible':0,'verify':1,'excluded':2,'suppressed':3}
        results.sort(key=lambda r:(order[r['state']],-r['score'],r['vacancy']))
        return {'scope':'Reviewed registry evidence, independent remote India and optional overseas onsite tracks; not complete hiring eligibility or independent live verification','config_revision':c['revision'],'feedback_revision':rules['revision'],'as_of':as_of.isoformat(),'counts':{k:sum(r['state']==k for r in results) for k in order},'recommendations':[r for r in results if r['state']=='eligible'],'results':results}
