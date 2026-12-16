"""Deterministic explicit-clause control, using the existing grounded parser.
This is not an LLM and not a general-purpose job listing extractor.
"""
import argparse, hashlib, json, time
from pathlib import Path
import grounded_facts as gf
import llm_evaluation as ev


def extract(text):
    parts = gf.spans(text)
    selected = {f: next((i for i, p in enumerate(parts, 1)
                         if gf.parse_fact(f, p) is not None), 0)
                for f in gf.FIELDS}
    output, rejected = gf.compile_selection(text, selected)
    return output.model_dump(), {'selection': selected, 'rejected': rejected}


def run():
    raw = ev.DATA.read_bytes(); data = json.loads(raw); rows = []
    for c in data['cases']:
        if c['task'] != 'facts': continue
        expected = ev.normalized(c, c['gold'], data['as_of'])
        start = time.perf_counter()
        proposal, trace = extract(c['text'])
        actual = ev.normalized(c, proposal, data['as_of'])
        rows.append(dict(id=c['id'], task='facts', expected=expected, actual=actual,
                         valid=True, exact=actual == expected, proposal=proposal,
                         trace=trace, ms=round((time.perf_counter()-start)*1000, 3)))
    return dict(provider='deterministic', variant='explicit-clause-control',
                dataset_sha256=hashlib.sha256(raw).hexdigest(), status='completed',
                scope='Original eight synthetic facts cases; parser developed with knowledge of these cases. Not independent.',
                metrics=ev.summarize(rows), cases=rows)


def compare(control, path):
    report = json.loads(path.read_text())
    if report.get('dataset_sha256') != control['dataset_sha256'] or report.get('status') != 'completed':
        raise ValueError(f'Incompatible or incomplete report: {path}')
    rows = {r['id']: r for r in report['cases'] if r['task'] == 'facts'}
    if set(rows) != {r['id'] for r in control['cases']}: raise ValueError('Facts case IDs differ')
    print(f'\n{path.name}:')
    for c in control['cases']:
        r = rows[c['id']]
        if r['expected'] != c['expected']: raise ValueError('Expected facts differ: '+c['id'])
        if not r['valid']:
            print(c['id'], 'INVALID:', r.get('error','unknown error')); continue
        fields = [k for k,v in r['expected']['facts'].items() if r['actual']['facts'].get(k) != v]
        trace = report.get('traces',{}).get(c['id'],{})
        print(c['id'], 'EXACT' if r['exact'] else 'MISMATCH', 'fields:', fields,
              'decision:', r['actual']['decision'], 'expected:', r['expected']['decision'],
              'selection:', trace.get('selection'), 'rejected:', trace.get('rejected'))


if __name__ == '__main__':
    p = argparse.ArgumentParser(); p.add_argument('--compare', nargs='*', type=Path, default=[])
    p.add_argument('--output', type=Path, default=Path('data/llm_eval_facts_control.json')); a = p.parse_args()
    if a.output.resolve() in {x.resolve() for x in a.compare}: raise SystemExit('Refusing to overwrite comparison report')
    result = run(); a.output.write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k!='cases'},indent=2))
    for path in a.compare: compare(result,path)
    print('Report:', a.output)
