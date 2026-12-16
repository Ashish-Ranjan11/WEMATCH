from pathlib import Path
p=Path(__file__).with_name('app.py')
if not p.exists() or not p.with_name('inspection_engine.py').exists():raise SystemExit('Install Incident Lab first, then run in project root.')
s=p.read_text(); marker='from temporal_routes import router as temporal_router'
if marker not in s:p.write_text(s+'\n'+marker+'\napp.include_router(temporal_router)\n')
g=p.with_name('.gitignore'); text=g.read_text() if g.exists() else ''
if 'data/listing_history.sqlite3' not in text:g.write_text(text+'\ndata/listing_history.sqlite3*\n')
print('Timeline Lab registered: /timeline-lab')
