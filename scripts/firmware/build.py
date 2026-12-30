"""One verified output per registered target, always using the public regression profile."""

from __future__ import annotations

import os
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path, PurePosixPath

from .rebuild import FONT_SHA256, LEGACY_SHA256, sha
from . import call_sites, display_check

PUBLIC_KEY = 0xD789  # same public pairing value as selftest and the client matrix
TARGET = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")
EXTENSIONS = {".bin": "G3", ".dfu": "G2", ".fri": "G1"}


def registry() -> dict:
    import devices
    import target_identity

    result = {}
    for name in devices.DEVICE_IDS:
        if not TARGET.fullmatch(name) or name in result:
            raise ValueError(f"Invalid or duplicate target ID: {name!r}")
        device = devices.load(name).DEVICE
        image = PurePosixPath(device["image"])
        if (
            device["id"] != name
            or len(image.parts) != 4
            or image.parts[0] != "devices"
            or image.parts[2] != "firmware"
            or ".." in image.parts
            or "\\" in str(image)
            or image.suffix.lower() not in EXTENSIONS
        ):
            raise ValueError(f"Invalid registry record: {name}")
        identity = target_identity.identify(device)
        if not identity["matched"]:
            raise ValueError(f"{name}: unverified target ({identity['reason']})")
        result[name] = device
    if not result:
        raise ValueError("Device registry is empty")
    return result


def expected() -> dict[str, str]:
    from devices import it32_pr3_delta, v100_thiery_delta

    images = {}
    targets = registry()
    for d in targets.values():
        if images.setdefault(d["image"], d["sha256"]) != d["sha256"]:
            raise ValueError(f"Conflicting input digests for {d['image']}")
    for name, row in v100_thiery_delta.V100_DELTAS.items():
        if targets[name]["sha256"] != row["stock_sha256"]:
            raise ValueError(f"V100 input mismatch: {name}")
        images["baselines/" + name + ".bin"] = row["target_sha256"]
    if targets["it32"]["sha256"] != it32_pr3_delta.STOCK_FILE_SHA256:
        raise ValueError("iT32 input mismatch")
    images["baselines/it32.bin"] = it32_pr3_delta.PR3_FILE_SHA256
    images["baselines/it32-legacy.bin"] = LEGACY_SHA256
    images["fonts/NotoSansSC.ttf"] = FONT_SHA256
    return images


def check_inputs(inputs: Path, required: dict[str, str], copy_to: Path | None = None) -> None:
    """Copy only the listed, verified bytes. Never recurse over a user's input directory."""
    errors = []
    # Numbers correspond to the local inputs --list command. Build logs need no paths.
    for number, (name, digest) in enumerate(sorted(required.items()), 1):
        path = inputs / name
        if not path.is_file():
            errors.append(f"missing input #{number}")
            continue
        data = path.read_bytes()
        if sha(data) != digest:
            errors.append(f"wrong SHA-256 for input #{number}")
            continue
        if copy_to is not None:
            destination = copy_to / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("xb") as out:
                out.write(data)
    if errors:
        raise ValueError(f"{len(errors)} input errors:\n" + "\n".join(errors))


def configure(root: Path) -> None:
    # Both parent and spawn-based workers must resolve the same isolated inputs.
    os.environ.pop("GODOX_AR_SECRET", None)
    os.environ.pop("OPENFLASH_ACTIVE_CONTENT", None)
    os.environ["GODOX_DATA_DIR"] = str(root)
    os.environ["OPENFLASH_DATA_DIR"] = str(root)
    os.environ["LUMAFLASH_BASELINES"] = str(root / "baselines")
    sys.path[:0] = [str(root / "keypatch"), str(root)]


def output_stem(source: Path, name: str, version: str, *, historical=False) -> str:
    if historical:
        prefix = source.stem.replace(" ", "_")
    elif name == "p2400":
        prefix = "P2400_V2.7"
    else:
        # G3 matches the exact model stem, including any Z board suffix.
        # The registry ID is not a hardware name. An app boundary keeps the
        # distribution suffix out of that comparison on both clients.
        model = re.split(r"[_ -]+(?:v[0-9]|rf[0-9]+v[0-9]|app|mask|wz)", source.stem,
                         maxsplit=1, flags=re.I)[0]
        # Android checks these two trailing edition markers separately.
        edition = {"it32_wz": "_WZ", "ad200a": "_VerA"}.get(name, "")
        prefix = model.replace(" ", "_") + "_app" + edition
    return f"{prefix}_LumaFlash_{name}_{version}"


