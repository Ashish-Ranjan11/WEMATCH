import json
from pathlib import Path
p=Path(__file__).parent/'data/timeline_cases.json'
def make(id,title,stamp,text,facts,evidence,origin='transcript',source='User-provided Elip conversation, 16 Dec 2026'):
    return dict(listing_id=id,title=title,observed_at=stamp,source=source,origin=origin,text=text,facts=facts,evidence=evidence)
def amount(lo,hi):return dict(state='amount',currency='INR',period='month',low=lo,high=hi)
observed=[]
for id,title,role,pay,deadline,source in [
('quasysai','QUASYSAI AI/ML Engineer','applied_ai',amount(10000,15000),'2027-01-03','https://elip-web-v2.onrender.com/i/VMf8hOPv'),
('ums','UMS Full Stack Development','software_engineering',amount(10000,50000),'2027-01-12','https://elip-web-v2.onrender.com/i/AD4SA56n'),
('naviglobal','NAVIGLOBAL AI Agent Development','applied_ai',amount(10000,12000),'2027-01-02','https://elip-web-v2.onrender.com/i/GNFRtACW'),
('evnek','Evnek AI Intern','applied_ai',dict(state='unpaid'),None,''),
('fortune','Fortune Analytics AI Engineer','applied_ai',dict(state='unknown'),None,''),
('pradrix','Pradrix AI/ML Engineer','applied_ai',dict(state='unknown'),None,''),
('vaiu','vaiu.ai AI Engineer','applied_ai',dict(state='unspecified'),None,'https://elip-web-v2.onrender.com/i/y3K0zsAF'),
('monday','Monday Marketing AI Engineering','applied_ai',dict(state='unspecified'),None,'')]:
    # These are structured summaries of the transcript, not employer quotations.
    salary={'unpaid':'unpaid','unknown':'compensation not stated','unspecified':('as per industry standards' if id=='vaiu' else 'stipend subject to interview')}.get(pay['state'])
    if salary is None:salary=f"INR {pay['low']}–{pay['high']} per month"
    text=f'Transcript-derived summary: {title}; {salary}; listed remote in India.'+(f' Stated deadline {deadline}.' if deadline else '')
    evidence={'role':title,'remote_india':'listed remote in India'}
    if pay['state']!='unknown':evidence['salary']=salary
    if deadline:evidence['deadline']=deadline
    observed.append(make(id,title,'2026-12-16T18:49:00+05:30',text,dict(role=role,salary=pay,remote_india=True,deadline=deadline,applications=None),evidence,source=source or 'User-provided Elip conversation'))
def syn(id,day,lo,hi,remote=True,app='open',unknown=False):
    sal='monthly INR '+str(lo)+'–'+str(hi) if not unknown else 'salary omitted'
    text=f'Synthetic fixture: Software Engineering internship. {sal}. India remote: {remote}. Applications {app}.'
    ev={'role':'Software Engineering','remote_india':f'India remote: {remote}','applications':f'Applications {app}'}
    if not unknown:ev['salary']=sal
    return make(id,'Demo software internship',f'2026-12-{day:02d}T10:00:00+00:00',text,dict(role='software_engineering',salary=dict(state='unknown') if unknown else amount(lo,hi),remote_india=remote,applications=app),ev,'synthetic','Constructed example; no employer')
pairs=[]
for name,old,new in [('pay cut',syn('demo-pay',15,25000,30000),syn('demo-pay',16,10000,15000)),('range crosses floor',syn('demo-range',15,25000,30000),syn('demo-range',16,10000,50000)),('remote withdrawn',syn('demo-remote',15,25000,30000),syn('demo-remote',16,25000,30000,False)),('closure',syn('demo-close',15,25000,30000),syn('demo-close',16,25000,30000,app='closed')),('missing salary evidence',syn('demo-missing',15,25000,30000),syn('demo-missing',16,0,0,unknown=True))]:
    pairs.append(dict(name=name,old=old,new=new,expected='verify' if name in ('range crosses floor','missing salary evidence') else 'excluded'))
p.write_text(json.dumps(dict(observed=observed,pairs=pairs),indent=2,ensure_ascii=False)+'\n')
