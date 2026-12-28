"""Authenticated *application* releases. No firmware, custom feeds or remote paths."""
from __future__ import annotations

import base64
import binascii
import datetime
import hashlib
import json
import re
import threading
import urllib.error
import urllib.request
from concurrent.futures import Future
from dataclasses import dataclass
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

# SHA-256 of DER SubjectPublicKeyInfo from the published standalone Android
# signing certificate. Only a release operator holding that key can sign a feed.
SIGNER = "b2f202f76a7a8263fdaf8d5b94d7beb10fa2713f16341027b7e289a655f05fbb"
DOMAIN = b"LumaFlash app update v1\n"
INDEX = "https://api.github.com/repos/VailElla/LumaFlash/releases?per_page=30"
DOWNLOAD = "https://github.com/VailElla/LumaFlash/releases/download/apps-"
MANIFEST = "LumaFlash-updates.json"
HOSTS = {"github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}
SUFFIXES = {
    "macOS-arm64": ".zip", "macOS-x86_64": ".zip", "Windows-x64": ".exe",
    "Linux-x64": "", "Linux-arm64": "", "Android": ".apk", "Studio": ".zip",
}
MIB = 1024 * 1024
MANIFEST_LIMIT = 16 * 1024
DIGEST = re.compile(r"[a-f0-9]{64}")


class StartupIndex:
    """One public release listing for both automatic checks in this launch only."""
    def __init__(self):
        self._lock = threading.Lock()
        self._result = Future()

    def read(self, fetch):
        with self._lock:
            if not self._result.done():
                try:
                    self._result.set_result(fetch(INDEX, 2 * MIB))
                except Exception as exc:
                    self._result.set_exception(exc)
        return self._result.result()


def version_key(value: str) -> tuple[int, int, int, int]:
    """Accept historical YYYY.MM.DD and YY.MM.DD, with an optional numeric revision."""
    if not isinstance(value, str) or not re.fullmatch(
            r"(?:20)?[0-9]{2}\.[0-9]{1,2}\.[0-9]{1,2}(?:\.[1-9][0-9]{0,5})?", value):
        raise ValueError("Invalid application version")
    year, month, day, *revision = map(int, value.split("."))
    date = datetime.date(2000 + year % 100, month, day)
    return date.year, month, day, revision[0] if revision else 0


@dataclass(frozen=True)
class Asset:
    version: str
    target: str
    size: int
    sha256: str
    core: str = ""

    @property
    def name(self):
        return f"LumaFlash-{self.version}-{self.target}{SUFFIXES[self.target]}"

    @property
    def url(self):
        return f"{DOWNLOAD}{self.version}/{self.name}"


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate application metadata")
    return obj


def _object(data):
    obj = json.loads(data.decode("utf-8"), object_pairs_hook=_unique)
    if not isinstance(obj, dict):
        raise ValueError("Invalid application metadata")
    return obj


def verified_payload(envelope: bytes, domain: bytes) -> dict:
    """Check the release signer and a caller-selected, fixed protocol domain first."""
    if len(envelope) > MANIFEST_LIMIT:
        raise ValueError("Oversized application manifest")
    try:
        doc = _object(envelope)
        if doc.keys() != {"key", "signed", "signature"}:
            raise ValueError("Invalid application envelope")
        key, payload, signature = (base64.b64decode(doc[name], validate=True)
                                   for name in ("key", "signed", "signature"))
        if hashlib.sha256(key).hexdigest() != SIGNER:
            raise ValueError("Unknown application signer")
        public = serialization.load_der_public_key(key)
        if not isinstance(public, rsa.RSAPublicKey):
            raise ValueError("Unexpected key type")
        public.verify(signature, domain + payload, padding.PKCS1v15(), hashes.SHA256())
        return _object(payload)
    except (KeyError, TypeError, binascii.Error, InvalidSignature, RecursionError) as exc:
        raise ValueError("Invalid release manifest or signature") from exc


def verify(envelope: bytes, expected: str | None = None) -> dict[str, Asset]:
    """Verify exact bytes before parsing the signed portion, including on cache hits."""
    try:
        body = verified_payload(envelope, DOMAIN)
        if body.keys() != {"schema", "version", "assets"} or body["schema"] != "lumaflash-apps-1":
            raise ValueError("Invalid application schema")
        version = body["version"]
        version_key(version)
        if expected is not None and version != expected:
            raise ValueError("Application tag mismatch")
        if not isinstance(body["assets"], dict) or not body["assets"]:
            raise ValueError("Missing application assets")
        result = {}
        for target, row in body["assets"].items():
            fields = {"sha256", "size", "core"} if target == "Studio" else {"sha256", "size"}
            if target not in SUFFIXES or not isinstance(row, dict) or row.keys() != fields:
                raise ValueError("Unknown application asset")
            size, digest, core = row["size"], row["sha256"], row.get("core", "")
            limit = {"Studio": 4, "Android": 64}.get(target, 192) * MIB
            if (type(size) is not int or not 0 < size <= limit or not DIGEST.fullmatch(digest)
                    or (target == "Studio" and not DIGEST.fullmatch(core))):
                raise ValueError("Invalid application asset")
            result[target] = Asset(version, target, size, digest, core)
        return result
    except (KeyError, TypeError, binascii.Error, InvalidSignature, RecursionError) as exc:
        raise ValueError("Invalid application manifest or signature") from exc


def _trusted(url):
    parsed = urlsplit(url)
    if len(url) > 8192 or parsed.scheme != "https" or parsed.netloc not in HOSTS or parsed.fragment:
        raise ValueError("Untrusted application redirect")
    return url


class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, _trusted(newurl))


