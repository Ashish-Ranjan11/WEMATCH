import hashlib
import importlib.util
import sys
import types
from pathlib import Path

from fastapi.testclient import TestClient

import security
from pitch_app import app

ROOT = Path(__file__).resolve().parents[1]


def test_home_has_the_rectify_section():
    html = TestClient(app).get("/").text
    for ident in ('id="rectify"', 'id="rectify-agent"', 'id="rectify-fixes"', 'id="rectify-summary"',
                  'id="rectify-input"', 'id="rectify-run"'):
        assert ident in html, ident
    assert 'href="#rectify"' in html
    assert '<label for="rectify-input">' in html
    assert "/v1/audit/sample" in html and '"/v1/audit"' in html
    assert "read by model" in html
    # rectify comes right after the live demo
    assert html.index('id="search"') < html.index('id="rectify"') < html.index('id="integrate"')


def test_home_lists_eight_mcp_tools():
    html = TestClient(app).get("/").text
    assert "<strong>8</strong><span>MCP tools" in html
    assert "audit_agent_output" in html and "guard_upstream_results" in html


def test_rectify_routes_are_public_through_the_site():
    client = TestClient(app)
    sample = client.get("/v1/audit/sample")
    assert sample.status_code == 200
    result = client.post("/v1/audit", json=sample.json())
    assert result.status_code == 200
    assert result.json()["corrections"]


def test_health_reader_comes_from_model_reader(monkeypatch):
    fake = types.ModuleType("model_reader")
    fake.provider_name = lambda: "fixture"
    monkeypatch.setitem(sys.modules, "model_reader", fake)
    assert TestClient(app).get("/health").json()["reader"] == "fixture"


