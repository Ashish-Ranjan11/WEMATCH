"""Offline UI smoke tests using real API responses.

    python scripts/ui_smoke.py            # both checks
    python scripts/ui_smoke.py home       # only the home page Rectify panel
    python scripts/ui_smoke.py workbench  # only the old workbench

Each page gets real responses from the app through TestClient, served to
the browser from memory, so nothing goes over the network. It does not test a
deployed URL. Install playwright and Chromium separately; set CHROMIUM_PATH
if needed.
"""
import json
import os
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault('WEMATCH_COLLECT', '0')
from playwright.sync_api import sync_playwright
from fastapi.testclient import TestClient


def launch(pw):
    options = {'args': ['--no-sandbox']}
    if os.getenv('CHROMIUM_PATH'):
        options['executable_path'] = os.environ['CHROMIUM_PATH']
    return pw.chromium.launch(**options)


def serve_home(page, html, responses):
    """Serve the home page and the recorded API answers on a fake origin.
    An audit with no items gets the same 422 shape FastAPI would send."""
    def handle(route):
        request = route.request
        path = request.url.split('://', 1)[1].split('/', 1)[1].split('?')[0]
        path = '/' + path
        if path == '/':
            return route.fulfill(status=200, content_type='text/html', body=html)
        if path == '/v1/audit' and request.post_data:
            body = json.loads(request.post_data)
            if isinstance(body.get('items'), list) and not body['items']:
                return route.fulfill(status=422, content_type='application/json', body=json.dumps(
                    {'detail': [{'type': 'too_short', 'loc': ['body', 'items'], 'msg': 'List should have at least 1 item'}]}))
            if 'candiate_id' in body:
                return route.fulfill(status=422, content_type='application/json', body=json.dumps(
                    {'detail': [{'type': 'extra_forbidden', 'loc': ['body', 'candiate_id'],
                                 'msg': 'Extra inputs are not permitted', 'input': 'c1'}]}))
        if path in responses:
            return route.fulfill(status=200, content_type='application/json', body=json.dumps(responses[path]))
        return route.fulfill(status=404, body='')
    page.route('**/*', handle)
    page.goto('http://wematch.test/')


ERROR_LABELS = {'harmful': 'harmful', 'unflagged': 'unflagged', 'missed': 'missed',
                'claim_contradicted': 'wrong claim', 'claim_unsupported': 'unsupported claim'}


