"""Provider-independent candidate recommendation audit. No access to host-agent systems."""
from collections import Counter
from math import log2
from matcher import evaluate, rank


def apply_updates(profile, updates):
    """Explicit structured preference edits; omitted fields survive, null clears optional fields."""
    result = dict(profile)
    for patch in updates:
        result.update(patch)
    return result


def audit_output(profile, jobs, output):
    """Audit a supplied ranked list and structured factual claims against a snapshot.

    Does not verify free-form natural language; exact field/value provenance only.
    Unknown evidence is not a confirmed falsehood.
    """
    by_id = {j['id']: j for j in jobs}
    if len(by_id) != len(jobs):
        raise ValueError('Duplicate listing IDs in snapshot')
    findings, seen = [], set()
    for item in output:
        jid = item['id']
        if jid in seen:
            findings.append({'id': jid, 'kind': 'duplicate', 'claims': []})
            continue
        seen.add(jid)
        if jid not in by_id:
            findings.append({'id': jid, 'kind': 'missing_listing', 'claims': []})
            continue
        job = by_id[jid]
        result = evaluate(profile, job)
        checks = []
        for claim in item.get('claims', []):
            field, value = claim['field'], claim['value']
            actual = job.get(field)
            if field not in {'mode','paid','remote_countries','graduation_years','start_date','domain','skills'}:
                verdict = 'unsupported_field'
            elif actual is None:
                verdict = 'unknown'
            elif isinstance(actual, list) and isinstance(value, list):
                verdict = 'supported' if all(isinstance(v,(str,int)) and not isinstance(v,bool) for v in value) and set(value)==set(actual) else 'contradicted'
            else:
                verdict = 'supported' if type(value) is type(actual) and value==actual else 'contradicted'
            checks.append(dict(field=field, claim=value, observed=actual, verdict=verdict))
        findings.append(dict(id=jid,kind=result['decision'],checks=result['checks'],claims=checks))
    c = Counter(x['kind'] for x in findings)
    claims = Counter(x['verdict'] for row in findings for x in row['claims'])
    return {'findings':findings,'decision_counts':dict(c),'claim_counts':dict(claims),
            'release_gate_pass': all(x['kind']=='eligible' and all(y['verdict']=='supported' for y in x['claims']) for x in findings),
            'scope':'Structured claims and configured constraints only; not a natural-language fact checker.'}


def rank_metrics(ids, gold, k=5):
    """Independent relevance labels 0..3; duplicates earn no additional gain."""
    seen=set(); gains=[]
    for jid in ids[:k]:
        gains.append(gold.get(jid,0) if jid not in seen else 0); seen.add(jid)
    dcg=lambda a:sum((2**r-1)/log2(i+2) for i,r in enumerate(a))
    ideal=dcg(sorted(gold.values(),reverse=True)[:k])
    relevant={j for j,v in gold.items() if v>0}
    return {'ndcg_at_k':dcg(gains)/ideal if ideal else None,'recall_at_k':len(seen&relevant)/len(relevant) if relevant else None,'returned':len(gains)}
