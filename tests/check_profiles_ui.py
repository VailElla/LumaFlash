"""Offline Chrome exercise of the real Studio preview, save, import and cancel paths."""
from __future__ import annotations

import json
import sys
from pathlib import Path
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
        elif path.startswith("/api/") and path not in (
            "/api/devices", "/api/options/preview", "/api/health", "/api/guide/models"
        ):
            route.fulfill(json={"ok": True, "items": [], "presets": [], "devices": [], "builds": []})
        else:
            route.continue_()

    page.route("**/*", isolate)

    def select(*devices):
        page.goto(origin + "/advanced")
        for did in devices:
            page.locator(f'#registry input[data-device="{did}"]').check()
        page.locator('[data-stage="configure"]').click()
        page.locator("#activeModel").select_option(devices[0])

    def upload():
        with page.expect_file_chooser() as picked:
            page.locator("#importProfile").click()
        picked.value.set_files(path)

    select("x3pros")
    mode = page.locator('[data-option="mode"]')
    with page.expect_response("**/api/options/preview") as preview:
        mode.select_option("id99")
    assert preview.value.status == 200
    expect(page.locator("#effect")).to_contain_text("ID 99 时兼容旧设备双发")
    expect(page.locator("#effect")).to_contain_text("开启 KEY 时仅发送配对帧，抗重放独立选择")
    with page.expect_download() as transfer:
        page.locator("#exportProfile").click()
    path = Path(folder) / "profile.json"
    transfer.value.save_as(path)
    profile = json.loads(path.read_text())
    assert profile["target_id"] == "x3pros"
    assert profile["options"] == {"mode": "id99"}
    assert set(profile) == {"target_id", "schema", "input_sha256", "options"}
    select("x3pros", "x3pro")
    expect(mode).to_have_value("keybtn")
    upload()
    expect(page.locator("#sheetTitle")).to_have_text("核对导入的设置")
    page.locator("#dismiss").click()
    expect(mode).to_have_value("keybtn")
    upload()
    page.get_by_role("button", name="应用更改", exact=True).click()
    expect(mode).to_have_value("id99")
    page.locator("#resetAll").click()
    expect(page.locator("#sheet")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#sheet")).to_be_hidden()
    expect(mode).to_have_value("id99")
    page.locator("#resetAll").click()
    page.locator("#sheetActions").get_by_text("恢复默认", exact=True).click()
    expect(mode).to_have_value("keybtn")
    page.locator("#activeModel").select_option("x3pro")
    upload()
    expect(page.get_by_role("alert").filter(has_text="底包摘要")).to_contain_text("不匹配")
    expect(page.locator("#sheet")).to_be_hidden()
    page.locator("#activeModel").select_option("x3pros")
    ttl = page.locator('[data-option="native_ttl"]')
    expect(ttl).to_have_count(1)
    expect(page.locator('[data-option="id99_ttl"]')).to_have_count(0)
    path.write_text(json.dumps({**profile, "options": {
        "mode": "id99", "native_ttl": True, "id99_ttl": False}}))
    upload()
    expect(page.locator("#sheet")).to_contain_text("已合并旧版 ID=99 设置，TTL 发射关")
    page.get_by_role("button", name="应用更改", exact=True).click()
    expect(mode).to_have_value("id99")
    expect(ttl).not_to_be_checked()
    mode.select_option("keybtn")
    expect(page.locator("#effect")).not_to_contain_text("ID 99 时兼容旧设备双发")
    expect(ttl).not_to_be_checked()
    with page.expect_download() as transfer:
        page.locator("#exportProfile").click()
    transfer.value.save_as(path)
    assert json.loads(path.read_text())["options"] == {"mode": "keybtn", "native_ttl": False}
    ttl.check()
    expect(page.locator("#effect")).to_contain_text("TTL 发射已编入")
    upload()
    page.get_by_role("button", name="应用更改", exact=True).click()
    expect(ttl).not_to_be_checked()
    for old, expected in (({"led_prog": True}, True), ({"led_mgr": False, "led_prog": True}, False),
                          ({"led_prog": True}, False)):
        path.write_text(json.dumps(old))
        upload()
        page.get_by_role("button", name="应用更改", exact=True).click()
        expect(page.locator('[data-option="led_mgr"]')).to_be_checked(checked=expected)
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
                page = browser.new_page(locale="zh-CN", viewport={"width": width, "height": 850})
                exercise(page, f"http://127.0.0.1:{httpd.server_address[1]}", temp)
                page.close()
            browser.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join()


if __name__ == "__main__":
    main()