def test_new_key_script_prints_a_working_key(monkeypatch):
    spec = importlib.util.spec_from_file_location("new_key", ROOT / "scripts" / "new_key.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    key, line = mod.new_key("acme")
    assert key.startswith("wm_") and len(key) > 40
    tenant, digest = line.split(":")
    assert tenant == "acme" and digest == hashlib.sha256(key.encode()).hexdigest()
    monkeypatch.setenv("WEMATCH_API_KEYS", line)
    assert security.tenant_for_key(key) == "acme"


def test_deploy_files_name_every_setting_without_values():
    render = (ROOT / "render.yaml").read_text()
    example = (ROOT / ".env.example").read_text()
    readme = (ROOT / "README.md").read_text()
    names = ["DATABASE_URL", "WEMATCH_API_KEYS", "WEMATCH_READER", "WEMATCH_READER_MODEL", "GROQ_API_KEY",
             "GEMINI_API_KEY", "WEMATCH_READER_MAX_CALLS", "WEMATCH_RATE_PUBLIC", "WEMATCH_RATE_KEYED",
             "WEMATCH_RATE_MODEL_PUBLIC", "WEMATCH_RATE_MODEL_KEYED"]
    for name in names:
        assert name in render and name in example and name in readme, name
    assert "plan: free" in render
    for line in example.splitlines():
        if line.startswith(("GROQ_API_KEY", "GEMINI_API_KEY", "DATABASE_URL", "WEMATCH_API_KEYS")):
            assert line.split("=", 1)[1].strip() == "", line


def test_readme_documents_new_endpoints():
    readme = (ROOT / "README.md").read_text()
    for path in ("/v1/audit", "/v1/audit/sample", "/v1/guard/search", "/v1/guard/rows", "/health",
                 "X-API-Key", "audit_agent_output", "guard_upstream_results"):
        assert path in readme, path


def test_ci_runs_both_reader_modes():
    ci = (ROOT / ".github" / "workflows" / "tests.yml").read_text()
    assert "pytest" in ci and "--reader fixture" in ci and "reader_cases.json" in ci
    for name in ("cases.json", "heldout.json", "heldout2.json", "heldout3.json"):
        assert name in ci


# ---- round 2: site copy, docs and examples have to match what the code does

import html as _html
import json
import re


def _pre(page, ident):
    block = re.search(r'<pre id="%s"[^>]*>(.*?)</pre>' % ident, page, re.S).group(1)
    text = _html.unescape(re.sub(r"<[^>]+>", "", block))
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def test_home_response_tab_is_real_output_for_the_rest_example():
    client = TestClient(app)
    page = client.get("/").text
    rest = _pre(page, "code-rest")
    body = json.loads(rest.split("-d '", 1)[1].rsplit("'", 1)[0])
    shown = json.loads(_pre(page, "code-out"))
    real = client.post("/v1/evaluate", json=body).json()
    for key in ("candidate_id", "floors", "summary", "deliver", "next_actions"):
        assert shown[key] == real[key], key
    for d in shown["decisions"]:
        actual = next(x for x in real["decisions"] if x["id"] == d["id"])
        assert {k: actual[k] for k in d} == d


def test_home_copy_is_plain_and_honest():
    page = TestClient(app).get("/").text
    for line in ("Two ways in", "owns the decision", "The layer, live", "intelligence layer",
                 '"Live"', "<th>Blind set</th>"):
        assert line not in page, line
    assert "Blind set, first run" in page
    # a 429 is not a cold start
    assert "Too many requests right now, try again in a few seconds." in page
    assert "e.status===429" in page
    # the count is written as a floor, since it depends on optional numpy
    count = re.search(r'id="test-count">(\d+)\+<', page)
    assert count, "test count should read like 400+"
    readme = (ROOT / "README.md").read_text()
    assert re.search(r"# %s\+ tests" % count.group(1), readme)


def test_chat_widget_copy_and_contrast():
    js = (ROOT / "static" / "case_assets" / "assistant.js").read_text()
    css = (ROOT / "static" / "case_assets" / "assistant.css").read_text()
    for line in ("Recommendation intelligence", "From observation to implementation", "Our approach"):
        assert line not in js, line
    assert "error.status === 429" in js
    suggestion = css[css.index(".wm-suggestion {"):]
    suggestion = suggestion[:suggestion.index("}")]
    assert "color: var(--ink" in suggestion and "font-size: 12px" in suggestion
    # the floating button is replaced by a header button on phones
    assert "wm-header-ask" in js and "wm-header-ask" in css


def test_env_example_lists_every_variable_the_code_reads():
    names = set()
    for path in ROOT.rglob("*.py"):
        if any(part in {"tests", ".venv", "venv", "node_modules"} for part in path.parts):
            continue
        text = path.read_text(errors="ignore")
        names |= set(re.findall(r"""(?:environ\.get|getenv|environ\[|_rate)\(?\s*['"]((?:WEMATCH|GROQ|GEMINI|DATABASE)_[A-Z_]+)['"]""", text))
    example = (ROOT / ".env.example").read_text()
    readme = (ROOT / "README.md").read_text()
    assert "WEMATCH_READER_FIXTURES" in names and "WEMATCH_OLLAMA" in names
    for name in sorted(names):
        assert name in example, name
        assert name in readme, name
    assert "at startup" in example


def test_docs_match_round_two_behaviour():
    integration = (ROOT / "docs" / "integration.md").read_text()
    rectify = (ROOT / "docs" / "rectify.md").read_text()
    for text in ('"floor_source": "default"', "₹10,000", "₹20,000", "ignored", "per tenant",
                 "| 120 |", "Too many requests, try again in", "Retry-After", "require_board_seen"):
        assert text in integration, text
    for text in ("policy_source", "would_fail_stated_constraint", '"title"', '"conflicts"', '"unknowns"',
                 "require_board_seen: false", 'freshness: "unchecked"'):
        assert text in rectify, text
    assert "<however you start" not in rectify and "jobspy-mcp" not in rectify


def test_audit_results_match_the_public_examples():
    results = json.loads((ROOT / "data" / "audit_results.json").read_text())
    public = json.loads((ROOT / "data" / "public_jobs.json").read_text())
    items = public if isinstance(public, list) else public.get("jobs") or public.get("items") or public
    assert results["public_source_pilot"]["count"] == len(items)
    assert "four manually" not in results["limitations"]


def test_no_em_dashes_in_site_prose():
    page = TestClient(app).get("/").text
    page = re.sub(r"<pre.*?</pre>", "", page, flags=re.S)
    page = re.sub(r"<script.*?</script>", "", page, flags=re.S)
    assert "—" not in page


# ---- round 3: demo wording, chat parsing, docs

def test_chat_reads_data_science_as_data_science():
    import chat_brain as brain
    from conversation_assistant import ConversationState
    state = ConversationState()
    delta = brain.parse_turn("remote data science internship, at least 20k, no devops", state)
    assert delta["interests"] == ["data_science"]
    assert delta["exclude_topics"] == ["devops"]
    brain.merge(state, delta)
    chips = brain.profile_chips(state)
    assert "data science" in chips and not any("data engineering" in c for c in chips)
    # still counts as data and ML work when ranking
    row = {"title": "Flat — Data Engineer", "duties": "ETL pipelines and SQL", "track": "software_engineering"}
    assert brain.fit(row, state)[1][0] == "Matches data science"
    # plain "data engineering" is unchanged
    assert brain.parse_turn("data engineering roles", ConversationState())["interests"] == ["data"]


def test_chat_cards_use_the_demo_wording():
    client = TestClient(app)
    r = client.post("/api/assistant/conversation",
                    json={"message": "remote data science internship, at least 20k"}).json()
    assert "data science" in r["profile"]
    words = {c["outcome"] for c in r["cards"]}
    assert words <= {"pass", "check first", "blocked"}
    text = " ".join(x for c in r["cards"] for x in c["conflicts"] + c["unknowns"])
    for engine_label in ("Entire stated range below role floor", "Current application acceptance unconfirmed",
                         "India remote permission unknown", "Monthly pay not quantified"):
        assert engine_label not in text
    assert "verify" not in r["answer"] and "Not a clean send" not in r["answer"]


def test_demo_frames_exclusions_as_its_own_reading():
    html = TestClient(app).get("/").text
    # the engine's "Candidate ruled out X" is rewritten, never shown as the student's rule
    assert "function demoConflict" in html and "count as off-topic here" in html
    assert "Ruled out for this search" not in html
    assert "Passes every check, but the posting doesn't mention" in html
    # backend and ML treat each other the same way
    near = html[html.index("const NEAR="):html.index("};", html.index("const NEAR="))]
    assert '"ml"' not in near.split("backend:")[1].split("]")[0]
    assert "data science" in html


def test_home_copy_is_honest_about_suppression_and_test_sets():
    html = TestClient(app).get("/").text
    assert "never recommended again" not in html and "never come back" not in html
    assert "written separately by AI models" in html
    assert "pick(s)" not in html
    assert '"floors": {"applied_ai": 15000}' in html and "Acme — ML Intern" in html


def test_case_study_has_no_engine_jargon():
    html = TestClient(app).get("/case-study").text
    for word in ("Counterfactual rules", "Hypothetical skills", "Require investigation", "Two-sided fit"):
        assert word not in html, word
    turns = TestClient(app).get("/api/case-study").json()["turns"]
    assert "acknowledged none" not in turns[0]["observed"]
    assert '"goal_recovery.audit":"' in html  # mapped to words before it is shown


def test_docs_define_tracks_and_feedback_rules():
    readme = (ROOT / "README.md").read_text()
    integration = (ROOT / "docs" / "integration.md").read_text()
    rectify = (ROOT / "docs" / "rectify.md").read_text()
    for track in ("ai_research", "applied_ai", "software_engineering", "other"):
        assert f"| `{track}` |" in readme and f"| `{track}` |" in integration
    assert '"floors": {"applied_ai": 15000}' in readme and "ML Intern, Acme" not in readme
    for field in ("rejected_ids", "rejected_fingerprints", "rejected_signatures", "applied_ids"):
        assert field in readme and field in integration
    assert "set_candidate_policy(candidate_id, policy)" in readme
    assert "tenant `public`" in readme and "always runs as tenant `public`" in integration
    assert "Invalid arguments: policy: Field required" in integration
    assert "nothing is saved for that `candidate_id` yet" in rectify


def test_phone_text_is_at_least_12px():
    import re
    css = (ROOT / "static" / "case_assets" / "assistant.css").read_text()
    sizes = [int(x) for x in re.findall(r"font-size:\s*(\d+)px", css)]
    assert min(sizes) >= 12
    html = TestClient(app).get("/").text
    assert ".preview-row small,.preview-footer" in html


# --- phone font sizes -------------------------------------------------------
# A small CSS reader: which selectors end up under 12px on a 390px phone,
# taking media queries and source order into account. It reads both
# font-size and the font shorthand ("font:11px var(--mono)"), which is how
# the presentation's table headers slipped through before.

def _css_rules(css):
    import re
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out, stack, buf, i = [], [], "", 0
    while i < len(css):
        c = css[i]
        if c == "{":
            head, buf = buf.strip(), ""
            if head.startswith("@"):
                stack.append(head)
            else:
                end = css.index("}", i)
                out.append((tuple(stack), head, css[i + 1:end]))
                i = end
        elif c == "}":
            if stack:
                stack.pop()
            buf = ""
        else:
            buf += c
        i += 1
    return out


def _applies_at(media, width):
    import re
    for m in media:
        if not m.startswith("@media") or "prefers-reduced-motion" in m or "print" in m:
            return False
        if any(int(v) < width for v in re.findall(r"max-width:\s*(\d+)px", m)):
            return False
        if any(int(v) > width for v in re.findall(r"min-width:\s*(\d+)px", m)):
            return False
    return True


def _font_px(decls):
    import re
    size = None
    for d in decls.split(";"):
        key, _, value = d.partition(":")
        key, value = key.strip(), value.strip()
        if key == "font-size":
            m = re.match(r"([\d.]+)px", value)
        elif key == "font":
            m = re.search(r"(?:^|\s)([\d.]+)px", value)
        else:
            continue
        if m:
            size = float(m.group(1))
    return size


def small_text_on_phone(html, width=390):
    import re
    css = "".join(re.findall(r"<style>(.*?)</style>", html, flags=re.S))
    final = {}
    for media, selector, decls in _css_rules(css):
        if not _applies_at(media, width):
            continue
        size = _font_px(decls)
        if size is None:
            continue
        for part in selector.split(","):
            final[" ".join(part.split())] = size
    return {sel: size for sel, size in final.items() if size < 12}


def test_small_text_reader_catches_the_font_shorthand():
    html = ("<style>th{font:11px var(--mono)}.a{font-size:10px}"
            "@media(max-width:800px){.a{font-size:12px}}"
            "@media(min-width:900px){.b{font-size:9px}}</style>")
    assert small_text_on_phone(html) == {"th": 11.0}


PHONE_RULE = "/* phones: nothing under 12px */"


def test_three_pages_have_phone_font_rules_and_nothing_under_12px():
    client = TestClient(app)
    pages = {"/": client.get("/").text, "/case-study": client.get("/case-study").text,
             "/presentation": client.get("/presentation").text}
    for path, html in pages.items():
        assert PHONE_RULE in html, path
        assert small_text_on_phone(html) == {}, path
    # <small> with no size set falls back to the browser's "smaller" (11.67px);
    # the replay's metric labels need an explicit size
    assert ".metric small{color:var(--muted);font-size:12px}" in pages["/presentation"]


def test_chat_blocked_listings_agree_between_turns():
    import re
    client = TestClient(app)
    first = client.post("/api/assistant/conversation", json={
        "message": "I want a remote data science internship, at least 20k a month. No devops please.",
        "state": {}}).json()
    m = re.search(r"Blocked \((\d+)\): (.+?)\. \(The demo", first["answer"])
    assert m, first["answer"]
    named = [part.split(" (")[0] for part in m.group(2).split("; ")]
    follow = client.post("/api/assistant/conversation", json={
        "message": "why was the excluded one blocked?", "state": first["state"]}).json()
    assert follow["answer"].startswith(f"{m.group(1)} of the five reviewed listings")
    for name in named:
        assert f"{name}:" in follow["answer"], name
    assert len(follow["cards"]) == int(m.group(1))
    assert all(c["decision"] == "excluded" for c in follow["cards"])
    assert "Knowledgesprint" in named


def test_case_study_and_replay_use_plain_words():
    client = TestClient(app)
    data = client.get("/api/case-study").json()
    fixes = " ".join(t["fix"] for t in data["turns"])
    for phrase in ("responsibility evidence", "canonical vacancy", "corpus", "infer eligibility"):
        assert phrase not in fixes, phrase
    pay_rows = data["turns"][4]["rows"]
    ai = next(r for r in pay_rows if r["title"] == "vaiu.ai — AI Engineer")
    assert ai["track"] == "applied_ai"
    words = " ".join(x for r in pay_rows for x in r["conflicts"] + r["unknowns"])
    assert "role floor" not in words and "India remote permission" not in words
    memory = " ".join(r.get("reason", "") for r in data["turns"][6]["rows"])
    assert "Lifecycle:" not in memory and "Known policy conflict" not in memory
    assert client.get("/api/case-study?applied=12000").json()["floors"]["applied"] == 12000
    html = client.get("/case-study").text
    assert "text-transform:capitalize" not in html
    assert 'id="applied-floor"' not in html and '"applied-floor"' in html
    replay = client.get("/presentation").text
    for phrase in ("Host recommendation boundary", "Run same host batch", "Additional evidence scenarios",
                   "text-transform:uppercase;white-space:nowrap"):
        assert phrase not in replay, phrase
    assert "Same reviewed canonical vacancy already represented in this batch" in replay  # mapped, not shown


def test_home_sample_card_and_demo_share_the_lead_order():
    html = TestClient(app).get("/").text
    assert "d.fit[0]||d.conflicts[0]" not in html
    assert "row(d.title,leadFor(d)" in html and "const lead=leadFor(d," in html
    assert "No listings matched those words." in html
    assert "when the layer read a fact from the posting's text, the line it used" in html
    assert "function clearAudit()" in html and "friendlyDetail(d)" in html
