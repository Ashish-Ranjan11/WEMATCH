"""Read-only synthetic demonstration. Does not mount private workbench routes."""
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime, timezone
from fastapi import FastAPI
from fastapi.responses import FileResponse
from operational_benchmark import exercise
from operational import Operational
from temporal_engine import Snapshot
from lifecycle_engine import Duties
from founder_replay import extended_replay
from delivery_demo import Controls, run as delivery_run

app = FastAPI(title='WEMATCH | Public engineering demo', docs_url=None, redoc_url=None, openapi_url=None)
ROOT = Path(__file__).resolve().parent

@lru_cache(maxsize=1)
def replay():
    with TemporaryDirectory() as path:
        p=Path(path); result=exercise(p)
        engine=Operational(*(p/f'{x}.sqlite' for x in ('identity','feedback','history','reviews')))
        r=result['after']['recommendations'][0]; key=r['sources'][0]['key']
        snap=Snapshot.model_validate(engine.history.history(key)[-1]); duties=Duties.model_validate(r['sources'][0]['duties'])
        correction='Update: we have stopped accepting applications.'
        s=snap.model_copy(update={'text':snap.text+'. '+correction,'observed_at':datetime.now(timezone.utc).isoformat()})
        engine.approve_evidence(key,s,duties,True)
        latest=engine.rank('demo',datetime.now(timezone.utc)); guarded=next(x for x in latest['results'] if x['vacancy']==r['vacancy'])
        return {'scope':result['scope'],'transitions':result['transitions'],'before':result['before']['counts'],'after':result['after']['counts'],'correct':result['correct'],'total':result['total'], 'guard':{'before':r['state'],'after':guarded['state'],'new_text':correction,'trace':guarded['sources'][0]['evidence_guard']},'extended':extended_replay(),'limitations':['Synthetic controlled replay; no access to host-agent internals or live listings.','Live Qwen semantic interpretation remains imperfect; reviewed data is used in this demo.','Monitoring uses mocked Greenhouse responses here; no public write endpoints, live discovery or notification delivery.']}

@app.get('/')
def page(): return FileResponse(ROOT/'static/delivery.html')

@app.get('/legacy-replay')
def legacy_page(): return FileResponse(ROOT/'static/public_demo.html')

@app.post('/api/delivery/replay')
def delivery(controls:Controls): return delivery_run(controls)

@app.get('/api/replay')
def results(): return replay()

@app.get('/health')
def health(): return {'status':'ok'}

from goal_replay import run as goal_run
@app.get('/api/delivery/goal-replay')
def goal_replay():return goal_run()

from goal_replay import counterfactual
@app.get('/api/delivery/counterfactual')
def what_if():return counterfactual()
