"""Small, hand-labeled regression fixture; not an estimate of production quality."""
import json
from pathlib import Path
from matcher import rank
ROOT=Path(__file__).parent
JOBS=json.loads((ROOT/'data/jobs.json').read_text())
P=dict(intent='AI machine learning backend engineering',skills=['python','pytorch','fastapi','sql','docker'],remote_only=True,country='IN',paid_only=True,graduation_year=2028,earliest_start='2027-06-01',excluded_domains=['fintech'])
# Independently declared expected outcomes for the constructed scenarios.
expected={'ml-in':'eligible','ml-us':'excluded','ml-unknown':'verify','ml-unpaid':'excluded','backend':'eligible','onsite':'excluded','grad':'excluded','early':'excluded','fintech':'excluded','voice':'eligible','pay-unknown':'verify','start-unknown':'verify','sales':'eligible','mode-unknown':'verify','grad-unknown':'verify'}
def run():
    results=rank(P,JOBS); baseline=sorted(results,key=lambda r:(-r['baseline'],r['id']))
    def metrics(rows):
        top=rows[:5]; return {'top5_conflicts':sum(expected[r['id']]=='excluded' for r in top),'top5_unknown':sum(expected[r['id']]=='verify' for r in top),'top5_eligible':sum(expected[r['id']]=='eligible' for r in top),'top5_ids':[r['id'] for r in top]}
    # In production only eligible jobs above a provisional relevance floor are auto-recommended; verification queue is separate.
    return {'dataset':'15 constructed synthetic jobs; regression only','decision_accuracy':sum(expected[r['id']]==r['decision'] for r in results)/len(results),'lexical_baseline':metrics(baseline),'constraint_aware_order':metrics(results),'auto_recommendation_ids':[r['id'] for r in results if r['recommendable']]}
if __name__=='__main__':
    out=run();print(json.dumps(out,indent=2));(ROOT/'data/benchmark_results.json').write_text(json.dumps(out,indent=2)+'\n')
