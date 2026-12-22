"""Compare retrieval methods on fixed, synthetic, manually labelled queries."""
import argparse, json, time
from pathlib import Path
from statistics import mean
from semantic import load_encoder, retrieve, MODEL
from qa import rank_metrics
ROOT = Path(__file__).parent


def run(encoder, model_name):
    fixture = json.loads((ROOT/'data/semantic_cases.json').read_text())
    jobs, cases = fixture['jobs'], fixture['queries']
    records = []
    for case in cases:
        t = time.perf_counter()
        methods = retrieve(case['profile'], jobs, encoder)
        elapsed = (time.perf_counter()-t)*1000
        for name, rows in methods.items():
            top = rows[:5]
            # Compare methods against the same relevance-and-eligibility target.
            scores = rank_metrics([r['id'] for r in top], case['gold'], 5)
            records.append(dict(query=case['id'], method=name, **scores,
                conflicts=sum(r['decision']=='excluded' for r in top),
                unknown=sum(r['decision']=='verify' for r in top),
                ids=[r['id'] for r in top]))
        records[-1]['all_methods_runtime_ms'] = round(elapsed,2)
    summary = {}
    for method in ('lexical','semantic','hybrid','verified_hybrid'):
        rows = [r for r in records if r['method']==method]
        summary[method] = {k: round(mean(r[k] for r in rows),5) for k in ('ndcg_at_k','recall_at_k','conflicts','unknown','returned')}
    return {'model': model_name, 'jobs':len(jobs),'queries':len(cases),'mean_metrics':summary,'per_query':records,
        'limitations':'Constructed synthetic descriptions and manually assigned relevance labels; not independent validation or host-agent output. Verified hybrid removes unknown/conflicting jobs but does not guarantee relevance. Runtime includes all four methods together and excludes model loading.'}

if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('--model', default=MODEL); args = parser.parse_args()
    results=run(load_encoder(args.model), args.model)
    (ROOT/'data/semantic_results.json').write_text(json.dumps(results,indent=2)+'\n')
    print(json.dumps({k:v for k,v in results.items() if k!='per_query'},indent=2))
