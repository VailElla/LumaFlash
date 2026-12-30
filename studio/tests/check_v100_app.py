"""Verify the actual packaged client's V100 picker and rehearsal, without USB.

Usage: python studio/tests/check_v100_app.py /path/to/LumaFlash --image file.bin
Pass a packaged executable. The caller's running app, caches and settings are
left untouched. No scan, device connection or real write route is used here.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time

from playwright.sync_api import sync_playwright
from check_v100_browser import choose
from test_v100_single import jrequest, sha, upload, v100_image


def check(port, file, chrome):
    raw = file.read_bytes()
    v100_image.validate(raw)
    code, doc, _, _ = jrequest(port, "/api/guide/models")
    assert code == 200
    code, release, _, _ = jrequest(port, "/api/app/update")
    assert code == 200
    print(json.dumps(dict(version=release.get("current"), count=len(doc["models"]),
                          single=doc.get("v100Single", {}).get("id"), sha256=sha(raw))), flush=True)
    if not doc.get("v100Single"):
        for did in ("v100", *v100_image.MODELS):
            code, result, _, _ = jrequest(port, "/api/guide/prepare", "POST", upload(raw, file.name, did))
            print(did, code, result.get("error", result.get("name")), flush=True)
        raise ValueError("This app predates the unified V100 picker")
    assert {m["id"] for m in doc["models"] if m["family"] == "V100"} == set(v100_image.MODELS)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(**({"executable_path": chrome} if chrome else {"channel": "chrome"}))
        page = browser.new_page()
        url = f"http://127.0.0.1:{port}/"
        requests = []

        def offline(route):
            req = route.request
            if req.url.startswith(url) and (req.method == "GET" or req.url in
                    (url + "api/guide/prepare", url + "api/guide/rehearse", url + "api/guide/save")):
                if req.method == "POST":
                    requests.append(req.url.removeprefix(url))
                return route.continue_()
            route.abort()

        page.route("**/*", offline)
        page.set_default_timeout(15000)
        try:
            page.goto(url + "?view=home")
            page.locator('#results [data-family="V100"]').wait_for()
            page.locator("#query").fill("V100")
            page.locator('#results [data-family="V100"]').click()
            page.locator('#results [data-device="v100"]').click()
            choose(page, file, raw)
            with page.expect_download() as download:
                page.locator("#save").click()
            assert download.value.path().read_bytes() == raw
            page.locator("#rehearse").click()
            page.get_by_text("模拟刷写通过，未写入设备。", exact=True).wait_for()
            assert requests == ["api/guide/prepare", "api/guide/save", "api/guide/rehearse"]
            print(page.locator("#checkedName").text_content(), requests, flush=True)
        except Exception:
            print(page.locator("#feedback").text_content(), flush=True)
            raise
        finally:
            browser.close()


def main():
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--chrome")
    args = parser.parse_args()
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder)
        proxy = "http://127.0.0.1:1"
        env = dict(os.environ, HOME=folder, USERPROFILE=folder, LOCALAPPDATA=folder,
                   LUMAFLASH_CACHE_DIR=str(home / "empty-cache"), HTTPS_PROXY=proxy, https_proxy=proxy,
                   GODOX_DATA_DIR=str(home / "data"), NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
        proc = subprocess.Popen([str(args.executable.resolve()), "--no-open", "--port", str(port)],
                                cwd=home, env=env)
        try:
            for _ in range(150):
                if proc.poll() is not None:
                    raise RuntimeError(f"The packaged client exited with {proc.returncode}")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=1):
                        break
                except OSError:
                    time.sleep(.2)
            else:
                raise TimeoutError("Packaged client did not start")
            check(port, args.image.resolve(), args.chrome)
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(10)


if __name__ == "__main__":
    main()
