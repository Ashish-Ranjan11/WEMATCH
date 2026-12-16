"""Exercise the deployed case-study interface with Playwright.

Optional: pip install playwright && python -m playwright install chromium
Start the local public app: python -m uvicorn pitch_app:app --port 8003
Run: python scripts/case_study_ui_smoke.py --base http://127.0.0.1:8003
"""
import argparse
from playwright.sync_api import sync_playwright


def run(base, executable=None):
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=executable, headless=True, args=["--single-process", "--no-zygote"] if executable else [])
        context = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        def ready():
            page.wait_for_function("document.querySelector('#run-state').innerText.includes('Executed')")

        def walk():
            for index in range(7):
                with page.expect_response(lambda response: "/api/case-study?" in response.url and response.status == 200):
                    page.locator("#case-nav button").nth(index).click()
                ready()
                assert page.locator("#inspect-toggle").is_enabled()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

        page.goto(base, wait_until="domcontentloaded")
        page.wait_for_function("document.querySelector('#status-text').innerText === 'Executed'")
        for tab in page.get_by_role("tab").all():
            with page.expect_response(lambda response: "/api/case-study?" in response.url and response.status == 200):
                tab.click()
            page.wait_for_function("document.querySelector('#status-text').innerText === 'Executed'")
            assert page.locator(".preview-row").count() == 2
        page.locator("#preview-link").click()
        ready()
        assert page.locator("#case-number").inner_text() == "07"
        page.locator(".brand").click()
        page.wait_for_function("document.querySelector('#status-text').innerText === 'Executed'")
        page.locator("#start-case").click()
        ready()
        assert page.locator("#case-number").inner_text() == "01"
        walk()
        page.locator("#inspect-toggle").click()
        assert page.locator("#drawer").is_visible()
        assert "SQLite" in page.locator("#drawer-body").inner_text()
        page.keyboard.press("Escape")
        page.locator("#case-nav button").nth(2).click()
        ready()
        page.locator("#engineering-floor").fill("10000")
        with page.expect_response(lambda response: "engineering=10000" in response.url and response.status == 200):
            page.get_by_role("button", name="Recompute").click()
        ready()
        assert "₹10,000" in page.locator(".metric").nth(0).inner_text()
        assert "₹5,000" in page.locator(".metric").nth(1).inner_text()
        page.locator("#evidence-toggle").click()
        assert page.locator("#drawer-body a").count() > 5
        page.keyboard.press("Escape")
        page.locator("#about-toggle").click()
        assert "13/24" in page.locator("#drawer-body").inner_text()
        page.keyboard.press("Escape")

        # Simulate one unavailable request and verify real recovery.
        page.route("**/api/case-study?*", lambda route: route.fulfill(status=503), times=1)
        page.locator("#case-nav button").nth(0).click()
        page.get_by_role("button", name="Try again").wait_for()
        page.get_by_role("button", name="Try again").click()
        ready()

        page.set_viewport_size({"width": 390, "height": 844})
        page.locator(".brand").click()
        page.wait_for_function("document.querySelector('#status-text').innerText === 'Executed'")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.locator("#start-case").click()
        ready()
        walk()
        assert not errors, errors
        print("PASS: 7 desktop + 7 mobile scenarios, recomputation, inspectors, retry, no JavaScript errors.")
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8003")
    parser.add_argument("--executable")
    args = parser.parse_args()
    run(args.base, args.executable)
