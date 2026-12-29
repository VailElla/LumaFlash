"""Seal tested CI inputs and bind the locally signed payloads to that exact run."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from flasher import release_contract as contract


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inputs(root, run, source):
    if not re.fullmatch("[1-9][0-9]*", run) or not re.fullmatch("[0-9a-f]{40}", source):
        raise ValueError("Invalid CI run or source")
    names = {f"LumaFlash-{part}-{source}" for part in ("Firmware", "Windows", "Android")}
    if {p.name for p in root.iterdir()} - {"handoff.json"} != names:
        raise ValueError("Expected three matching CI artifacts")
    files = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError("Invalid handoff file")
        if path.is_file() and path != root / "handoff.json":
            files[path.relative_to(root).as_posix()] = digest(path)
    firmware = root / f"LumaFlash-Firmware-{source}"
    doc = json.loads((firmware / "full/assets/manifest.json").read_bytes(), object_pairs_hook=contract.pairs)
    if doc["commit"] != source or not (firmware / "legacy" / doc["version"] / "manifest.json").is_file():
        raise ValueError("Mismatched firmware snapshot")
    for lane, name in (("Windows", "LumaFlash.exe"), ("Android", "app-release-unsigned.apk")):
        if {p.name for p in (root / f"LumaFlash-{lane}-{source}").iterdir()} != {name}:
            raise ValueError("Unexpected CI payload")
    return dict(run=run, source=source, version=contract.normalized(doc["version"]), files=files)


def checked(root, run, source):
    actual = inputs(root, run, source)
    if actual != json.loads((root / "handoff.json").read_bytes(), object_pairs_hook=contract.pairs):
        raise ValueError("CI handoff changed")
    return actual


def fetch(root, run, source):
    if root.exists() or not run.isdecimal():
        raise ValueError("Use a new directory and a numeric run ID")
    repo = contract.OWNER
    keys = "conclusion,event,headBranch,headSha,workflowName,attempt"
    data = json.loads(subprocess.check_output(["gh", "run", "view", run, "-R", repo, "--json", keys]))
    attempt = data.pop("attempt")
    if data != dict(conclusion="success", event="workflow_dispatch", headBranch="main",
                    headSha=source, workflowName="Unified release"):
        raise ValueError("Expected successful dispatch on the reviewed main commit")
    subprocess.run(["gh", "run", "download", run, "-R", repo, "--name",
                    f"LumaFlash-Handoff-{run}-{attempt}", "--dir", root], check=True)
    return checked(root, run, source)


def apk_contents(path):
    with zipfile.ZipFile(path) as apk:
        if len(apk.namelist()) != len(set(apk.namelist())):
            raise ValueError("Duplicate APK member")
        return {name: hashlib.sha256(apk.read(name)).hexdigest() for name in apk.namelist()
                if not re.fullmatch(r"META-INF/(MANIFEST[.]MF|[^/]+[.](SF|RSA|DSA|EC))", name, re.I)}


def verify(root, result, staged, *, remote=False):
    source, run, version = (result[k] for k in ("source", "run", "version"))
    receipt = checked(root, run, source)
    if receipt["version"] != version or contract.version_key(version) <= contract.version_key(contract.FIRST_UNIFIED):
        raise ValueError("Wrong handoff version")
    if remote:
        with tempfile.TemporaryDirectory() as tmp:
            if fetch(Path(tmp) / "ci", run, source) != receipt:
                raise ValueError("Local inputs differ from the successful CI run")
    app = f"LumaFlash-{version}-"
    windows = root / f"LumaFlash-Windows-{source}" / "LumaFlash.exe"
    android = root / f"LumaFlash-Android-{source}" / "app-release-unsigned.apk"
    if digest(staged / (app + "Windows-x64.exe")) != digest(windows):
        raise ValueError("Windows executable differs from CI")
    apk = staged / (app + "Android.apk")
    if apk_contents(apk) != apk_contents(android):
        raise ValueError("Android payload differs from CI")
    if remote:
        from flasher.app_release import SIGNER
        info = subprocess.check_output(["apksigner", "verify", "--verbose", "--print-certs", apk], text=True)
        if re.findall(r"Signer #\d+ public key SHA-256 digest: ([a-f0-9]+)", info) != [SIGNER]:
            raise ValueError("Unexpected Android signing key")
    snapshot = root / f"LumaFlash-Firmware-{source}"
    full = snapshot / "full/assets"
    patches = snapshot / "legacy" / contract.firmware_version(version)
    for folder, name in ((full, contract.FULL_MANIFEST), (patches, contract.PATCH_MANIFEST)):
        for path in [folder / "manifest.json", *folder.glob("*.zip")]:
            if digest(path) != digest(staged / (name if path.name == "manifest.json" else path.name)):
                raise ValueError("Firmware differs from CI")
    mac = json.loads((root.parent / "mac-verification.json").read_bytes(), object_pairs_hook=contract.pairs)
    if mac != dict(run=run, source=source, files={e: digest(staged / (app + "macOS-arm64." + e))
                                                 for e in ("zip", "dmg")}):
        raise ValueError("macOS packages differ from the local verification")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("seal", "fetch", "mac"))
    parser.add_argument("root", type=Path)
    parser.add_argument("--run", required=True)
    parser.add_argument("--source", required=True)
    args = parser.parse_args()
    if args.operation == "fetch":
        fetch(args.root, args.run, args.source)
    elif args.operation == "seal":
        with (args.root / "handoff.json").open("x") as out:
            json.dump(inputs(args.root, args.run, args.source), out, sort_keys=True)
    else:
        if sys.platform != "darwin" or (ROOT / "SOURCE_COMMIT.txt").read_text().strip() != args.source:
            raise ValueError("Expected verified macOS build copy")
        files = {e: digest(ROOT / "dist" / ("LumaFlash-macOS-arm64." + e)) for e in ("zip", "dmg")}
        with (args.root.resolve().parent / "mac-verification.json").open("x") as out:
            json.dump(dict(run=args.run, source=args.source, files=files), out)
