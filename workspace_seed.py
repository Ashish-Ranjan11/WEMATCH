"""Initialize an isolated, explicitly synthetic workspace with pre-action state."""
import argparse,shlex
from datetime import datetime, timezone
from pathlib import Path
from operational import Operational,Config,source_key
from temporal_engine import Floors,Snapshot
from lifecycle_engine import Listing,Duties
from workspace_routes import facts_for

def seed(path):
    path=Path(path);path.mkdir(parents=True,exist_ok=True)
    if any(path.iterdir()):raise ValueError('Choose an empty directory; no existing records will be overwritten.')
    e=Operational(*(path/f'{x}.sqlite' for x in ('identity','feedback','history','reviews')))
    e.save_config('demo',0,Config(intent='AI research, software engineering and model deployment',floors=Floors(ai_research=10000,software_engineering=10000,applied_ai=10000,other=10000)),True,provenance={'kind':'synthetic_initial_config'})
    def add(ident,employer,title,role,pay,work,category,*,portal='fixture-a',req=None,target=None,open=True):
        text=' '.join([f'Requisition {req or ident}.',role,'Remote within India.',pay,*(['Applications are open.'] if open else []),work]); l=Listing(portal=portal,external_id=ident,employer=employer,title=title,location='India · remote',source=f'Synthetic {portal}/{ident}',origin='synthetic',text=text,requisition=req or ident,requisition_quote=f'Requisition {req or ident}.')
        result=e.identity.register(l,target=target,approved=bool(target),reason='Reviewed same employer and requisition' if target else '')
        p,_=facts_for(l); snap=Snapshot(listing_id=source_key(l),title=title,source=l.source,origin=l.origin,text=text,observed_at=datetime.now(timezone.utc).isoformat(),**p)
        d=Duties(category=category,evidence=[work,f'Requisition {req or ident}.'],explanation='Reviewed synthetic duties')
        e.approve_evidence(source_key(l),snap,d,True);return result['vacancy']
    a=add('r101','Northstar Labs','ML Research Intern','AI research internship.','INR 15000 per month.','Train models and evaluate experiments.','technical_research')
    add('r101-alt','Northstar Labs','Model Development Intern','AI research internship.','INR 15000 per month.','Train models and evaluate experiments.','technical_research',portal='fixture-b',req='r101',target=a)
    add('s202','Northstar Labs','Software Engineering Intern','Software engineering internship.','INR 15000 per month.','Build backend software and APIs.','technical_engineering')
    add('s303','Morrow Systems','Platform Engineering Intern','Software engineering internship.','INR 25000 per month.','Build model deployment software.','technical_engineering')
    add('a404','Signal Studio','AI Engineer Intern','Applied AI internship.','INR 25000 per month.','Generate sales leads and contact prospects.','nontechnical_sales_marketing')
    add('u505','Vector Field','Research Intern','AI research internship.','Stipend as per industry standards.','Train models and evaluate experiments.','technical_research',open=False)
    return e

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('directory',type=Path);a=p.parse_args();d=a.directory.resolve();seed(d)
    for env,key in [('WEMATCH_LIFECYCLE_DB','identity'),('WEMATCH_FEEDBACK_DB','feedback'),('WEMATCH_HISTORY_DB','history'),('WEMATCH_OPERATIONAL_DB','reviews')]:print(f'export {env}={shlex.quote(str(d/(key+".sqlite")))}')