def retry_at(error, now):
    """Use GitHub's anonymous quota window without requesting user credentials."""
    if not isinstance(error, urllib.error.HTTPError) or error.code not in (403, 429):
        return 0
    headers = error.headers or {}
    delay = headers.get("Retry-After", "")
    reset = headers.get("X-RateLimit-Reset", "")
    exhausted = headers.get("X-RateLimit-Remaining") == "0"
    if not (delay or exhausted or error.code == 429):
        return 0
    seconds = int(delay) if re.fullmatch("[0-9]{1,8}", delay) else 0
    epoch = int(reset) if exhausted and re.fullmatch("[0-9]{1,11}", reset) else 0
    return max(now + seconds, epoch, now + 60) + 1


def get(url, limit):
    """Bound sequential reads, including responses without a declared size."""
    request = urllib.request.Request(url if url == INDEX else _trusted(url),
                                     headers={"User-Agent": "LumaFlash-App-Updates/1"})
    with urllib.request.build_opener(_Redirect()).open(request, timeout=15) as response:
        length = response.length
        if response.status != 200 or (length is not None and length > limit):
            raise ValueError("Invalid application download")
        data = response.read(limit + 1)
        if len(data) > limit or (length is not None and len(data) != length):
            raise ValueError("Incomplete or oversized application download")
        return data


def candidates(index: bytes, current: str, target: str) -> list[str]:
    """The unsigned index discovers versions only. Never follow URLs from it."""
    items = json.loads(index)
    if not isinstance(items, list):
        raise ValueError("Invalid application release index")
    installed = version_key(current)
    found = {}
    for item in items:
        if (not isinstance(item, dict) or item.get("draft") is not False
                or item.get("prerelease") is not False):
            continue
        tag = item.get("tag_name")
        if not isinstance(tag, str) or not tag.startswith("apps-"):
            continue
        version = tag[5:]
        try:
            key = version_key(version)
        except ValueError:
            continue
        if key <= installed or not isinstance(item.get("assets"), list):
            continue
        names = {a["name"] for a in item["assets"]
                 if isinstance(a, dict) and isinstance(a.get("name"), str)}
        name = Asset(version, target, 0, "").name
        if MANIFEST in names and (name in names or f"LumaFlash-{version}-Studio.zip" in names):
            found[version] = key
    return sorted(found, key=found.get, reverse=True)
