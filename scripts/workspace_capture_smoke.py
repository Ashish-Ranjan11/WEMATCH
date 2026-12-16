"""Browser actions backed by real ASGI requests via bridge; no deployed URL."""
import os,tempfile,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from workspace_seed import seed
from app import app
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as d:
    seed(d)
    for env,key in [('WEMATCH_LIFECYCLE_DB','identity'),('WEMATCH_FEEDBACK_DB','feedback'),('WEMATCH_HISTORY_DB','history'),('WEMATCH_OPERATIONAL_DB','reviews')]:os.environ[env]=str(Path(d)/f'{key}.sqlite')
    client=TestClient(app)
    with sync_playwright() as p:
        options={'headless':True,'args':['--no-sandbox','--disable-dev-shm-usage']}
        if os.getenv('CHROMIUM_PATH'):options['executable_path']=os.environ['CHROMIUM_PATH']
        browser=p.chromium.launch(**options)
        page=browser.new_page(viewport={'width':1440,'height':900});errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        def bridge(path,opts):
            response=client.request(opts.get('method','GET'),path,content=opts.get('body'),headers={'content-type':'application/json'} if opts.get('method')=='POST' else {})
            return {'ok':response.is_success,'data':response.json()}
        page.expose_function('localAPI',bridge)
        html=client.get('/workspace').text.replace('<script>','<script>window.fetch=async(path,opts={})=>{const r=await window.localAPI(path,opts);return {ok:r.ok,json:async()=>r.data}};</script><script>',1)
        page.set_content(html);page.get_by_text('Policy r1').wait_for()
        row=page.locator('[data-job]').filter(has_text='Platform Engineering Intern')
        row.click();assert 'eligible' in row.locator('.status').inner_text()
        page.get_by_role('button',name='Capture source update').click()
        original=page.locator('#updatedSource').input_value();page.locator('#updatedSource').fill(original.replace('25000','5000'))
        page.locator('#captureConfirm').check();page.get_by_role('button',name='Capture update and revalidate').click()
        page.get_by_role('button',name='Review extracted changes').click()
        page.locator('#reviewDuty').select_option('technical_engineering');page.locator('#reviewQuotes').fill('Build model deployment software.\nRequisition s303.')
        page.locator('#reviewApproval').check();assert 'verify' in row.locator('.status').inner_text()
        if os.getenv('PREVIEW_PATH'):page.screenshot(path=os.environ['PREVIEW_PATH'],full_page=True)
        page.get_by_role('button',name='Approve evidence and rerank').click()
        page.get_by_role('button',name='Capture update and revalidate').wait_for();assert 'excluded' in row.locator('.status').inner_text()
        page.locator('#updatedSource').fill(original);page.locator('#captureConfirm').check();page.get_by_role('button',name='Capture update and revalidate').click()
        page.get_by_role('button',name='Review extracted changes').click();page.locator('#reviewDuty').select_option('technical_engineering');page.locator('#reviewQuotes').fill('Build model deployment software.\nRequisition s303.');page.locator('#reviewApproval').check();page.get_by_role('button',name='Approve evidence and rerank').click();page.get_by_role('button',name='Capture update and revalidate').wait_for();assert 'eligible' in row.locator('.status').inner_text()
        assert not errors,errors
        page.set_viewport_size({'width':390,'height':844});assert page.evaluate('document.documentElement.scrollWidth')<=390
        browser.close()
print('PASS: browser capture, review, exclusion, restoration, mobile width; real ASGI bridge.')
