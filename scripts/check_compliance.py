#!/usr/bin/env python3
"""Audit actual Git objects. Local rules never need to be committed or sent to CI."""

from __future__ import annotations

import argparse
import ast
import base64
import binascii
import json
import os
import re
import subprocess
import sys
import zlib
from html import unescape
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

BLOCKED_SUFFIXES = {
    ".7z",
    ".a",
    ".aab",
    ".apk",
    ".bin",
    ".binlog",
    ".bmp",
    ".bndb",
    ".class",
    ".db",
    ".dfu",
    ".dll",
    ".dmg",
    ".dylib",
    ".elf",
    ".exe",
    ".fri",
    ".ghidra",
    ".gif",
    ".gz",
    ".hex",
    ".i64",
    ".ico",
    ".idb",
    ".ipa",
    ".jar",
    ".jks",
    ".jpeg",
    ".jpg",
    ".key",
    ".keystore",
    ".lfp",
    ".log",
    ".map",
    ".msi",
    ".o",
    ".out",
    ".p12",
    ".pdf",
    ".pem",
    ".pfx",
    ".png",
    ".pyd",
    ".rar",
    ".s19",
    ".so",
    ".sqlite",
    ".sys",
    ".tar",
    ".webp",
    ".xz",
    ".z",
    ".zip",
}
LOCAL_FILES = {
    "keypatch/key.txt",
    "key_presets.json",
    "terms.txt",
    ".env",
    "local.properties",
    "credentials.json",
    "official_sources.json",
    ".netrc",
}
LOCAL_DIRS = {
    ".git",
    ".local",
    ".artifacts",
    ".venv",
    "work",
    "vendor",
    "baselines",
    "inputs",
    "firmware-archive",
    "input-registry",
    "__pycache__",
    "node_modules",
}
CREDENTIAL = re.compile(
    r"(?<![A-Za-z0-9_])(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{60,}|"
    r"sk-(?:proj-)?[\w-]{32,}|AKIA[0-9A-Z]{16})|-----BEGIN (?:\w+ )?PRIVATE KEY-----|"
    r"https?://[^/\s:@]+:[^/\s@]+@"
)
LOCAL_PATH = re.compile(
    r"/(?:Users|Volumes)/[^/\s]+/|[A-Za-z]:[\\/]+Users[\\/]+[^\\/\s]+[\\/]", re.IGNORECASE
)
ESCAPE = re.compile(r"\\(?:u([0-9a-fA-F]{4})|U([0-9a-fA-F]{8}))")
HEX = re.compile(r"[a-fA-F0-9]{12,}")
BASE64 = re.compile(r"[A-Za-z0-9+/]{12,}={0,2}")
MAX_BYTES = 1_000_000


def rules(path: Path | None) -> tuple[str, ...]:
    if path is None:
        return ()
    terms = tuple(
        line.strip() for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()
    )
    if not terms or len(set(terms)) != len(terms):
        raise ValueError("Local rules must be nonempty, distinct lines")
    return terms


def safe_path(name: str) -> None:
    path = PurePosixPath(name.lower())
    if (
        path.is_absolute()
        or ".." in path.parts
        or "\\" in name
        or any(ord(c) < 32 for c in name)
        or path.suffix in BLOCKED_SUFFIXES
        or (path.name == "agents.md" and name != "AGENTS.md")
        or path.name in LOCAL_FILES
        or path.as_posix() in LOCAL_FILES
        or path.name.startswith(".env.")
        or set(path.parts) & LOCAL_DIRS
        or path.match("docs/compliance-*.md")
        or re.match(r"devices/[^/]+/(ghidra|re|analysis|src|scratch|out|evidence)/", str(path))
        or re.match(r"devices/[^/]+/firmware/(?!\.gitkeep$|readme\.md$)", str(path))
    ):
        raise ValueError("local-only path or prohibited asset")


