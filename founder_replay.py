"""Executable scenario demonstrations, each in its own disposable database."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from operational import Operational, Config, source_key
from operational_benchmark import exercise
from lifecycle_engine import Listing, Duties
from temporal_engine import Snapshot, Facts, Salary, Floors
from track_policy import OnsitePolicy
from pay_policy import preview, confirm
from listing_monitor import Target, render, poll
from fact_control import extract

NOW = datetime(2026,12,16,12,0,tzinfo=timezone.utc)
MSG = 'For AI research internships I require at least ₹10,000 per month, but for software engineering internships I require ₹20,000 per month. Save these as separate requirements.'

def engine(path):
    return Operational(*(Path(path)/f'{x}.sqlite' for x in ('identity','feedback','history','reviews')))

def source(e, ident, role, pay, *, remote=True, country=None, start=None, duration=None, monitored=False):
    title={'ai_research':'AI research internship.','software_engineering':'Software engineering internship.'}[role]
    work='Train models and evaluate experiments.' if role=='ai_research' else 'Build software.'
    evidence={'role':title,'salary':f'INR {pay} per month.','remote_india':'Remote within India.' if remote else 'Remote in India not allowed.','applications':'Applications are open.'}
    if country:evidence['onsite_country']=f'Onsite in {country}.'
    if start:evidence['start_date']=f'Start date: {start}.'
    if duration:evidence['duration_months']=f'Duration: {duration} months.'
    target=Target(board='example',job_id=123,key='pending') if monitored else None
    if monitored:
        payload={'id':123,'title':title,'location':{'name':'India'},'content':''.join(f'<p>{x}</p>' for k,x in evidence.items() if k!='role')+f'<p>{work}</p>'}
        text=render(payload,target); url=target.url; portal='greenhouse:example'; ident='123'; origin='reviewed_source'; duty_evidence=['Location: India',work]
    else:
        text=' '.join([*evidence.values(),work]);url=f'Synthetic source {ident}';portal='fixture';origin='synthetic';duty_evidence=[work];payload=None
    l=Listing(portal=portal,external_id=ident,employer='Example employer',title=title,location='India' if remote else str(country),source=url,text=text,origin=origin)
    v=e.identity.register(l)['vacancy'];key=source_key(l)
    facts=Facts(role=role,salary=Salary(state='amount',currency='INR',period='month',low=pay,high=pay),remote_india=remote,applications='open',onsite_country=country,start_date=start,duration_months=duration)
    d=Duties(category='technical_research' if role=='ai_research' else 'technical_engineering',evidence=duty_evidence,explanation='Reviewed synthetic responsibilities')
    s=Snapshot(listing_id=key,title=title,source=url,origin=origin,observed_at=(NOW-timedelta(hours=1)).isoformat(),text=text,facts=facts,evidence=evidence)
    e.approve_evidence(key,s,d,True)
    return v, target.model_copy(update={'key':key}) if target else None,payload,d

def result(e,v):
    return next(x for x in e.rank('demo',NOW)['results'] if x['vacancy']==v)

def pay_replay(path):
    e=engine(path);e.save_config('demo',0,Config(intent='ML software',floors=Floors(ai_research=10000,software_engineering=10000)),True)
    a,*_=source(e,'research','ai_research',15000);b,*_=source(e,'software','software_engineering',15000)
    before=[result(e,v)['state'] for v in (a,b)];p=preview(e,'demo',MSG);confirm(e,'demo',MSG,p['revision'],p['token'],True)
    e=engine(path);after=[result(e,v)['state'] for v in (a,b)];history=e.config_history('demo')[-1]
    return {'message':MSG,'before_floors':p['before']['floors'],'after_floors':p['after']['floors'],'revision':history['revision'],'provenance':history['provenance'],'rows':[{'case':label,'before':x,'after':y,'expected':z} for label,x,y,z in zip(['Research · INR 15,000','Software · INR 15,000'],before,after,['eligible','excluded'])]}

def track_replay(path):
    e=engine(path);e.save_config('demo',0,Config(intent='ML research',remote_start_by='2027-01-01'),True)
    specs=[('Remote India · December · 3 months',dict(remote=True,start='2026-12-20',duration=3),'eligible'),('Germany onsite · June · 12 months',dict(remote=False,country='DE',start='2027-06-01',duration=12),'eligible'),('Germany onsite · July · 12 months',dict(remote=False,country='DE',start='2027-07-01',duration=12),'excluded'),('US onsite · authorization unknown',dict(remote=False,country='US',start='2027-06-01',duration=12),'verify')]
    vacancies=[source(e,str(i),'ai_research',25000,**s)[0] for i,(_,s,_) in enumerate(specs)]
    before=[result(e,v)['state'] for v in vacancies];c=Config.model_validate(e.config('demo')['config']);c.onsite=OnsitePolicy(authorized_countries=['DE']);e.save_config('demo',1,c,True)
    e=engine(path);rows=[]
    for (label,_,expected),v,old in zip(specs,vacancies,before):
        r=result(e,v);rows.append({'case':label,'before':old,'after':r['state'],'expected':expected,'tracks':r['sources'][0]['tracks']})
    return {'rows':rows,'scope':'Synthetic authorization declaration, not an immigration assessment. Remote and onsite tracks evaluated independently.'}

def monitor_replay(path):
    e=engine(path);e.save_config('demo',0,Config(intent='software'),True)
    v,t,p,d=source(e,'monitor','software_engineering',25000,monitored=True);before=result(e,v)['state'];p['content']=p['content'].replace('25000','12000')
    event=poll(e,t,lambda _:('retrieved',p),NOW);pending=result(e,v)['state'];original=e.history.history(t.key)[-1];proposal,_=extract(original['text']);reviewed=Snapshot.model_validate({**original,**proposal});e.approve_capture(t.key,reviewed,d,True)
    e=engine(path);after=result(e,v)['state'];return {'before':before,'pending':pending,'after':after,'event':event,'history_count':len(e.history.history(t.key)),'capture_preserved':e.history.history(t.key)[-1]==original,'scope':'Mock Greenhouse response; no external network request.'}

def extended_replay():
    with TemporaryDirectory() as a, TemporaryDirectory() as b, TemporaryDirectory() as c:
        return {'pay':pay_replay(a),'tracks':track_replay(b),'monitor':monitor_replay(c)}
