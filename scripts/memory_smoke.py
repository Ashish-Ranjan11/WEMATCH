"""Browser smoke with real FastAPI TestClient responses bridged into an offline browser."""
import os,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright
from app import app
client=TestClient(app)
with sync_playwright() as p:
    opts={'args':['--no-sandbox']}
    if os.environ.get('CHROMIUM_PATH'):opts['executable_path']=os.environ['CHROMIUM_PATH']
    browser=p.chromium.launch(**opts);page=browser.new_page(viewport={'width':1440,'height':1000});errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    def request(path,body):
        response=client.post(path,json=body) if body is not None else client.get(path)
        return {'ok':response.is_success,'data':response.json()}
    page.expose_function('testRequest',request)
    html=(ROOT/'static/memory.html').read_text()
    for css in ('styles.css','memory.css'):
        html=html.replace(f'<link rel="stylesheet" href="/static/{css}">','<style>'+(ROOT/'static'/css).read_text()+'</style>')
    html=html.replace('<script src="/static/memory.js" defer></script>','')
    page.set_content(html)
    page.evaluate("() => {window.fetch=async (path,opts)=>{const r=await window.testRequest(path,opts?.body?JSON.parse(opts.body):null);return {ok:r.ok,json:async()=>r.data}}}")
    page.add_script_tag(content=(ROOT/'static/memory.js').read_text());page.wait_for_function("document.querySelector('#profile').textContent.includes('US')")
    page.click('#next');page.click('#propose');page.get_by_role('button',name='Confirm all edits').wait_for();assert 'US' in page.locator('#profile').inner_text();page.get_by_role('button',name='Confirm all edits').click();page.wait_for_function("document.querySelector('#profile').textContent.includes('IN') && document.querySelector('#stale').textContent==='2'");assert page.locator('#fresh').inner_text()=='0'
    if os.environ.get('PREVIEW_PATH'):page.screenshot(path=os.environ['PREVIEW_PATH'],full_page=True)
    page.click('#next');page.click('#propose');page.get_by_role('button',name='Reject proposal').click();assert 'Proposal rejected' in page.locator('#dialog').inner_text();assert 'paid_only' not in page.locator('#ledger').inner_text()
    with page.expect_download() as download:page.click('#export')
    assert download.value.suggested_filename=='wematch-memory-replay.json';page.click('#undo');page.wait_for_function("document.querySelector('#profile').textContent.includes('US')")
    page.set_viewport_size({'width':390,'height':844});assert page.evaluate('document.documentElement.scrollWidth')<=390
    assert not errors,errors;browser.close()
print('Memory lab browser smoke passed')