def one(job: tuple[str, Path, str, Path | None]) -> dict:
    import common
    import selftest
    import target_identity

    import devices

    name, folder, version, reference = job
    mod = devices.load(name)
    info = mod.DEVICE
    source = Path(info["image"])
    raw = common.checked_source(info, source.read_bytes())
    identity = target_identity.identify(info)
    parts = getattr(getattr(mod, "SPEC", None), "x5_subs", ())
    target_identity.verify_components(identity, raw, parts)
    options = common.normalize_options(info, {})
    if name.startswith("x3pro") and options.get("led_mgr") is not True:
        raise ValueError(f"{name}: standard firmware requires LumaSync")
    image, _ = mod.apply(raw, PUBLIC_KEY, options=options)
    common.validate_patch_output(info, raw, image, options=options)
    program = call_sites.payload(mod, raw)
    avr = source.suffix.lower() == ".fri"
    application = call_sites.payload(mod, image)
    call_sites.check(program, application, avr=avr)
    display_check.verify(name, mod, application)
    if image == raw:
        raise ValueError(f"{name}: unchanged input")
    if reference is not None and image != (reference / name).read_bytes():
        raise ValueError(f"{name}: differs from the required reference image")
    checks = list(mod.verify(image, PUBLIC_KEY, options=options))
    if not checks:
        raise ValueError(f"{name}: empty verification result")
    checks.extend(selftest.lead_cross_check(name, image, PUBLIC_KEY))
    failed = [why for passed, why in checks if not passed]
    if failed:
        raise ValueError(f"{name}: failed {len(failed)} checks, first: {failed[0]}")
    variants = 0
    for label, _, variant, results in selftest.verify_variants(mod, raw, PUBLIC_KEY):
        for passed, why in results:
            if not passed:
                raise ValueError(f"{name}: option variant ({label}): {why}")
        application = call_sites.payload(mod, variant)
        call_sites.check(program, application, avr=avr)
        display_check.verify(name, mod, application)
        variants += 1
    suffix = source.suffix.lower()
    filename = output_stem(source, name, version) + suffix
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", filename):
        raise ValueError(f"Unsupported output filename for {name}")
    with (folder / filename).open("xb") as out:
        out.write(image)
    return {
        "id": name,
        "model": target_identity.display_model(info["model"]),
        "kind": info["kind"],
        "source": source.name,
        "generation": identity["generation"],
        **({"components": identity["components"]} if identity["components"] else {}),
        "board": identity["board"],
        "mount": identity["mount"],
        "input_version": identity["input_version"],
        "catalog_matched": identity["matched"],
        "input_sha256": info["sha256"],
        "filename": filename,
        "sha256": sha(image),
        "size": len(image),
        "checks": len(checks),
        "variants": variants,
        "options": options,
    }


def build(root: Path, folder: Path, version: str, jobs: int, reference: Path | None) -> list:
    import display_version
    if re.match(r"^(?:20)?[0-9]{2}\.", version) and version != display_version.RELEASE:
        raise ValueError(f"Expected the committed firmware version {display_version.RELEASE}")
    ids = sorted(registry())
    if reference is not None and set(ids) != {p.name for p in reference.iterdir() if p.is_file()}:
        raise ValueError("Reference and registry have different target sets")
    folder.mkdir()
    with ProcessPoolExecutor(max_workers=jobs, initializer=configure, initargs=(root,)) as pool:
        results = list(pool.map(one, ((i, folder, version, reference) for i in ids)))
    if [r["id"] for r in results] != ids:
        raise ValueError("Incomplete output set")
    print(
        f"Verified {len(results)} targets ({sum(r['checks'] for r in results)} checks, "
        f"{sum(r['variants'] for r in results)} option variants)",
        flush=True,
    )
    return results
