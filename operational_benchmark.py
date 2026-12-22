"""Controlled end-to-end exercise. No live host-agent or employer claims."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import json
from operational import Operational, Config,source_key
from lifecycle_engine import Listing,Duties
from temporal_engine import Snapshot,Facts,Salary,Floors
from feedback_engine import Proposal,preview

def exercise(path):
    path=Path(path); paths=[path/f'{x}.sqlite' for x in ('identity','feedback','history','reviews')]
    e=Operational(*paths); now=datetime.now(timezone.utc); observed=now-timedelta(hours=1)
    e.save_config('demo',0,Config(intent='machine learning model training engineering Python',floors=Floors(other=10000)),True)
    def add(id,category='technical_research',pay=25000,portal='A',req=None,link=None,applications='open'):
        req=req or id; text={'technical_research':'Train models and evaluate experiments.','technical_engineering':'Build Python engineering APIs.','nontechnical_sales_marketing':'Generate sales leads.'}[category]
        text=f'Requisition {req}. {text}'; l=Listing(portal=portal,external_id=id,employer='Example company',title=f'AI Engineer {id}',location='India remote',source=f'Synthetic {portal}/{id}',text=text,origin='synthetic',requisition=req,requisition_quote=f'Requisition {req}')
        vid=e.identity.register(l,target=link,approved=bool(link),reason='Reviewed matching requisition' if link else '')['vacancy']
        role={'technical_engineering':'software_engineering','technical_research':'ai_research','nontechnical_sales_marketing':'other'}[category]
        fact=Facts(role=role,salary=Salary(state='amount',currency='INR',period='month',low=pay,high=pay),remote_india=True,applications=applications)
        evidence={'role':role,'salary':f'INR {pay} monthly','remote_india':'Remote India'}
        if applications:evidence['applications']=f'Applications {applications}'
        s=Snapshot(listing_id=source_key(l),title=l.title,source=l.source,origin=l.origin,observed_at=observed.isoformat(),text=text+' '+'. '.join(evidence.values()),facts=fact,evidence=evidence)
        d=Duties(category=category,evidence=[text],explanation='Synthetic reviewed responsibilities')
        e.approve_evidence(source_key(l),s,d,True)
        return vid,l,s,d
    applied=add('applied'); alias=add('alias',portal='B',req='applied',link=applied[0]); sales=add('sales','nontechnical_sales_marketing'); keep=add('research'); cut=add('paycut','technical_engineering'); unknown=add('unknown',applications=None); dispute=add('dispute'); add('dispute-copy',pay=12000,portal='B',req='dispute',link=dispute[0]);
    before=e.rank('demo',now)
    e.identity.set_state('demo',applied[0],'applied','Application submitted',0)
    msg='Never recommend sales internships.'; prop=Proposal(category='nontechnical_sales_marketing',action='exclude',quote='sales internships',reason='User-approved role exclusion'); p=preview('demo',0,msg,prop);e.feedback.confirm('demo',0,msg,prop,p['token'],True)
    # New current snapshot changes the pay; previously reviewed duties must be re-approved.
    vid,l,s,d=cut; data=s.model_dump();data['observed_at']=now.isoformat();data['facts']['salary']['low']=data['facts']['salary']['high']=12000;data['text']=s.text.replace('INR 25000 monthly','INR 12000 monthly');data['evidence']['salary']='INR 12000 monthly'; e.approve_evidence(source_key(l),Snapshot.model_validate(data),d,True)
    e=Operational(*paths); after=e.rank('demo',now)
    keys={v[0]:k for k,v in [('applied',applied),('sales',sales),('research',keep),('paycut',cut),('unknown',unknown),('dispute',dispute)]}
    b={r['vacancy']:r['state'] for r in before['results']}; a={r['vacancy']:r['state'] for r in after['results']}
    expected={'applied':'suppressed','sales':'suppressed','research':'eligible','paycut':'excluded','unknown':'verify','dispute':'verify'}
    transitions=[{'case':key,'before':b[vid],'after':a[vid],'expected':expected[key],'correct':a[vid]==expected[key]} for vid,key in keys.items()]
    return {'scope':'Six synthetic canonical vacancies, eight source listings. Before and after persisted changes, not a host-agent A/B test.','before':before,'after':after,'transitions':transitions,'correct':sum(x['correct'] for x in transitions),'total':len(transitions)}
if __name__=='__main__':
    with TemporaryDirectory() as d:result=exercise(d)
    Path('data/operational_results.json').write_text(json.dumps(result,indent=2));print(json.dumps({'transitions':result['transitions'],'before':result['before']['counts'],'after':result['after']['counts'],'correct':result['correct']},indent=2))
