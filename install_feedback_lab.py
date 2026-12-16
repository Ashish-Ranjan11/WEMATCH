from pathlib import Path
p=Path(__file__).with_name('app.py')
if not p.exists() or not p.with_name('lifecycle_engine.py').exists():raise SystemExit('Install Lifecycle and Timeline Lab first.')
s=p.read_text();marker='from feedback_routes import router as feedback_router'
if marker not in s:p.write_text(s+'\n'+marker+'\napp.include_router(feedback_router)\n')
g=p.with_name('.gitignore');s=g.read_text() if g.exists() else ''
if 'data/feedback.sqlite3' not in s:g.write_text(s+'\ndata/feedback.sqlite3*\n')
print('Feedback Lab: /feedback-lab')
