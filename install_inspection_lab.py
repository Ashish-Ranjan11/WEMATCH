from pathlib import Path
p=Path(__file__).with_name('app.py')
if not p.is_file() or not p.with_name('policy_engine.py').is_file(): raise SystemExit('Install Policy Lab first; run from existing wematch root.')
s=p.read_text(); marker='from inspection_routes import router as inspection_router'
if marker not in s: p.write_text(s+'\n'+marker+'\napp.include_router(inspection_router)\n')
print('Inspection Lab registered. Restart server; open /inspection-lab.')