def check_text(text: str, terms: tuple[str, ...]) -> None:
    if CREDENTIAL.search(text) or LOCAL_PATH.search(text):
        raise ValueError("possible credential or personal path")
    if terms:
        plain = unquote(unescape(text))
        plain = ESCAPE.sub(lambda m: chr(int(m[1] or m[2], 16)), plain)
        if any(word in text or word in plain for word in terms):
            raise ValueError("local text restriction")


def check_bytes(data: bytes, terms: tuple[str, ...]) -> None:
    for word in terms:
        for encoding in ("utf-8", "utf-16-le", "utf-16-be", "gbk"):
            try:
                pattern = word.encode(encoding)
            except UnicodeEncodeError:
                continue
            if pattern in data:
                raise ValueError("local restriction in encoded data")


def check_python(data: bytes, terms: tuple[str, ...]) -> None:
    # Parse literals without importing the target. Adjacent string tokens fold into one value.
    parsed = ast.parse(data)
    for node in ast.walk(parsed):
        if not isinstance(node, ast.Constant):
            continue
        item = node.value
        if isinstance(item, bytes):
            check_bytes(item, terms)
        elif isinstance(item, str):
            if any(t in item for t in terms):
                raise ValueError("local restriction in a Python literal")
            if len(item) < 12:
                continue
            flat = "".join(item.split())
            if len(flat) % 2 == 0 and HEX.fullmatch(flat):
                check_bytes(bytes.fromhex(flat), terms)
            elif len(flat) % 4 == 0 and BASE64.fullmatch(flat):
                if len(flat) > 64_000:
                    raise ValueError("oversized encoded block")
                try:
                    blob = base64.b64decode(flat, validate=True)
                except binascii.Error:
                    continue
                check_bytes(blob, terms)
                if blob.startswith((b"x\x01", b"x\x9c", b"x\xda")):
                    try:
                        decoded = zlib.decompressobj().decompress(blob, MAX_BYTES + 1)
                    except zlib.error:
                        continue
                    if len(decoded) > MAX_BYTES:
                        raise ValueError("oversized compressed block")
                    check_bytes(decoded, terms)


def check_registry(name, data):
    """Input transports and enrollment files are never application resources."""
    path = PurePosixPath(name.lower())
    if path.name == "official_sources.json" or "input-registry" in path.parts:
        raise ValueError("local input registry")
    # Renaming a registry to an unrelated extension must not bypass inspection.
    if path.suffix != ".json" and not data[:256].lstrip().startswith((b"{", b"[")):
        return

    def inspect(row):
        if ({"expected_filename", "urls"} <= row.keys()
                or {"path", "sha256"} <= row.keys() and "/firmware/" in str(row["path"])
                or {"shared", "baselines", "pages"} <= row.keys()
                or any(key.lower().endswith((".bin", ".dfu", ".fri"))
                       and isinstance(value, str) and value.lower().endswith((".bin", ".dfu", ".fri"))
                       for key, value in row.items())):
            raise ValueError("local input mapping")
        return row
    try:
        json.loads(data, object_hook=inspect)
    except (UnicodeError, json.JSONDecodeError):
        if path.suffix == ".json":
            raise


def check_blob(name: str, data: bytes, terms: tuple[str, ...], *, historical_registry=False) -> None:
    if (
        len(data) > MAX_BYTES
        or b"\0" in data
        or data.startswith((b"MZ", b"PK\x03\x04", b"%PDF", b"\x7fELF"))
    ):
        raise ValueError("binary, archive or oversized file")
    if not historical_registry:
        check_registry(name, data)
    source = data.decode("utf-8-sig")
    if source.startswith("version https://git-lfs.github.com/spec/"):
        raise ValueError("external asset pointer")
    check_text(source, terms)
    if name.endswith(".py"):
        check_python(data, terms)
    if re.search(r"\b(?:_DELTA_ZLIB_B64|delta_b64)\b\s*['\"]?\s*[:=]\s*\(", source):
        raise ValueError("embedded firmware delta")


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", "--no-replace-objects", *args])


