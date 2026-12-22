"""Click through the home page preview and the /case-study walkthrough with Playwright.

Optional: pip install playwright && python -m playwright install chromium
Start the local public app: WEMATCH_COLLECT=0 python -m uvicorn pitch_app:app --port 8003
Run: python scripts/case_study_ui_smoke.py --base http://127.0.0.1:8003
"""
import argparse

from playwright.sync_api import sync_playwright

CASES = 7


def run(base, executable=None):
    base = base.rstrip("/")
    with sync_playwright() as p:
        args = ["--no-sandbox"] if executable else []
        browser = p.chromium.launch(executable_path=executable, headless=True, args=args)
        context = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        def fits():
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "horizontal overflow"

        # Home: the hero card makes one real /v1/evaluate call on the sample listings.
        def home():
            page.goto(base + "/", wait_until="domcontentloaded")
            page.wait_for_function("document.querySelector('#status-text').textContent === 'Sample data'")
            for tab in ("decide", "act", "memory"):
                page.locator(f"#home-tab-{tab}").click()
                page.wait_for_function("document.querySelector('#status-text').textContent === 'Sample data'")
                assert page.locator(f"#home-tab-{tab}").get_attribute("aria-selected") == "true"
                assert page.locator("#preview-body .preview-row").count() >= 1, tab
            fits()

        # Case study: seven cases, each answered by GET /api/case-study.
        def ready():
            page.wait_for_function("document.querySelector('#run-state').textContent.startsWith('Done in')")

        def walk():
            for index in range(CASES):
                page.locator("#case-nav button").nth(index).click()
                ready()
                assert page.locator("#case-number").inner_text() == f"{index + 1:02d}"
                assert page.locator("#inspect-toggle").is_enabled()
                fits()

        home()
        with page.expect_response(lambda r: "/api/case-study?" in r.url and r.status == 200):
            page.goto(base + "/case-study", wait_until="domcontentloaded")
        ready()
        assert page.locator("#case-number").inner_text() == "01"
        walk()

        # case 5: the AI Engineer shows the applied AI track, and its minimum moves with the new control
        page.locator("#case-nav button").nth(4).click()
        ready()
        card = page.locator(".pay-card", has_text="vaiu.ai — AI Engineer").inner_text()
        assert "applied AI role" in card and "₹10,000" in card, card
        assert "role floor" not in page.locator("#result").inner_text()
        page.fill("#applied-floor", "12000")
        with page.expect_response(lambda r: "applied=12000" in r.url and r.status == 200):
            page.locator("#result button.primary").click()
        ready()
        assert "₹12,000" in page.locator(".pay-card", has_text="vaiu.ai — AI Engineer").inner_text()
        page.fill("#applied-floor", "10000")
        page.locator("#result button.primary").click()
        ready()

        page.locator("#inspect-toggle").click()
        assert page.locator("#drawer").is_visible()
        assert "/api/case-study" in page.locator("#drawer-body").inner_text()
        page.keyboard.press("Escape")
        page.locator("#evidence-toggle").click()
        assert page.locator("#drawer-body a").count() > 5
        page.keyboard.press("Escape")
        page.locator("#about-toggle").click()
        assert "WEMATCH" in page.locator("#drawer-body").inner_text()
        page.keyboard.press("Escape")

        # One failed request, then a real recovery through the retry button.
        page.route("**/api/case-study?*", lambda route: route.fulfill(status=503), times=1)
        page.locator("#rerun").click()
        page.get_by_role("button", name="Try again").wait_for()
        page.get_by_role("button", name="Try again").click()
        ready()

        page.set_viewport_size({"width": 390, "height": 844})
        home()
        page.goto(base + "/case-study", wait_until="domcontentloaded")
        ready()
        walk()
        assert not errors, errors
        print(f"PASS: home preview + {CASES} cases on desktop and phone, inspectors, retry, no JavaScript errors.")
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8003")
    parser.add_argument("--executable")
    args = parser.parse_args()
    run(args.base, args.executable)