def home_rectify():
    from pitch_app import app as site
    client = TestClient(site)
    sample = client.get('/v1/sample').json()
    audit_request = client.get('/v1/audit/sample').json()
    audit = client.post('/v1/audit', json=audit_request)
    assert audit.status_code == 200, audit.text
    responses = {
        '/v1/sample': sample,
        '/v1/evaluate': client.post('/v1/evaluate', json=sample).json(),
        '/v1/search': client.post('/v1/search', json={'query': 'ml', 'limit': 12}).json(),
        '/v1/listings/stats': {'listings': 10, 'last_collected': None},
        '/v1/audit/sample': audit_request,
        '/v1/audit': audit.json(),
    }
    summary = responses['/v1/audit']['summary']
    corrections = responses['/v1/audit']['corrections']
    html = (ROOT/'static/home.html').read_text()
    with sync_playwright() as pw:
        browser = launch(pw)
        page = browser.new_page(viewport={'width': 1400, 'height': 1000})
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        serve_home(page, html, responses)
        page.wait_for_selector('#rectify-fixes .job')
        # one card per job, one line per mistake inside it
        assert page.locator('#rectify-fixes .job').count() == len({c['opportunity_id'] for c in corrections})
        assert page.locator('#rectify-fixes .fix-line').count() == len(corrections)
        should = page.locator('#rectify-fixes .should').inner_text()
        for item in responses['/v1/audit'].get('corrected_list') or []:
            assert (item.get('title') or item['id']) in should, item
        tally = page.locator('#rectify-summary').inner_text()
        assert str(summary['items_audited']) in tally and 'harmful' in tally
        fixes = page.locator('#rectify-fixes').inner_text()
        for c in corrections:
            assert ERROR_LABELS[c['error']] in fixes, c['error']
        if any(e.get('source') == 'model' for c in corrections for e in c.get('evidence') or []):
            assert 'read by model' in fixes
        for gap in responses['/v1/audit'].get('policy_gaps') or []:
            assert gap['user_said'] in fixes
        agent = page.locator('#rectify-agent').inner_text()
        for item in audit_request['items']:
            assert (item.get('title') or item['id']) in agent
        assert json.loads(page.locator('#rectify-input').input_value()) == audit_request
        # a bad paste is caught before anything is sent
        page.fill('#rectify-input', '{not json')
        page.click('#rectify-run')
        assert "isn't valid JSON" in page.locator('#rectify-meta').inner_text()
        assert page.locator('#rectify-fixes .job').count() == 0, 'old results stay under an error'
        # an empty list is caught here, in words, and old results are gone
        page.fill('#rectify-input', json.dumps(audit_request))
        page.click('#rectify-run')
        page.wait_for_selector('#rectify-fixes .job')
        page.fill('#rectify-input', '{"items": []}')
        page.click('#rectify-run')
        assert 'Add at least one item to check' in page.locator('#rectify-meta').inner_text()
        assert page.locator('#rectify-fixes .job').count() == 0
        assert page.locator('#rectify-summary').inner_text().strip() == ''
        # a body the API turns down: the friendly reason, and the old results cleared
        page.fill('#rectify-input', json.dumps(audit_request))
        page.click('#rectify-run')
        page.wait_for_selector('#rectify-fixes .job')
        page.fill('#rectify-input', json.dumps({**audit_request, 'candiate_id': 'c1'}))
        page.click('#rectify-run')
        page.wait_for_function("document.querySelector('#rectify-meta').textContent.includes(\"couldn't run\")")
        meta = page.locator('#rectify-meta').inner_text()
        assert "candiate_id isn't a field the audit knows" in meta and 'Extra inputs' not in meta, meta
        assert page.locator('#rectify-fixes .job').count() == 0
        # the sample card: a blocked row says what blocks it, never a fit reason
        card = page.locator('#preview-body').inner_text()
        blocked = [d for d in responses['/v1/evaluate']['decisions'] if d['decision'] == 'excluded']
        for d in blocked:
            assert d['conflicts'][0] in card, d['title']
        # demo: empty search, a search nothing matched (new server: []), and an
        # older server that hands back everything when no word matches
        page.click('#go')
        assert 'Type what the student is looking for' in page.locator('#search-meta').inner_text()
        assert page.locator('#results .result').count() == 0
        empty = {**responses['/v1/search'], 'decisions': [], 'deliver': [], 'searched': 10}
        everything = {**responses['/v1/evaluate'], 'searched': 10,
                      'decisions': [{**d, 'host_rank': i + 1} for i, d in enumerate(responses['/v1/evaluate']['decisions'])]}
        for reply in (empty, everything):
            page.unroute('**/v1/search')
            body = json.dumps(reply)
            page.route('**/v1/search', lambda route, *_, body=body: route.fulfill(
                status=200, content_type='application/json', body=body))
            page.fill('#q', 'asdfgh qwerty zzz')
            page.click('#go')
            page.wait_for_function("document.querySelector('#search-meta').textContent.includes('No listings matched')")
            assert page.locator('#results .result').count() == 0
            assert page.locator('#tally').inner_text().strip() == ''
        page.fill('#q', 'ML internship')
        page.click('#go')
        page.wait_for_selector('#results .result')
        assert not errors, errors
        # a 429 reads as busy, not as a cold start
        page.unroute('**/*')
        page.route('**/v1/audit', lambda route: route.fulfill(status=429, content_type='application/json',
                   headers={'Retry-After': '3'}, body=json.dumps({'detail': 'Too many requests, try again in 3 seconds'})))
        page.fill('#rectify-input', json.dumps(audit_request))
        page.click('#rectify-run')
        page.wait_for_function("document.querySelector('#rectify-meta').textContent.includes('Too many requests')")
        assert 'waking' not in page.locator('#rectify-meta').inner_text()
        page.set_viewport_size({'width': 390, 'height': 844})
        assert page.evaluate('document.documentElement.scrollWidth') <= 390
        browser.close()
    print('PASS: home Rectify panel renders the sample audit, handles bad input and fits a phone.')


def workbench():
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
        browser = launch(pw)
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
        # a 429 reads as busy, not as a cold start
        page.unroute('**/*')
        page.route('**/v1/audit', lambda route: route.fulfill(status=429, content_type='application/json',
                   headers={'Retry-After': '3'}, body=json.dumps({'detail': 'Too many requests, try again in 3 seconds'})))
        page.fill('#rectify-input', json.dumps(audit_request))
        page.click('#rectify-run')
        page.wait_for_function("document.querySelector('#rectify-meta').textContent.includes('Too many requests')")
        assert 'waking' not in page.locator('#rectify-meta').inner_text()
        page.set_viewport_size({'width': 390, 'height': 844})
        assert page.evaluate('document.documentElement.scrollWidth') <= 390
        browser.close()
    print('PASS: offline browser smoke test of metrics, pin, compare, inspect, filter, export and mobile width.')


if __name__ == '__main__':
    which = sys.argv[1] if len(sys.argv) > 1 else 'all'
    if which in ('all', 'home'):
        home_rectify()
    if which in ('all', 'workbench'):
        workbench()
