"""Controlled combinatorial safety checks, not real-world ranking accuracy."""
from itertools import product
from pathlib import Path
import json,time
from matcher import evaluate,rank
from benchmark import P,JOBS
from qa import audit_output,rank_metrics,apply_updates
ROOT=Path(__file__).parent

def run():
    # Expected result computed from the declared design of each axis, independent of ranking code.
    axes=[[("remote",0),("onsite",2),(None,1),("conditional_remote",1)],
          [(["IN"],0),(["WORLDWIDE"],0),(["US"],2),(None,1)],
          [(True,0),(False,2),(None,1)], [([2028],0),([2027],2),(None,1)],
          [("2027-06-01",0),("2027-05-31",2),(None,1)]]
    cases=0; mismatches=[]; unsafe=0
    t=time.perf_counter()
    for mode,geo,pay,year,start in product(*axes):
        job={**JOBS[0], 'mode':mode[0], 'remote_countries':geo[0], 'paid':pay[0], 'graduation_years':year[0], 'start_date':start[0]}
        severity=max(mode[1],geo[1] if mode[0] in ('remote','conditional_remote') else 0,pay[1],year[1],start[1])
        expected=['eligible','verify','excluded'][severity]
        actual=evaluate(P,job);cases+=1
        if actual['decision']!=expected:mismatches.append({'expected':expected,'actual':actual['decision'],'job':job})
        unsafe+=int(actual['recommendable'] and severity!=0)
    elapsed=(time.perf_counter()-t)*1000
    # Fixed, constructed relevance labels; they deliberately encode the test profile, not user feedback.
    gold={'ml-in':3,'backend':3,'voice':2}
    rows=rank(P,JOBS); base=sorted(rows,key=lambda r:(-r['baseline'],r['id']))
    selected=[r['id'] for r in rows if r['recommendable']]
    simulated=[{'id':'ml-us','claims':[{'field':'remote_countries','value':['IN']}]},{'id':'ml-unknown','claims':[{'field':'remote_countries','value':['IN']}]},{'id':'ml-in','claims':[{'field':'paid','value':True}]},{'id':'not-in-snapshot'}]
    audit=audit_output(P,JOBS,simulated)
    pub=json.loads((ROOT/'data/public_jobs.json').read_text())
    pub_expected={'orangewood':'excluded','runanywhere':'verify','unbound':'excluded'}
    pub_actual={r['id']:r['decision'] for r in rank(P,pub)}
    return {'synthetic_combinations':cases,'decision_mismatches':mismatches,'unsafe_auto_recommendations':unsafe,'runtime_ms':round(elapsed,2),'controlled_relevance':{'lexical':rank_metrics([r['id'] for r in base],gold),'audited':rank_metrics(selected,gold)},'simulated_external_output_audit':audit,'public_source_pilot':{'expected':pub_expected,'actual':pub_actual,'matches':sum(pub_expected[k]==v for k,v in pub_actual.items()),'count':len(pub)},'limitations':f'Synthetic expectations encode declared policy; the {len(pub)} manually structured public examples are not an independent holdout. No LLM or host-agent output used.'}
if __name__=='__main__':
    result=run(); (ROOT/'data/audit_results.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({k:v for k,v in result.items() if k!='simulated_external_output_audit'},indent=2))
