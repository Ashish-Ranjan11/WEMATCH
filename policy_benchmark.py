import json
from pathlib import Path
from policy_engine import Policy, Job, evaluate_all
root=Path(__file__).parent
fixtures=json.loads((root/'data/policy_cases.json').read_text())
expected={'observed':{'evnek':'excluded','quasys':'pass','ums':'pass','fortune':'verify','monday':'verify','navi':'pass','vaiu':'verify','pradrix':'verify'},'synthetic':{'onsite-ok':'pass','onsite-wrong-month':'excluded','onsite-short':'excluded','onsite-visa-unknown':'verify','remote-now':'pass','remote-unpaid-research':'manual','remote-unpaid-industry':'excluded','remote-us':'excluded'}}
report={}
for group,jobs in fixtures.items():
    result=evaluate_all(Policy(),[Job.model_validate(j) for j in jobs]); actual={r['id']:r['decision'] for r in result['results']}
    report[group]={'counts':result['counts'],'matches':sum(actual.get(k)==v for k,v in expected[group].items()),'total':len(expected[group]),'actual':actual}
report['limitations']='Transcript-derived facts are unverified snapshots. Synthetic labels encode specified policy. No live host-agent integration or live LLM used; no general eligibility claim.'
(root/'data/policy_results.json').write_text(json.dumps(report,indent=2))
print(json.dumps(report,indent=2))
