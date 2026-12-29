"""Bind a verified same-commit snapshot to a disposable desktop and Android build tree."""
import argparse
import io
import json
from pathlib import Path
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
import package_firmware_library as package
import publish_firmware as publisher
from firmware import archive
from flasher import app_release, firmware_library as lib, release_contract as contract


def replace_once(path, previous, current):
    data = path.read_bytes()
    if data.count(previous.encode()) != 1:
        raise ValueError(f"Expected one package reference in {path.name}")
    path.write_bytes(data.replace(previous.encode(), current.encode()))


def bind(root, spec, pack, digest):
    """Only update the isolated build copy. The source ZIP contains the original Git blobs."""
    pin = root / "studio/firmware_library.json"
    old_version = json.loads(pin.read_bytes())["version"]
    old_pack = archive.bundle_name(old_version)
    guide = root / "studio/guide.py"
    old_digest, = [line.split('"')[1] for line in guide.read_text(encoding="utf8").splitlines()
                   if line.startswith('PACK_SHA = "')]
    android = root / "android_flasher/app"
    activity = android / "src/main/java/io/github/vailella/lumaflash/flasher/MainActivity.kt"
    gradle = android / "build.gradle.kts"
    for path in (guide, gradle, activity):
        replace_once(path, old_pack, pack)
    for path in (guide, gradle):
        replace_once(path, old_digest, digest)
    replace_once(root / "studio/static/home.html", f"用随附更新包制作 · {old_version}",
                 f"用随附更新包制作 · {spec['version']}")
    pin.write_bytes(archive.json_bytes(spec))


def prepare(snapshot, output):
    full = snapshot / "full"
    doc = publisher.verify(full)
    write_build(doc, full / "assets" / lib.filename(doc["version"]), snapshot / "legacy" / doc["version"], output)


def published(output):
    """Recover the same build pins for the manual post-publication platform checks."""
    version = json.loads(package.git("show", "HEAD:scripts/firmware/release.json"))["version"]
    url = contract.DOWNLOAD + contract.PREFIX + contract.normalized(version) + "/"
    with tempfile.TemporaryDirectory() as tmp:
        firmware = Path(tmp) / lib.filename(version)
        firmware.write_bytes(app_release.get(url + firmware.name, lib.MAX_PACKAGE))
        with lib.verified_zip(firmware.read_bytes()) as z:
            raw = lib.member(z, "manifest.json", lib.MAX_CATALOG)
        if raw != app_release.get(url + contract.FULL_MANIFEST, lib.MAX_CATALOG):
            raise ValueError("Published manifest differs from the full ZIP")
        patches = Path(tmp) / version
        patches.mkdir()
        pack = archive.bundle_name(version)
        for name in contract.required(contract.normalized(version))["patch"]:
            data = app_release.get(url + name, lib.MAX_PACKAGE if name == pack else lib.MAX_CATALOG)
            if name == contract.PATCH_MANIFEST:
                name = "manifest.json"
            elif name == "Patches-SHA256SUMS":
                name = "SHA256SUMS"
                data = data.replace(b"  LumaFlash-patches.json\n", b"  manifest.json\n")
            (patches / name).write_bytes(data)
        write_build(json.loads(raw), firmware, patches, output)


def write_build(doc, firmware, patches, output):
    if output.exists() or output.is_symlink():
        raise ValueError("Use a fresh application build directory")
    commit = package.git("rev-parse", "HEAD").decode().strip()
    if doc["commit"] != commit or publisher.record(doc) != json.loads(
            package.git("show", commit + ":scripts/firmware/release.json")):
        raise ValueError("Snapshot does not match the checked-out release record and commit")
    version = doc["version"]
    publisher.verify_legacy(patches, doc)
    bundle, spec = package.reviewed(firmware)
    changes = archive.table(json.loads((patches / "manifest.json").read_bytes()))
    for target, row in changes.items():
        if bundle.select(target, key="6B21").sha256 != row["sha256"]:
            raise ValueError(f"Different patch result for {target}")
    pack = archive.bundle_name(version)
    patch = lib.read(patches / pack, lib.MAX_PACKAGE)
    source = package.sources(commit)
    spec.update(sourceSize=len(source), sourceSha256=lib.sha(source))
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        tree = Path(tmp) / "app"
        # Only extract locally generated, path-checked regular Git blobs.
        with zipfile.ZipFile(io.BytesIO(source)) as files:
            files.extractall(tree)
        bind(tree, spec, pack, lib.sha(patch))
        folder = tree / "changes"
        folder.mkdir(exist_ok=True)
        (folder / firmware.name).write_bytes(lib.checked(lib.read(firmware, lib.MAX_PACKAGE), spec["sha256"]))
        (folder / pack).write_bytes(patch)
        (folder / f"LumaFlash-Sources-{version}.zip").write_bytes(source)
        tree.rename(output)
    print(f"Prepared {len(changes)} targets for {version} from {commit} in {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--published", action="store_true", help="Download the already published page for verification")
    parser.add_argument("snapshot", type=Path, nargs="?")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.published == bool(args.snapshot):
        parser.error("Provide either a snapshot directory or --published")
    if args.published:
        published(args.output)
    else:
        prepare(args.snapshot, args.output)
