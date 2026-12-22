"""Replay scripted proposals, or evaluate actual local-model proposals in shadow mode."""
import argparse,json,time
from pathlib import Path
from memory_agent import Proposal,Event,compare,replay,ollama_propose,validate_proposal
ROOT=Path(__file__).parent

def run(provider='fixture'):
    cases=json.loads((ROOT/'data/memory_cases.json').read_text()); jobs=json.loads((ROOT/'data/jobs.json').read_text())
    initial=cases['initial']; events=[]; gold_events=[]; rows=[]
    for case in cases['cases']:
        start=time.perf_counter(); message=case['message']; gold=Proposal.model_validate(case['proposal'])
        profile=replay(initial,events)
        actual=gold if provider=='fixture' else ollama_propose(message,profile)
        validate_proposal(message,actual)
        if gold.edits: gold_events.append(Event(message=message,edits=gold.edits,origin='fixture'))
        if actual.edits: events.append(Event(message=message,edits=actual.edits,origin=provider))
        result=compare(initial,events,jobs)
        expected_profile=replay(initial,gold_events)
        states={x['id']:x['decision'] for x in result['results']}
        checks={jid:states[jid]==decision for key,decision in [('must_exclude','excluded'),('must_verify','verify'),('must_eligible','eligible')] for jid in case.get(key,[])}
        rows.append({'message':message,'state_exact':result['profile']==expected_profile,'checks':checks,'clarification_expected':bool(gold.clarification),'clarification_actual':bool(actual.clarification),'stale_conflicts':result['stale']['conflicts'] if actual.edits else 0,'fresh_conflicts':result['fresh']['conflicts'],'proposal':actual.model_dump(),'ms':round((time.perf_counter()-start)*1000,2)})
    return {'provider':provider,'turns':len(rows),'exact_state_turns':sum(r['state_exact'] for r in rows),'policy_checks_passed':sum(sum(r['checks'].values()) for r in rows),'policy_checks_total':sum(len(r['checks']) for r in rows),'clarification_matches':sum(r['clarification_expected']==r['clarification_actual'] for r in rows),'stale_conflicts_across_edits':sum(r['stale_conflicts'] for r in rows),'fresh_conflicts_across_turns':sum(r['fresh_conflicts'] for r in rows),'rows':rows,'limitations':'Authored demonstration scenarios; fixture proposals are scripted and do not measure LLM extraction. Ollama mode simulates accepting every model edit for evaluation only, not the interactive confirmation workflow. No real candidate or host-agent data.'}
if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--provider',choices=['fixture','ollama'],default='fixture'); args=p.parse_args(); result=run(args.provider); (ROOT/'data'/f'memory_results_{args.provider}.json').write_text(json.dumps(result,indent=2)); print(json.dumps(result,indent=2))
