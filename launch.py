"""Launch one persistent, local synthetic workspace. Never overwrites existing data."""
import argparse, os
from pathlib import Path
from workspace_seed import seed

def main():
    p=argparse.ArgumentParser();p.add_argument('--data-dir',type=Path,default=Path.home()/'.wematch'/'demo');p.add_argument('--port',type=int,default=8001);a=p.parse_args()
    d=a.data_dir.expanduser().resolve();d.mkdir(parents=True,exist_ok=True)
    names={'WEMATCH_LIFECYCLE_DB':'identity','WEMATCH_FEEDBACK_DB':'feedback','WEMATCH_HISTORY_DB':'history','WEMATCH_OPERATIONAL_DB':'reviews'}
    if not any(d.iterdir()):seed(d)
    elif not all((d/(n+'.sqlite')).is_file() for n in names.values()):raise SystemExit('Data directory is incomplete; choose a new empty --data-dir.')
    for env,n in names.items():os.environ[env]=str(d/(n+'.sqlite'))
    os.environ.setdefault('WEMATCH_SEMANTIC_ADAPTER','compact')
    import uvicorn
    uvicorn.run('app:app',host='127.0.0.1',port=a.port)
if __name__=='__main__':main()
