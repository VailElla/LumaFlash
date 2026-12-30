"""Bind a verified same-commit snapshot to a disposable desktop and Android build tree."""
import argparse
import io
import json
import re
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
    for label in ("用随附更新包制作", "Build from bundled update"):
        replace_once(root / "studio/static/messages.json", f"{label} · {old_version}",
                     f"{label} · {spec['version']}")
    pin.write_bytes(archive.json_bytes(spec))


def prepare(snapshot, output):
    full = snapshot / "full"
    doc = publisher.verify(full)
    write_build(doc, full / "assets" / lib.filename(doc["version"]), snapshot / "legacy" / doc["version"], output)


def published(output, tag, commit):
    """Replay the tagged source, even after a later commit changes main's release record."""
    version = tag.removeprefix(contract.PREFIX)
    if tag != contract.PREFIX + contract.published_version(version) or not re.fullmatch("[a-f0-9]{40}", commit):
        raise ValueError("Expected a canonical release tag and full commit SHA")
    if package.git("rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}").decode().strip() != commit:
        raise ValueError("Release tag does not resolve to the requested commit")
    recover(output, tag, commit, app_release.get)


def recover(output, tag, commit, fetch):
    """Validate both staged rehearsals and published downloads against the same source."""
    version = json.loads(package.git("show", commit + ":scripts/firmware/release.json"))["version"]
    if tag != contract.PREFIX + contract.published_version(version):
        raise ValueError("Release tag disagrees with the reviewed record")
    url = contract.DOWNLOAD + tag + "/"
    descriptor = json.loads(fetch(url + contract.DESCRIPTOR, 128 * 1024), object_pairs_hook=contract.pairs)
    if (descriptor["schema"] != contract.SCHEMA or descriptor["tag"] != tag
            or descriptor["version"] != contract.published_version(version) or descriptor["source"] != commit):
        raise ValueError("Published descriptor does not match the selected tag and commit")

    def get(name, limit):
        data = fetch(url + name, limit)
        spec = descriptor["assets"][name]
        return lib.checked(data, spec["sha256"], spec["size"])

    with tempfile.TemporaryDirectory() as tmp:
        firmware = Path(tmp) / lib.filename(version)
        firmware.write_bytes(get(firmware.name, lib.MAX_PACKAGE))
        with lib.verified_zip(firmware.read_bytes()) as z:
            raw = lib.member(z, "manifest.json", lib.MAX_CATALOG)
        if raw != get(contract.FULL_MANIFEST, lib.MAX_CATALOG):
            raise ValueError("Published manifest differs from the full ZIP")
        patches = Path(tmp) / version
        patches.mkdir()
        pack = archive.bundle_name(version)
        patch = get(pack, lib.MAX_PACKAGE)
        (patches / pack).write_bytes(patch)
        (patches / "manifest.json").write_bytes(get(contract.PATCH_MANIFEST, lib.MAX_CATALOG))
        # Local producer checks are retained inside the ZIP and in the root inventory.
        with lib.verified_zip(patch) as z:
            sums = lib.member(z, "SHA256SUMS", lib.MAX_CATALOG)
        (patches / "SHA256SUMS").write_bytes(sums)
        (patches / (pack + ".sha256")).write_bytes(archive.checksums({pack: lib.sha(patch)}))
        write_build(json.loads(raw), firmware, patches, output, commit=commit)


def write_build(doc, firmware, patches, output, *, commit=None):
    if output.exists() or output.is_symlink():
        raise ValueError("Use a fresh application build directory")
    commit = commit or package.git("rev-parse", "HEAD").decode().strip()
    if doc["commit"] != commit or publisher.record(doc) != json.loads(
            package.git("show", commit + ":scripts/firmware/release.json")):
        raise ValueError("Snapshot does not match the selected release record and commit")
    version = doc["version"]
    publisher.verify_legacy(patches, doc)
    bundle, spec = package.reviewed(firmware)
    changes = archive.table(json.loads((patches / "manifest.json").read_bytes()))
    for target, row in changes.items():
        if bundle.select(target).sha256 != row["sha256"]:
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
    print(f"Prepared {len(changes)} targets for {version} from {commit}")


if __name__ == "__main__":
    # Never send a traceback with input or build paths to automated logs.
    import sys
    sys.excepthook = lambda kind, value, tb: print(
        f"Build failed ({kind.__name__})", file=sys.stderr)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--published", action="store_true", help="Download the already published page for verification")
    parser.add_argument("--tag")
    parser.add_argument("--commit")
    parser.add_argument("snapshot", type=Path, nargs="?")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.published == bool(args.snapshot):
        parser.error("Provide either a snapshot directory or --published")
    if args.published:
        if not args.tag or not args.commit:
            parser.error("--published requires --tag and --commit")
        published(args.output, args.tag, args.commit)
    elif args.tag or args.commit:
        parser.error("--tag and --commit require --published")
    else:
        prepare(args.snapshot, args.output)
