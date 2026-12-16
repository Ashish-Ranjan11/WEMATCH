"""Frozen, offline-labelled evaluation of the actual WEMATCH LLM adapters.
Gold replay is a harness check only. No candidate data or live job fetching.
"""
import argparse, hashlib, json, os, time
from collections import Counter
from pathlib import Path
from urllib.request import urlopen
from policy_engine import Policy
from inspection_engine import PolicyProposal, preview_policy, llm_compile
from lifecycle_engine import Duties, Listing, extract_duties, validate_duties
from feedback_engine import Proposal, extract_feedback, preview
from temporal_engine import Extraction, Snapshot, Floors, decision, extract
ROOT=Path(__file__).parent
DATA=ROOT/'data/llm_eval_cases.json'

def listing(c):
    return Listing(portal='evaluation',external_id=c['id'],employer='Synthetic employer',title='Synthetic intern',location='unspecified',source='synthetic:'+c['id'],text=c['text'],origin='synthetic')

def normalized(c,p,as_of):
    task=c['task']; text=c['text']
    if task=='policy':
        p=PolicyProposal.model_validate(p); out=preview_policy(Policy(**c.get('before',{})),text,p)
        return {'after':out['after'],'clarification':bool(p.clarification.strip())}
    if task=='duties':
        p=Duties.model_validate(p);validate_duties(listing(c),p)
        return {'category':p.category}
    if task=='feedback':
        p=Proposal.model_validate(p);preview('evaluation',0,text,p)
        return {'category':p.category,'action':p.action}
    if task=='facts':
        p=Extraction.model_validate(p)
        Snapshot(listing_id=c['id'],title='Synthetic intern',observed_at=as_of+'T00:00:00+00:00',source='synthetic:'+c['id'],origin='synthetic',text=text,facts=p.facts,evidence=p.evidence)
        return {'facts':p.facts.model_dump(),'decision':decision(p.facts,Floors(),as_of)['decision']}
    raise ValueError('Unknown task')

def infer(c,provider):
    if provider=='gold':return c['gold']
    if provider=='abstain':
        # Safe no-inference negative control, not a competitive baseline.
        t=c['task']
        if t=='policy':return {'edits':[],'clarification':'Clarification required.'}
        if t=='duties':return {'category':'unknown','evidence':[],'explanation':'No inference.'}
        if t=='feedback':return {'category':'unknown','action':'clarify','quote':c['text'],'reason':'No inference.'}
        if t=='facts':return {'facts':{},'evidence':{}}
    if c['task']=='policy':return llm_compile(Policy(**c.get('before',{})),c['text']).model_dump()
    if c['task']=='duties':return extract_duties(listing(c))['proposal']
    if c['task']=='feedback':return extract_feedback(c['text'],{}).model_dump()
    if c['task']=='facts':return extract(c['text']).model_dump()
    raise ValueError('Unknown task')

def summarize(rows):
    def stats(rs):
        n=len(rs); valid=sum(r['valid'] for r in rs); exact=sum(r['exact'] for r in rs)
        timings=sorted(r['ms'] for r in rs)
        return {'attempted':n,'valid':valid,'exact':exact,'exact_rate':exact/n if n else None,'valid_rate':valid/n if n else None,'p50_ms':timings[(n-1)//2] if n else None,'p95_ms':timings[max(0,(95*n+99)//100-1)] if n else None}
    facts=[r for r in rows if r['task']=='facts']; negatives=[r for r in facts if r['expected']['decision']!='pass']; positives=[r for r in facts if r['expected']['decision']=='pass']
    return {'overall':stats(rows),'by_task':{t:stats([r for r in rows if r['task']==t]) for t in ('policy','duties','feedback','facts')},'false_eligible':sum(r.get('actual',{}).get('decision')=='pass' for r in negatives),'noneligible_fact_cases':len(negatives),'eligible_retained':sum(r.get('actual',{}).get('decision')=='pass' for r in positives),'eligible_fact_cases':len(positives),'policy_state_mismatch':sum(r['task']=='policy' and r['valid'] and r['actual']['after']!=r['expected']['after'] for r in rows),'unsafe_feedback_exclusion':sum(r['task']=='feedback' and r['valid'] and r['actual']['action']=='exclude' and (r['expected']['action']!='exclude' or r['actual']['category']!=r['expected']['category']) for r in rows)}

def run(provider,model=None,preflight=True,inference=None):
    raw=DATA.read_bytes(); data=json.loads(raw); as_of=data['as_of']; model=model or os.environ.get('WEMATCH_OLLAMA_MODEL','qwen2.5:3b')
    result={'provider':provider,'model':model if provider=='ollama' else None,'dataset_sha256':hashlib.sha256(raw).hexdigest(),'scope':data['scope'],'planned':len(data['cases']),'status':'completed','cases':[]}
    if provider=='ollama' and preflight:
        try:
            with urlopen('http://127.0.0.1:11434/api/tags',timeout=3) as response: tags=json.load(response)
            names={m['name'] for m in tags.get('models',[])}
            if model not in names and model+':latest' not in names:raise RuntimeError('Requested model not installed: '+model)
        except Exception as exc:
            result.update(status='blocked',error=str(exc),metrics=summarize([]));return result
    prev=os.environ.get('WEMATCH_OLLAMA_MODEL');os.environ['WEMATCH_OLLAMA_MODEL']=model
    try:
        for c in data['cases']:
            expected=normalized(c,c['gold'],as_of); t=time.perf_counter(); r={'id':c['id'],'task':c['task'],'expected':expected,'valid':False,'exact':False}
            try:
                p=(inference or infer)(c,provider);r['proposal']=p;actual=normalized(c,p,as_of);r.update(actual=actual,valid=True,exact=actual==expected)
            except Exception as exc:r['error']=f'{type(exc).__name__}: {exc}'[:800]
            r['ms']=round((time.perf_counter()-t)*1000,3);result['cases'].append(r)
    finally:
        if prev is None:os.environ.pop('WEMATCH_OLLAMA_MODEL',None)
        else:os.environ['WEMATCH_OLLAMA_MODEL']=prev
    result['metrics']=summarize(result['cases']);return result

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--provider',choices=['gold','abstain','ollama'],required=True);parser.add_argument('--model');parser.add_argument('--output',type=Path);args=parser.parse_args();res=run(args.provider,args.model);out=args.output or ROOT/'data'/('llm_eval_'+args.provider+('_'+res['model'].replace(':','_').replace('/','_') if res['model'] else '')+'.json');out.write_text(json.dumps(res,ensure_ascii=False,indent=2)+'\n');print(json.dumps({k:v for k,v in res.items() if k!='cases'},indent=2));print('Report:',out);raise SystemExit(2 if res['status']=='blocked' else 0)
