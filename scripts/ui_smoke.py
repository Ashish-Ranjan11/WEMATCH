"""Offline UI smoke test using real API responses for three preset profiles.

This tests the front end without networking. It does not test a deployed URL.
Install playwright and Chromium separately; set CHROMIUM_PATH if needed.
"""
import os
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from playwright.sync_api import sync_playwright
from fastapi.testclient import TestClient
from app import app
from benchmark import P

client = TestClient(app)
profiles = [P, {**P, 'country': 'US'}, {**P, 'remote_only': False}]
responses = [client.post('/api/rank', json=x).json() for x in profiles]
audit_fixture=client.post('/api/audit',json={'profile':P,'output':[{'id':'ml-us','claims':[{'field':'remote_countries','value':['IN']}]},{'id':'ml-unknown','claims':[{'field':'remote_countries','value':['IN']}]},{'id':'ml-in','claims':[{'field':'paid','value':True}]}]}).json()
public_fixture=client.post('/api/public-rank',json=P).json()
html = (ROOT/'static/index.html').read_text().replace(
    '<link rel="stylesheet" href="/static/styles.css">',
    '<style>' + (ROOT/'static/styles.css').read_text() + '</style>'
).replace('<script src="/static/workbench.js" defer></script>', '')
with sync_playwright() as pw:
    options = {'args': ['--no-sandbox']}
    if os.getenv('CHROMIUM_PATH'):
        options['executable_path'] = os.environ['CHROMIUM_PATH']
    browser = pw.chromium.launch(**options)
    page = browser.new_page(viewport={'width': 1512, 'height': 1050})
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.set_content(html)
    page.evaluate('''(data)=>{window.fetch=async (url,options)=>{
        const p=JSON.parse(options.body);
        return {ok:true,json:async()=>url==='/api/audit'?data[3]:url==='/api/public-rank'?data[4]:data[p.country==="US"?1:p.remote_only?0:2]};
    }}''', responses+[audit_fixture,public_fixture])
    page.add_script_tag(content=(ROOT/'static/workbench.js').read_text())
    page.wait_for_selector('#rows tr')
    assert page.locator('#mrec').inner_text() == '3'
    assert page.locator('#baseval').inner_text() == '4/5'
    assert page.locator('#auditval').inner_text() == '0/5'
    if os.getenv('PREVIEW_PATH'):
        page.screenshot(path=os.environ['PREVIEW_PATH'])
    page.locator('#auditrun').click()
    page.wait_for_function("document.querySelector('#auditfindings').textContent.includes('contradicted')")
    assert 'BLOCK' in page.locator('#auditfindings').inner_text()
    page.locator('#publicrun').click()
    page.wait_for_function("document.querySelector('#publicfindings').textContent.includes('the host agent')")
    assert page.locator('#publicfindings a').count()==4
    page.locator('#pin').click()
    page.locator('[data-preset=us]').click()
    page.wait_for_function("document.querySelector('#runlabel').textContent.includes('Run 02')")
    page.get_by_role('button', name='Inspect ML Engineering Intern, ml-us', exact=True).click()
    assert 'Pinned run: Excluded → Recommend' in page.locator('#detail').inner_text()
    page.locator('[data-filter=verify]').click()
    assert page.locator('#rows tr').count() > 0
    assert page.locator('#rows .status:not(.verify)').count() == 0
    with page.expect_download() as download:
        page.locator('#export').click()
    assert download.value.suggested_filename == 'wematch-audit.json'
    assert not errors, errors
    page.set_viewport_size({'width': 390, 'height': 844})
    assert page.evaluate('document.documentElement.scrollWidth') <= 390
    browser.close()
print('PASS: offline browser smoke test of metrics, pin, compare, inspect, filter, export and mobile width.')
