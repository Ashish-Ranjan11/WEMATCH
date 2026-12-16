from pathlib import Path
p=Path(__file__).with_name('app.py')
if not p.exists() or not p.with_name('inspection_engine.py').exists():raise SystemExit('Install Incident Lab first.')
s=p.read_text(); marker='from lifecycle_routes import router as lifecycle_router'
if marker not in s:p.write_text(s+'\n'+marker+'\napp.include_router(lifecycle_router)\n')
g=p.with_name('.gitignore');text=g.read_text() if g.exists() else ''
if 'data/vacancy_lifecycle.sqlite3' not in text:g.write_text(text+'\ndata/vacancy_lifecycle.sqlite3*\n')
print('Lifecycle Lab: /lifecycle-lab')
