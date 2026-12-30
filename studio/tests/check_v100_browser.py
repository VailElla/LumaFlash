"""Drive the desktop guide using local Chrome and the virtual G3 HID endpoint.

The URL is always a fresh, private in-process Studio server. Never point the
write flow at a running client, a remote server or an actual USB connection.
"""
from __future__ import annotations

import argparse
import json
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright
import test_v100_single as fixture


def choose(page, file, expected):
    page.locator("#file").click()
    assert page.locator("#pairingPreset").input_value() == "file-as-is"
    with page.expect_file_chooser() as chooser:
        page.locator("#choose").click()
    chooser.value.set_files(file)
    page.locator("#step3").wait_for()
    assert page.locator("#checkedDigest").text_content().strip() == fixture.sha(expected)


def write(page, dev, expected):
    clock = fixture._Clock()
    tx = fixture._TimedHid(clock)
    with patch.object(fixture.engine, "scan_devices", return_value=[dev]) as scan, \
            patch.object(fixture.engine, "open_device_transport", return_value=tx) as opened, \
            patch.object(fixture.proto_g3, "time", clock):
        page.locator("#connect").click()
        page.locator("#review").click()
        assert page.locator("#commit").is_disabled()
        assert page.locator("#confirmDigest").text_content().strip() == fixture.sha(expected)
        assert "卡口" not in page.locator("#confirmCopy").text_content()
        page.locator("#agreement").check()
        opened.assert_not_called()
        page.locator("#commit").click()
        page.get_by_text("固件写入已完成。", exact=True).wait_for()
        assert scan.call_count == 2 and all(c.kwargs["force_probe"] for c in scan.call_args_list)
        opened.assert_called_once()
        assert tx.probe_count >= 2 and tx.prepared and tx.started
        assert len(tx.blocks) == (len(expected) + 1023) // 1024
        assert tx.reconstructed_flash(len(expected)) == expected
    page.locator("#changeFile").click()
    return len(tx.blocks)


def workflow(page, case):
    page.set_default_timeout(10000)
    page.goto(f"http://127.0.0.1:{case.port}/")
    page.locator('#results [data-family="V100"]').wait_for()
    damaged = bytearray(case.image)
    damaged[-1] ^= 1
    page.locator("#originalReference").set_input_files(
        {"name": "broken.bin", "mimeType": "application/octet-stream", "buffer": bytes(damaged)})
    page.get_by_text("V100 单触点文件损坏，请重新获取完整文件。", exact=True).wait_for()
    page.locator("#originalReference").set_input_files(fixture.IMAGE)
    page.get_by_text("查看 V100 的版本", exact=True).click()
    rows = page.locator("#results [data-device]")
    assert set(rows.evaluate_all("rows => rows.map(row => row.dataset.device)")) == {
        "v100", *fixture.v100_image.MODELS}
    page.locator('#results [data-device="v100"]').click()
    assert page.locator("#make").is_hidden()
    for i, did in enumerate(fixture.v100_image.MODELS):
        stale = "V100C" if i % 2 else ""
        dev = replace(case.dev, id=did, hardware_key="virtual-" + did,
                      g3_device_id=stale, product_string=stale)
        blocks = []
        for file, raw in (
            ("previous.bin", case.before[did]),
            (fixture.IMAGE, case.image),
            ("restore.bin", case.stock[did]),
        ):
            choice = file if isinstance(file, Path) else dict(name=file, mimeType="application/octet-stream", buffer=raw)
            choose(page, choice, raw)
            if raw == case.image:
                page.locator("#rehearse").click()
                page.get_by_text("模拟刷写通过，未写入设备。", exact=True).wait_for()
            blocks.append(write(page, dev, raw))
        print(json.dumps(dict(id=did, browser=True, sha256=fixture.sha(case.image), blocks=blocks)), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--previous-library", type=Path)
    parser.add_argument("--chrome")
    args = parser.parse_args()
    fixture.IMAGE, fixture.PREVIOUS = args.image.resolve(), args.previous_library
    case = fixture.Desktop()
    try:
        case.setUpClass()
        case.setUp()
        with sync_playwright() as pw:
            browser = pw.chromium.launch(**({"executable_path": args.chrome} if args.chrome else {"channel": "chrome"}))
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.route("**/*", lambda r: r.continue_() if
                       r.request.url.startswith(f"http://127.0.0.1:{case.port}/") else r.abort())
            try:
                workflow(page, case)
                assert not errors, errors
            except Exception:
                print("Guide", page.locator("#feedback").text_content(), errors)
                raise
            finally:
                browser.close()
    finally:
        if hasattr(case, "httpd"):
            case.tearDownClass()
        case.doCleanups()
        case.doClassCleanups()


if __name__ == "__main__":
    main()
