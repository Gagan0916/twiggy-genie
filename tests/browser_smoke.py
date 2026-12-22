"""Optional Playwright test. Start a disposable test server on loopback port 8291 first."""

import os
import secrets

from playwright.sync_api import expect, sync_playwright

ROOT = "http://127.0.0.1:8291/"
VOICE = """
window.SpeechRecognition=class {
    start(){this.onstart();this.onresult({results:[[{transcript:"order D0001"}]]});this.onend()}
};
window.readCount=0;
window.SpeechSynthesisUtterance=class {};
Object.defineProperty(window,"speechSynthesis",{value:{speak:()=>window.readCount++,cancel:()=>{}}});
"""


def exercise(browser, width, height):
    page = browser.new_page(viewport={"width": width, "height": height})
    page.set_default_timeout(20000)
    page.add_init_script(VOICE)
    errors = []
    page.on("pageerror", lambda err: errors.append(type(err).__name__))
    page.goto(ROOT)
    page.wait_for_selector("#cart .empty img", state="attached")
    page.locator("#cart .empty img").evaluate("img=>img.decode()")
    if not page.evaluate(
        "document.documentElement.scrollWidth<=innerWidth && [...document.images].every(i=>i.complete && i.naturalWidth>0)"
    ):
        raise RuntimeError("initial layout or assets")
    print("PASS", width, height, "guest, layout, images", flush=True)
    if width > 900:
        page.click(".location")
        page.fill("[name=address]", 'Demo <flat> & "Gate"')
        page.fill("[name=budget]", "1200")
        page.click("#prefs button.primary")
        expect(page.locator("#modal")).not_to_be_visible()
        page.click(".location")
        expect(page.locator("[name=address]")).to_have_value('Demo <flat> & "Gate"')
        page.click("[data-action=close]")
        print("PASS preferences and text round-trip", flush=True)
    if width < 900:
        page.click("#mobileCart")
    page.click("#sound")
    if width < 900:
        page.click('[aria-label="Close cart"]')
    page.click("#mic")
    expect(page.locator("#input")).to_have_value("order D0001")
    expect(page.locator(".reply")).to_have_count(0)
    page.click("#send")
    page.wait_for_selector('.actions [data-prompt="Yes"]')
    expect(page.locator("#send")).to_be_enabled()
    expect(page.locator("#badge")).to_have_text("1")
    if not page.evaluate("window.readCount>0"):
        raise RuntimeError("No speech")
    expect(page.locator(".trace code")).to_have_count(5)
    print("PASS mocked speech draft, manual send, trace, read aloud and cart", flush=True)
    if width < 900:
        page.click("#mobileCart")
        expect(page.locator("#cart .line")).to_be_visible()
        page.click('[aria-label="Close cart"]')
    else:
        page.click('[aria-label="Increase quantity"]')
        expect(page.locator("#cart h2")).to_have_text("₹686")
        expect(page.locator(".actions")).to_have_count(0)
        page.fill("#input", "review cart")
        page.click("#send")
        page.wait_for_selector('.actions [data-prompt="Yes"]')
        expect(page.locator("#send")).to_be_enabled()
    page.click('.actions [data-prompt="Yes"]')
    page.wait_for_selector(".actions [data-action=orders]")
    expect(page.locator("#send")).to_be_enabled()
    expect(page.locator("#badge")).to_have_text("0")
    page.click(".actions [data-action=orders]")
    page.click(".order button:has-text('Cancel order')")
    expect(page.locator(".reply p").last).to_contain_text("cancelled", timeout=15000)
    expect(page.locator("#send")).to_be_enabled()
    print("PASS checkout and cancellation", flush=True)
    if width > 900:
        page.click(".account")
        page.click("[data-action=signup]")
        page.fill("[name=email]", secrets.token_hex(6) + "@example.org")
        page.fill("[name=password]", secrets.token_urlsafe(18))
        with page.expect_navigation():
            page.click("#auth button.primary")
        page.wait_for_selector("#cart .empty", state="attached")
        expect(page.locator("#account")).not_to_have_text("Sign in")
        page.click(".account")
        with page.expect_navigation():
            page.click("[data-action=logout]")
        page.wait_for_selector("#cart .empty img", state="attached")
        print("PASS signup and logout", flush=True)
        page.evaluate("async () => { await api('logout','POST') }")
        expect(page.locator("#notice")).to_contain_text("session expired", timeout=15000)
        print("PASS revoked session reconnect", flush=True)
    if errors or not page.evaluate("document.documentElement.scrollWidth<=innerWidth"):
        raise RuntimeError(f"UI error or overflow {errors}")
    page.close()


if __name__ == "__main__":
    with sync_playwright() as runner:
        for size in ((1366, 850), (390, 844)):
            b = runner.chromium.launch(headless=True, executable_path=os.getenv("CHROMIUM_PATH"))
            print("Chromium", b.version, flush=True)
            try:
                exercise(b, *size)
            finally:
                b.close()
