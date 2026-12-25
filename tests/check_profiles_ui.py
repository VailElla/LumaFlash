"""Offline Chrome exercise of the real Studio preview, save, import and cancel paths."""
from __future__ import annotations

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio import server  # noqa: E402


def exercise(page, origin, folder):
    page.set_default_timeout(6000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def isolate(route):
        path = urlparse(route.request.url).path
        if not route.request.url.startswith(origin + "/"):
            route.abort()
        elif path.startswith("/api/") and path not in ("/api/devices", "/api/options/preview", "/api/health"):
            route.fulfill(json={"ok": True, "items": [], "presets": [], "devices": [], "builds": []})
        else:
            route.continue_()

    page.route("**/*", isolate)

    def select(*devices):
        page.goto(origin)
        for did in devices:
            page.locator(f'[data-testid="device-card"][data-device-id="{did}"]').click(position={"x": 15, "y": 15})
        page.locator('[data-wiz-next="1"]').click()

    select("x3pros")
    card = page.locator('[data-profile-device="x3pros"]')
    mode = card.locator('[data-opt-id="mode"]')
    mode.select_option("id99")
    expect(card.locator("[data-option-effects]")).to_contain_text("ID=99")
    card.locator("[data-preview-profile]").click()
    expect(page.locator(".build-profile-list")).to_contain_text("当前不生效")
    with page.expect_download() as transfer:
        page.locator("[data-confirm-profile]").click()
    path = Path(folder) / "profile.json"
    transfer.value.save_as(path)
    profile = json.loads(path.read_text())
    assert profile["options"] == {"mode": "id99"}
    assert set(profile) == {"target_id", "schema", "input_sha256", "options"}
    select("x3pros", "x3pro")
    expect(mode).to_have_value("keybtn")
    card.locator("[data-profile-file]").set_input_files(path)
    page.locator("[data-cancel]").click()
    expect(mode).to_have_value("keybtn")
    card.locator("[data-profile-file]").set_input_files(path)
    page.locator("[data-confirm-profile]").click()
    expect(mode).to_have_value("id99")
    card.locator("[data-default-profile]").click()
    expect(page.locator("[data-confirm-profile]")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("[data-confirm-profile]")).to_have_count(0)
    expect(mode).to_have_value("id99")
    card.locator("[data-default-profile]").click()
    page.locator("[data-confirm-profile]").click()
    expect(mode).to_have_value("keybtn")
    wrong = page.locator('[data-profile-device="x3pro"]')
    wrong.locator("[data-profile-file]").set_input_files(path)
    expect(page.get_by_text("构建配置未应用", exact=True)).to_be_visible()
    expect(page.locator("[data-confirm-profile]")).to_have_count(0)
    for old, expected in (({"led_prog": True}, True), ({"led_mgr": False, "led_prog": True}, False),
                          ({"led_prog": True}, False)):
        path.write_text(json.dumps(old))
        card.locator("[data-profile-file]").set_input_files(path)
        page.locator("[data-confirm-profile]").click()
        assert page.locator("#dev-standalone-lights").is_checked() == expected
    assert not errors, errors
    print("Studio save, reload, version binding, import, cancel, reset and old lighting choices passed")


def main():
    with TemporaryDirectory() as temp, sync_playwright() as playwright:
        httpd = server.make_server("127.0.0.1", 0, temp)
        thread = Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            for width in (1280, 375):
                page = browser.new_page(viewport={"width": width, "height": 850})
                exercise(page, f"http://127.0.0.1:{httpd.server_address[1]}", temp)
                page.close()
            browser.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join()


if __name__ == "__main__":
    main()
