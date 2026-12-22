"""Integrated, isolated replay of observed host-agent limitations and synthetic repairs.
No production data, live hiring claims or unapproved changes to user state.
"""
from pathlib import Path
import json, tempfile
from policy_engine import Policy, Job, evaluate
from inspection_engine import audit_claims, ClaimProposal
from temporal_engine import Snapshot, Floors, Ledger, compare, decision
from lifecycle_engine import Listing, Duties, Store
from feedback_engine import FeedbackStore, Proposal, RankedInput, preview, rerank, compare_sources
ROOT=Path(__file__).parent

def load(name):return json.loads((ROOT/'data'/name).read_text())

def run_demo(research_floor=10000, software_floor=20000):
    floors=Floors(ai_research=research_floor,software_engineering=software_floor)
    policy=Policy(consider_unpaid_research=False)
    jobs=[Job.model_validate(x) for x in load('policy_cases.json')['observed']]
    temporal=load('timeline_cases.json'); observed=[Snapshot.model_validate(x) for x in temporal['observed']]
    rows=[]
    for j in jobs:
        p=evaluate(policy,j); key={'quasys':'quasysai','navi':'naviglobal'}.get(j.id,j.id)
        s=next((s for s in observed if s.listing_id==key),None)
        t=decision(s.facts,floors,'2026-12-16') if s else {'decision':'verify','conflicts':[],'unknowns':['No structured current source snapshot'],'reasons':[]}
        final='excluded' if 'excluded' in (p['decision'],t['decision']) else 'verify' if 'verify' in (p['decision'],t['decision']) else 'review' if 'manual' in (p['decision'],t['decision']) else 'pass'
        rows.append({'title':j.title,'id':j.id,'pay':j.pay_text,'policy':p['decision'],'final':final,'details':t['conflicts']+t['unknowns']+t['reasons'],'source':j.source})
    case=load('inspection_cases.json')['claim_cases'][0]; j=next(j for j in jobs if j.id==case['job_id'])
    audit=audit_claims(policy,j,case['track'],case['explanation'],ClaimProposal.model_validate(case['proposal']))
    with tempfile.TemporaryDirectory() as td:
        store=Store(Path(td)/'life.sqlite'); feedback=FeedbackStore(Path(td)/'feedback.sqlite'); ledger=Ledger(Path(td)/'time.sqlite')
        def listing(portal,ext,title,req,text):
            return Listing(portal=portal,external_id=ext,employer='Demo employer',title=title,location='India remote',source=f'Synthetic source {portal}/{ext}',text=f'Requisition {req}. {text}',origin='synthetic',requisition=req,requisition_quote=f'Requisition {req}')
        original=listing('A','101','AI Engineer Intern','R101','Generate leads and sell AI subscriptions.')
        alias=listing('B','X101','AI Solutions Intern','R101','Generate leads and sell AI subscriptions.')
        distinct=listing('B','X102','ML Research Intern','R102','Train models and run experiments.')
        sales=listing('A','103','AI Engineer Intern','R103','Generate leads and sell AI subscriptions.')
        v=store.register(original)['vacancy']; store.set_state('demo',v,'rejected','Sales rather than engineering',0)
        store.register(alias,target=v,approved=True,reason='Simulated human review: matching requisition')
        dv=store.register(distinct)['vacancy']; sv=store.register(sales)['vacancy']
        msg='Never recommend internships focused on sales rather than engineering.'
        prop=Proposal(category='nontechnical_sales_marketing',action='exclude',quote='sales rather than engineering',reason='Role-level sales exclusion')
        pre=preview('demo',0,msg,prop); feedback.confirm('demo',0,msg,prop,pre['token'],True)
        # Reload stores to demonstrate persistent state, not client-side state.
        store=Store(Path(td)/'life.sqlite'); feedback=FeedbackStore(Path(td)/'feedback.sqlite')
        life=store.evaluate('demo'); rules=feedback.state('demo')
        by_id={r['vacancy']:r['state'] for r in life}
        ranked=rerank([RankedInput(vacancy=k,listing=l,base_score=.8,duties=Duties(category=c,evidence=[q],explanation='Reviewed synthetic duties'),reviewed=True,lifecycle=by_id[k]) for k,l,c,q in [(v,original,'nontechnical_sales_marketing','Generate leads and sell AI subscriptions.'),(dv,distinct,'technical_research','Train models and run experiments.'),(sv,sales,'nontechnical_sales_marketing','Generate leads and sell AI subscriptions.')]],rules['rules'])
        lifecycle=[{'title':r['listing']['title'],'portal':r['listing']['portal'],'requisition':r['listing']['requisition'],'state':r['state'],'reason':r['reason']} for r in life]
        changes=[]
        for c in temporal['pairs']:
            old,new=Snapshot.model_validate(c['old']),Snapshot.model_validate(c['new']); ledger.append(old);ledger.append(new)
            changes.append({'name':c['name'],**compare(old,new,floors,'2026-12-16')})
        # Retain both pay claims from separate constructed sources, not an invented historical observation.
        c=temporal['pairs'][0]; a=Snapshot.model_validate(c['old']); b=Snapshot.model_validate({**c['new'],'source':'Synthetic independent portal B'})
        dispute=compare_sources(a,b,True)
        return {'scope':'Transcript-derived facts and clearly labelled synthetic events. Recorded proposals; no live host-agent or LLM access.','floors':floors.model_dump(),'jobs':rows,'audit':audit,'original_explanation':case['explanation'],'lifecycle':lifecycle,'ranking':[{'title':r['title'],'state':r['state'],'reason':r['reason']} for r in ranked],'history':rules['history'],'changes':changes,'dispute':dispute}
