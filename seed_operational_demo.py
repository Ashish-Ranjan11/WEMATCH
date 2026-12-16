"""Create a fresh isolated synthetic demonstration; never overwrite existing records."""
import argparse, json
from pathlib import Path
from operational_benchmark import exercise
p=argparse.ArgumentParser();p.add_argument('directory',type=Path);args=p.parse_args();d=args.directory.resolve();d.mkdir(parents=True,exist_ok=True)
if any(d.iterdir()):p.error('Choose a new empty directory; existing data will not be overwritten.')
r=exercise(d);(d/'results.json').write_text(json.dumps(r,indent=2));print('Synthetic scenario seeded. Use these environment variables:')
import shlex
for name,key in [('WEMATCH_LIFECYCLE_DB','identity'),('WEMATCH_FEEDBACK_DB','feedback'),('WEMATCH_HISTORY_DB','history'),('WEMATCH_OPERATIONAL_DB','reviews')]:print(f'export {name}={shlex.quote(str(d/(key+".sqlite")))}')
