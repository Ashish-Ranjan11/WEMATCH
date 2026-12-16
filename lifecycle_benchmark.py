from pathlib import Path
import tempfile,json
from lifecycle_engine import Listing,Store,compare
root=Path(__file__).parent
f=[Listing.model_validate(x) for x in json.loads((root/'data/lifecycle_cases.json').read_text())]
with tempfile.TemporaryDirectory() as d:
    s=Store(Path(d)/'lifecycle.db');v=s.register(f[0])['vacancy'];s.set_state('demo',v,'rejected','synthetic test decision',0);s.register(f[1],v,True,'matching fixture requisition');s.register(f[2]);s.register(f[3]);s=Store(s.path)
    rows=s.evaluate('demo'); actual={r['listing']['external_id']:r['suppressed'] for r in rows};expected={'a1':True,'b1':True,'b2':False,'c1':False};assert actual==expected
    report={'expected':expected,'actual':actual,'correct':sum(actual[k]==v for k,v in expected.items()),'candidate_isolation':not any(r['suppressed'] for r in s.evaluate('other')),'identity_comparisons':[compare(f[0],f[i]) for i in [1,2,3]],'limitations':'Constructed identities, human-approved link, local SQLite. No live cross-portal matching, automatic merge, real application, or live LLM evaluation.'}
    assert report['candidate_isolation'];print(json.dumps(report,indent=2));(root/'data/lifecycle_results.json').write_text(json.dumps(report,indent=2)+'\n')
