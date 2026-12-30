"""Offline bilingual layout and interaction checks. Run on a Mac with Chrome and Playwright."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlparse
import sys

from playwright.sync_api import sync_playwright, expect

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio import server
from flasher.language import DesktopLanguage


def inspect(page, name):
    page.wait_for_timeout(100)
    result = page.evaluate(r"""() => {
        const visible = [...document.querySelectorAll('body *')].filter(e =>
            e.getClientRects().length && !e.closest('[translate=no],.sr,svg,script,style,textarea'));
        const untranslated = new Set();
        const overflow = new Set();
        for (const e of visible) {
            const strings = [...e.childNodes].filter(n => n.nodeType===3).map(n => n.data);
            for (const a of ['aria-label','title','placeholder','aria-valuetext']) strings.push(e.getAttribute(a));
            for (const s of strings) if (s && /[\u3400-\u9fff]/.test(s)) untranslated.add(s.trim());
            if (e.matches('button, a, h1, h2, h3, summary, dialog, .card') &&
                e.clientWidth && e.scrollWidth > e.clientWidth + 2)
                overflow.add((e.id || e.className) + '/' + e.textContent.trim().slice(0,36));
        }
        return {width: document.documentElement.scrollWidth - innerWidth,
                overflow:[...overflow], untranslated: document.documentElement.lang==='en' ? [...untranslated] : []};
    }""")
    if result["width"] > 1 or result["overflow"] or result["untranslated"]:
        print(name, result, flush=True)
        return False
    return True


def check(browser, base):
    errors = []
    failures = []
    count = 0
    for locale, expected in (("zh-TW", "zh-CN"), ("en-US", "en"), ("ja-JP", "en"),
                             ("ko-KR", "en"), ("de-DE", "en"), ("fr-FR", "en"), ("", "zh-CN")):
        page = browser.new_page(locale=locale or "en-US")
        if not locale:
            page.add_init_script("Object.defineProperty(navigator,'language',{get(){throw Error('unavailable')}})")
        page.goto(base + "/")
        expect(page.locator("html")).to_have_attribute("lang", expected)
        page.wait_for_selector("#results button")
        assert page.evaluate("""() => [undefined, null, ' ', '', 'zh', 'zh_HK', 'en', 'ja', 'xx']
                             .map(tag => LumaLanguage.resolve(null, tag))""") == ["zh"] * 6 + ["en"] * 3
        assert page.evaluate("LumaLanguage.english('1 个版本 · 21 个版本')") == "1 version · 21 versions"
        assert page.evaluate("LumaLanguage.english('刷写固件.bin')") == "刷写固件.bin"
        page.close()

    for width, height in [(1280, 860), (960, 630), (390, 844), (320, 720)]:
        page = browser.new_page(locale="en-US", viewport={"width": width, "height": height})
        page.set_default_timeout(20000)
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        polls = 0
        no_device = False

        def local_only(route):
            nonlocal polls
            req = route.request
            path = urlparse(req.url).path
            if not req.url.startswith(base + "/"):
                route.abort()
            elif path == "/api/guide/prepare":
                route.fulfill(json={"ok": True, "token": "fixture", "pairingProfile": "full-default",
                                    "name": "增强固件", "filename": "sample.bin", "size": 2048, "digest": "a"*64})
            elif path == "/api/guide/rehearse":
                polls = 0
                route.fulfill(json={"ok": True, "simulated": True, "job": "test"})
            elif path == "/api/flasher/status/test":
                polls += 1
                route.fulfill(json={"ok": True, "job": {"status": "running" if polls == 1 else "done",
                                                       "progress": {"stage": "write", "percent": 50}}})
            elif path == "/api/guide/connect" and no_device:
                route.fulfill(status=400, json={"ok": False, "error": "没有找到设备。请使用可传输数据的线，按设备说明进入升级模式，再点一次检查。"})
            elif path == "/api/guide/connect":
                route.fulfill(json={"ok": True, "manual": True, "confirmation": "mock"})
            elif path == "/api/guide/flash":
                errors.append("Unexpected write")
                route.abort()
            elif path == "/api/app/update":
                route.fulfill(json={"ok": True, "enabled": True, "current": "1", "version": "2",
                                    "state": "ready", "hot": True})
            elif path.startswith(("/api/flasher/", "/api/usbc/")) or (path.startswith("/api/ble/") and path != "/api/ble/status"):
                route.fulfill(json={"ok": True, "devices": [], "ports": [], "items": [], "lights": []})
            else:
                route.continue_()

        page.route("**/*", local_only)
        switch = page.locator("[data-language]:visible")
        for lang in ("en", "zh-CN"):
            def layout(name):
                nonlocal count
                count += 1
                label = f"{lang}/{width}/{name}"
                if not inspect(page, label):
                    failures.append(label)

            page.goto(base + "/?desktop=1")
            expect(page.locator("html")).to_have_attribute("lang", lang)
            page.wait_for_selector("#results button")
            page.wait_for_selector("#appUpdate")
            layout("update")
            page.locator("#appUpdateHide").click()
            layout("devices")
            page.locator('[data-help="guideHelp"]:visible').first.click()
            layout("guide")
            page.keyboard.press("Escape")
            page.locator("#categories button").nth(3).click()
            page.locator("#query").fill("X2T")
            page.locator("#results button").first.click()
            layout("variants")
            page.locator('[data-device="x2ts"]').click()
            layout("prepare")
            switch.click()
            expect(page.locator("html")).to_have_attribute("lang", "en" if lang == "zh-CN" else "zh-CN")
            assert page.evaluate("state.target.id") == "x2ts"
            switch.click()
            page.locator("#auto").click()
            page.wait_for_selector("#step3")
            layout("connection")
            page.locator("#rehearse").click()
            page.wait_for_selector("#progress")
            layout("progress")
            page.wait_for_function("!state.busy")
            layout("result")
            no_device = True
            page.locator("#connect").click()
            expect(page.locator("#message")).to_contain_text("No device found" if lang == "en" else "没有找到设备")
            layout("device-error")
            no_device = False
            page.locator("#connect").click()
            page.locator("#review").click()
            layout("confirmation")
            assert page.locator("#commit").is_disabled()
            page.locator("#decline").click()
            page.locator("#simTab").click()
            page.wait_for_selector("#heads .head-unit")
            layout("practice")
            page.locator("#senderConfig summary").click()
            layout("transmitter")
            page.locator("#fire").click()
            layout("flash")
            page.goto(base + "/advanced")
            page.wait_for_selector("#registry input[data-device]", state="attached")
            layout("workshop")
            page.locator('#registry input[data-device="x3pros"]').check()
            page.locator('[data-stage="configure"]').click()
            page.wait_for_selector('[data-option="mode"]')
            layout("options")
            for room, ready in (("catalog", "#featureList > *"), ("station", ".station-columns"),
                                ("sim", ".scene-sample"), ("lights", ".card"),
                                ("history", ".card"), ("downloads", ".card")):
                page.locator(f'#tools a[href="#{room}"]').click()
                page.wait_for_selector(f"#{room} {ready}")
                layout(room)
            switch.click()
            page.reload()
            expect(page.locator("html")).to_have_attribute("lang", "en" if lang == "zh-CN" else "zh-CN")
        page.close()
    print(f"{count} layout checks, {len(failures)} failed", flush=True)
    assert not errors, errors
    assert not failures, failures


def main():
    with TemporaryDirectory() as temp, sync_playwright() as runner:
        httpd = server.make_server("127.0.0.1", 0, temp)
        worker = Thread(target=httpd.serve_forever, daemon=True)
        worker.start()
        try:
            browser = runner.chromium.launch(channel="chrome", headless=True)
            check(browser, f"http://127.0.0.1:{httpd.server_port}")
            # The native system language wins over the browser on desktop.
            httpd.desktop_language = DesktopLanguage(temp, "ja")
            page = browser.new_page(locale="zh-CN")
            page.goto(f"http://127.0.0.1:{httpd.server_port}/")
            expect(page.locator("html")).to_have_attribute("lang", "en")
            with page.expect_response("**/api/app/language") as response:
                page.locator("[data-language]:visible").click()
            assert response.value.ok
            page.close()
            httpd.desktop_language = DesktopLanguage(temp, "en-US")
            page = browser.new_page(locale="en-US")
            page.goto(f"http://127.0.0.1:{httpd.server_port}/")
            expect(page.locator("html")).to_have_attribute("lang", "zh-CN")
            browser.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
            worker.join()


if __name__ == "__main__":
    main()
