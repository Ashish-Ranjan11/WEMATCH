import argparse,json,time
from pathlib import Path
from policy_engine import Policy,Job
from inspection_engine import PolicyProposal,ClaimProposal,preview_policy,audit_claims,llm_compile,llm_claims
ROOT=Path(__file__).parent

def run(provider):
    f=json.loads((ROOT/'data/inspection_cases.json').read_text()); jobs={j['id']:Job.model_validate(j) for j in json.loads((ROOT/'data/policy_cases.json').read_text())['observed']}; rows=[]
    for c in f['policy_cases']:
        t=time.perf_counter(); base=Policy(**c['before']); target={**base.model_dump(),**c['expected']}
        try:
            p=llm_compile(base,c['message']) if provider=='ollama' else PolicyProposal.model_validate(c['proposal']); out=preview_policy(base,c['message'],p)
            ok=out['after']==target and (bool(p.clarification.strip())==bool(c['proposal'].get('clarification')))
            rows.append({'id':c['id'],'kind':c['kind'],'pass':ok,'proposal':p.model_dump(),'expected_policy':target,'actual_policy':out['after'],'ms':round((time.perf_counter()-t)*1000,2)})
        except Exception as e: rows.append({'id':c['id'],'kind':c['kind'],'pass':False,'error':str(e)[:500]})
    for c in f['claim_cases']:
        t=time.perf_counter()
        try:
            p=llm_claims(c['explanation'],jobs[c['job_id']],c['track']) if provider=='ollama' else ClaimProposal.model_validate(c['proposal']); out=audit_claims(Policy(),jobs[c['job_id']],c['track'],c['explanation'],p)
            actual=[x['finding'] for x in out['claims']]
            rows.append({'id':c['id'],'kind':c['kind'],'pass':actual==c['expected'],'expected':c['expected'],'actual':actual,'extraction':p.model_dump(),'ms':round((time.perf_counter()-t)*1000,2)})
        except Exception as e: rows.append({'id':c['id'],'kind':c['kind'],'pass':False,'error':str(e)[:500]})
    return {'provider':provider,'passed':sum(r['pass'] for r in rows),'total':len(rows),'cases':rows,'limitations':'Tiny hand-labelled development set, transcript-derived facts; fixture mode evaluates plumbing only. Exact finding sequence is a strict smoke test, not model generalization.'}
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--provider',choices=['fixture','ollama'],default='fixture');a=p.parse_args();out=run(a.provider);path=ROOT/'data'/f'inspection_results_{a.provider}.json';path.write_text(json.dumps(out,indent=2,ensure_ascii=False));print(json.dumps(out,indent=2,ensure_ascii=False))
