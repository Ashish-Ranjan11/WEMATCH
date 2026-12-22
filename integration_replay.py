"""Reproduce candidate feedback → host match batch → corrected delivery.
All vacancy records are synthetic. Quotes in engineering report are from supplied conversation.
"""
from datetime import datetime, timezone
from tempfile import TemporaryDirectory
from pathlib import Path
import json
from workspace_seed import seed
from operational import source_key,Operational
from lifecycle_engine import Listing
from integration import Batch,Pick,review
from pay_policy import preview,confirm
from feedback_engine import Proposal,preview as fp
from founder_replay import extended_replay

MSG='For AI research internships I require at least ₹10,000 per month, but for software engineering internships I require ₹20,000 per month.'

def run(path):
    e=seed(path); reg={x['listing']['external_id']:x for x in e.identity.list()};order=['s202','r101','r101-alt','a404','s303','u505']
    picks=[Pick(match_id=i,source_key=source_key(Listing.model_validate(reg[i]['listing'])),score=float(0.95-n*.08),reason='Strong technical fit; June 2027 overseas joining restriction may apply.' if i=='r101' else 'Host suggested match (synthetic).') for n,i in enumerate(order)]
    batch=Batch(candidate='demo',picks=picks)
    now=lambda:datetime.now(timezone.utc)
    before=review(e,batch,now()); p=preview(e,'demo',MSG);confirm(e,'demo',MSG,p['revision'],p['token'],True)
    text='Never recommend sales internships.';prop=Proposal(category='nontechnical_sales_marketing',action='exclude',quote=text,reason='Explicit role-level sales exclusion');f=fp('demo',0,text,prop);e.feedback.confirm('demo',0,text,prop,f['token'],True)
    e=Operational(*(Path(path)/f'{x}.sqlite' for x in ('identity','feedback','history','reviews')))
    after=review(e,batch,now()); e.identity.set_state('demo',reg['r101']['vacancy'],'applied','Application submitted',0)
    final=review(e,batch,now())
    expected={'s202':'exclude','r101':'send','r101-alt':'suppress','a404':'suppress','s303':'send','u505':'verify'}
    checks={r['match_id']:r['action']==expected[r['match_id']] for r in after['audit']}
    checks['applied_aliases']=all(r['action']=='suppress' for r in final['audit'] if r['match_id'] in ('r101','r101-alt'))
    checks['context_isolation']='June' not in next(r['reason'] for r in after['deliver'] if r['match_id']=='r101')
    checks['host_order']=[r['match_id'] for r in after['deliver']]==['r101','s303']
    checks['unrelated_engineering_retained']=any(r['match_id']=='s303' for r in final['deliver'])
    return {'scope':'Synthetic host batch; not a host-agent A/B test. Original supplied product observations are separate from replay data.','request':batch.model_dump(),'before':before,'after_policy':after,'after_application':final,'checks':checks,'passed':sum(checks.values()),'total':len(checks),'other_workflows':extended_replay()}

if __name__=='__main__':
    with TemporaryDirectory() as d:r=run(d)
    Path('data/integration_replay.json').write_text(json.dumps(r,ensure_ascii=False,indent=2))
    print(json.dumps({'before':r['before']['counts'],'after_policy':r['after_policy']['counts'],'after_application':r['after_application']['counts'],'checks':r['checks'],'passed':r['passed'],'total':r['total']},indent=2))
    if r['passed']!=r['total']:raise SystemExit(1)
