import json,tempfile
from pathlib import Path
from temporal_engine import Snapshot,Floors,Ledger,compare,decision
root=Path(__file__).parent
f=json.loads((root/'data/timeline_cases.json').read_text()); p=Floors(); results=[]
with tempfile.TemporaryDirectory() as d:
    l=Ledger(Path(d)/'history.db')
    for case in f['pairs']:
        a,b=map(Snapshot.model_validate,(case['old'],case['new']));l.append(a);l.append(b)
        r=compare(a,b,p,'2026-12-16'); assert r['after']['decision']==case['expected']; assert len(l.history(a.listing_id))==2
        results.append({'case':case['name'],'expected':case['expected'],'actual':r['after']['decision'],'changes':r['changes']})
report={'synthetic_pairs_passed':len(results),'synthetic_pairs':results,'transcript_current_only':[{'id':s.listing_id,**decision(s.facts,p,'2026-12-16')} for s in map(Snapshot.model_validate,f['observed'])],'limitations':'Only one current transcript-derived snapshot per actual listing; no historical changes established. Synthetic pairs validate declared policy. No live source or LLM used.'}
(root/'data/timeline_results.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))
