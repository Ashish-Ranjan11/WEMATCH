from pathlib import Path
p=Path(__file__).with_name('app.py')
if not p.is_file(): raise SystemExit('Run from the existing wematch project root containing app.py')
s=p.read_text(); marker='from policy_routes import router as policy_router'
if marker not in s:
    p.write_text(s+'\n# Conditional opportunity policy workbench\n'+marker+'\napp.include_router(policy_router)\n')
print('Policy Lab registered. Restart the server and open /policy-lab.')
