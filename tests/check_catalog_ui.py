"""Optional offline browser test. Requires Playwright and a local Chrome installation."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from firmware import archive


def download(page, element, source: Path, scratch: Path):
    with page.expect_download(timeout=10000) as info:
        element.click()
    transfer = info.value
    assert transfer.suggested_filename == source.name
    target = scratch / source.name
    transfer.save_as(target)
    assert archive.file_sha(target) == archive.file_sha(source), source.name
    target.unlink()


def check(page, output: Path, versions: list[dict], temp: Path):
    page.goto((output / "index.html").as_uri())
    assert page.locator("#version option").all_text_contents() == [m["version"] for m in versions]
    page.set_default_timeout(5000)
    rows = page.locator("#rows tr")
    version = page.locator("#version")
    first = versions[0]
    for i, release in enumerate(versions):
        version.select_option(str(i))
        folder = output / release["version"]
        assert rows.count() == release["count"]
        assert page.locator("#notice").is_visible() == release["matched_reference"]
        links = page.locator("#rows a").evaluate_all("els => els.map(el => [el.href, el.download])")
        assert links == [
            [(folder / "firmware" / row["filename"]).as_uri(), row["filename"]]
            for row in release["targets"]
        ]
        assert release["commit"][:10] in page.locator("#meta").inner_text()
        assert (
            archive.file_sha(folder / archive.bundle_name(release["version"]))
            in page.locator("#zip-hash").inner_text()
        )
    version.select_option("0")
    folder = output / first["version"]
    bundle = archive.bundle_name(first["version"])
    for selector, file in [
        ("#zip", bundle),
        ("#manifest", "manifest.json"),
        ("#sums", "SHA256SUMS"),
        ("#zip-sum", bundle + ".sha256"),
    ]:
        download(page, page.locator(selector), folder / file, temp)

    def reset():
        page.locator("#reset").click()
        assert rows.count() == first["count"]

    def visible():
        return page.locator("#rows td:first-child small").all_text_contents()

    for protocol in sorted({item["generation"] for item in first["targets"]}):
        page.locator("#protocol").select_option(protocol)
        filtered = [item for item in first["targets"] if item["generation"] == protocol]
        assert visible() == [item["id"] for item in filtered]
        download(page, rows.first.locator("a"), folder / "firmware" / filtered[0]["filename"], temp)
    reset()
    for mount in page.locator("#mount option").all_text_contents()[1:]:
        page.locator("#mount").select_option(mount)
        assert visible() == [
            item["id"] for item in first["targets"] if mount in (item.get("mount") or "").split("/")
        ]
    reset()
    query = page.locator("#query")
    query.fill("ZZZ-no-such-device-9876")
    assert not rows.count() and page.locator("#empty").is_visible()
    reset()
    sample = first["targets"][0]
    query.fill(sample["filename"])
    assert visible() == [sample["id"]]
    query.fill(sample["model"].upper().replace(" ", "-"))
    assert sample["id"] in visible()
    reset()
    if len(versions) > 1:
        before = first.get("comparison", {}).get("before")
        default = next((i for i, m in enumerate(versions) if m["version"] == before), 1)
        assert page.locator("#compare").input_value() == str(default)
        previous = versions[default]
        diff = archive.compare(previous, first)
        for key in ("changed", "added"):
            page.locator("#change").select_option(key)
            assert sorted(visible()) == diff[key]
        page.locator("#change").select_option("same")
        assert rows.count() == diff["unchanged"]
        if diff["changed"]:
            page.locator("#change").select_option("changed")
            name = visible()[0]
            row, base = archive.table(first)[name], archive.table(previous)[name]
            rows.first.locator("summary").click()
            assert rows.first.locator("code").all_text_contents() == [
                row["sha256"],
                row["input_sha256"],
                base["sha256"],
            ]
            download(page, rows.first.locator("a"), folder / "firmware" / row["filename"], temp)
        page.locator("#compare").select_option("")
        assert page.locator("#change").is_disabled() and rows.count() == first["count"]
        version.select_option(str(default))
        page.locator("#compare").select_option("0")
        page.locator("#change").select_option("changed")
        assert sorted(visible()) == diff["changed"]
        version.select_option("0")
    else:
        assert page.locator("#change").is_disabled()
    reset()
    rows.first.locator("summary").click()
    for width in (320, 375, 430, 760, 761, 830, 1024, 1440):
        page.set_viewport_size({"width": width, "height": 900})
        assert page.evaluate("""() => document.documentElement.scrollWidth <= innerWidth &&
          [...document.querySelectorAll('main,.panel,.tools,table,td,details,header')].every(
            node => node.scrollWidth <= node.clientWidth + 1)"""), width


def main():
    if not __debug__:
        raise SystemExit("Enable Python assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / ".artifacts/firmware")
    parser.add_argument("--channel", default="chrome")
    args = parser.parse_args()
    output = args.output.resolve()
    versions = archive.history(output)
    assert versions, "No releases"
    with sync_playwright() as playwright, TemporaryDirectory() as temp:
        browser = playwright.chromium.launch(channel=args.channel, headless=True)
        try:
            for width in (1366, 375):
                errors = []
                page = browser.new_page(viewport={"width": width, "height": 900}, offline=True)
                page.on("pageerror", lambda err, log=errors: log.append(str(err)))
                page.on(
                    "request",
                    lambda req, log=errors: (
                        log.append(req.url) if not req.url.startswith(("file:", "blob:")) else None
                    ),
                )
                check(page, output, versions, Path(temp))
                assert not errors, errors
                page.close()
                print(
                    f"PASS {width}px: {len(versions)} versions, {sum(m['count'] for m in versions)} links, filters, layout and downloads"
                )
        finally:
            browser.close()


if __name__ == "__main__":
    main()