def entries(commit: str | None):
    listing = git("ls-tree", "-rz", commit) if commit else git("ls-files", "--stage", "-z")
    for line in listing.split(b"\0"):
        if not line:
            continue
        header, name = line.split(b"\t", 1)
        mode, kind, oid = header.decode().split()
        if commit is None:
            if oid != "0":
                raise ValueError("Unmerged index")
            oid = kind
        if mode not in {"100644", "100755"}:
            raise ValueError("Symlinks and submodules require separate review")
        yield name.decode(), oid


# The public main branch already contained three versions of this one file.
# Apply its original text audit only inside that immutable ancestry. A new
# commit reintroducing the exact same blob must still fail the current policy.
PUBLIC_BASE = "56c0018e1f9184430cb3438f5f008a38ddb9341d"


def audit(ref: str | None, terms: tuple[str, ...], history: bool, labels=()) -> None:
    if history and not ref:
        raise ValueError("Specify --ref for a history check")
    for label in [*labels, ref or "INDEX"]:
        check_text(label, terms)
    if ref:
        oid = git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()
        if history and git("rev-parse", "--is-shallow-repository").strip() != b"false":
            raise ValueError("History checks require a complete clone")
        revisions = git("rev-list", oid).decode().splitlines() if history else [oid]
    else:
        revisions = [None]
    legacy = set()
    if history and PUBLIC_BASE in revisions:
        legacy = set(git("rev-list", PUBLIC_BASE).decode().splitlines()) - {oid}
    seen = set()
    count = 0
    with subprocess.Popen(
        ["git", "--no-replace-objects", "cat-file", "--batch"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as cat:
        try:
            for revision in revisions:
                if revision:
                    check_text(git("cat-file", "commit", revision).decode(), terms)
                files = list(entries(revision))
                if not files:
                    raise ValueError("Empty source tree")
                for name, blob in files:
                    check_text(name, terms)
                    try:
                        historical = revision in legacy and name == "studio/official_sources.json"
                        if not historical:
                            safe_path(name)
                        key = (blob, name.endswith(".py"), name.lower().endswith(".json"), historical)
                        if key in seen:
                            continue
                        seen.add(key)
                        cat.stdin.write((blob + "\n").encode())
                        cat.stdin.flush()
                        header = cat.stdout.readline().decode().split()
                        if (
                            len(header) != 3
                            or header[:2] != [blob, "blob"]
                            or int(header[2]) > MAX_BYTES
                        ):
                            raise ValueError("missing, invalid or oversized Git object")
                        data = cat.stdout.read(int(header[2]))
                        if len(data) != int(header[2]) or cat.stdout.read(1) != b"\n":
                            raise ValueError("truncated Git object")
                        check_blob(name, data, terms, historical_registry=historical)
                    except (ValueError, SyntaxError) as exc:
                        raise ValueError(f"{revision or 'INDEX'}: {name}: {exc}") from exc
                count += len(files)
        finally:
            cat.stdin.close()
        if cat.wait():
            raise RuntimeError("Git object reader failed")
    print(
        f"Pass: {len(revisions)} tree(s), {count} paths, {len(seen)} unique blobs, "
        f"{len(terms)} local rules"
    )


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--ref", help="Git revision to check, defaults to the staged index")
    cli.add_argument("--history", action="store_true")
    cli.add_argument("--label", action="append", default=[], help="Outgoing ref or repository name")
    cli.add_argument("--denylist", type=Path, default=os.environ.get("LOCAL_DENYLIST_FILE"))
    args = cli.parse_args()
    try:
        audit(args.ref, rules(args.denylist), args.history, args.label)
    except (ValueError, OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Audit failed: {exc}")


if __name__ == "__main__":
    main()
