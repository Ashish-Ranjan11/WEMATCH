"""Audit frozen explicit-fact parser and inspect actual saved LLM outputs."""
import argparse
import hashlib
import json
import time
from pathlib import Path
from collections import Counter
from fact_control import extract
from fact_review_gate import assess
from temporal_engine import Snapshot, Floors, decision

ROOT = Path(__file__).resolve().parent

def run():
    raw = (ROOT/'data/facts_robustness_cases.json').read_bytes()
    data = json.loads(raw)
    rows = []
    for c in data['cases']:
        start = time.perf_counter()
        proposal, trace = extract(c['text'])
        s = Snapshot(listing_id=c['id'], title='Synthetic internship', observed_at=data['as_of']+'T00:00:00+00:00', source='synthetic:'+c['id'], origin='synthetic', text=c['text'], **proposal)
        actual = decision(s.facts, Floors(), data['as_of'])['decision']
        guarded=assess(c['text'],data['as_of']); rows.append({**c, 'guarded':guarded['decision'], 'guard_trace':guarded, 'actual':actual, 'exact':actual==c['expected'], 'false_eligible':actual=='pass' and c['expected']!='pass', 'proposal':proposal, 'trace':trace,'ms':round((time.perf_counter()-start)*1000,3)})
    return {'scope':data['scope'],'dataset_sha256':hashlib.sha256(raw).hexdigest(),'parser':'frozen explicit-clause-control','metrics':{'cases':len(rows),'exact_decisions':sum(r['exact'] for r in rows),'false_eligible':sum(r['false_eligible'] for r in rows),'eligible_retained':sum(r['actual']=='pass' and r['expected']=='pass' for r in rows),'eligible_cases':sum(r['expected']=='pass' for r in rows),'guarded_exact_decisions':sum(r['guarded']==r['expected'] for r in rows),'guarded_false_eligible':sum(r['guarded']=='pass' and r['expected']!='pass' for r in rows),'guarded_eligible_retained':sum(r['guarded']=='pass' and r['expected']=='pass' for r in rows)},'cases':rows}

def inspect_report(path):
    report=json.loads(path.read_text())
    raw=(ROOT/'data/llm_eval_cases.json').read_bytes()
    if report.get('status')!='completed' or report.get('dataset_sha256')!=hashlib.sha256(raw).hexdigest():
        raise ValueError('Incomplete report or wrong frozen dataset: '+str(path))
    source={c['id']:c for c in json.loads(raw)['cases']}
    if len(report['cases'])!=len(source) or {r['id'] for r in report['cases']}!=set(source):
        raise ValueError('Report case set differs')
    failures=[]
    for r in report['cases']:
        if r['task']=='facts' or r['exact']: continue
        failures.append({'id':r['id'],'task':r['task'],'text':source[r['id']]['text'],'before':source[r['id']].get('before'),'expected':r['expected'],'actual':r.get('actual'),'proposal':r.get('proposal'),'error':r.get('error'),'valid':r['valid']})
    return {'model':report.get('model'),'dataset_sha256':report['dataset_sha256'],'failures':failures,'failure_counts':dict(Counter(r['task'] for r in failures))}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--llm-report',type=Path);a=p.parse_args()
    result=run();out=ROOT/'data/facts_robustness_results.json';out.write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n')
    print(json.dumps(result['metrics'],indent=2))
    for r in result['cases']:
        print(r['id'],r['expected'],'->',r['actual'],'-> guarded:',r['guarded'], 'FALSE ELIGIBLE' if r['false_eligible'] else 'OK' if r['exact'] else 'MISMATCH')
    print('Report:',out)
    if a.llm_report:
        errors=inspect_report(a.llm_report); dest=ROOT/'data/llm_remaining_failures.json';dest.write_text(json.dumps(errors,indent=2,ensure_ascii=False)+'\n');print('Remaining LLM failures:',errors['failure_counts']);print('Report:',dest)
