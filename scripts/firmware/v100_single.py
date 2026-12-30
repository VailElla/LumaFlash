"""Build and verify the single-contact edition independently of archive compression."""
import base64
import os

from flasher import local_patch, pairing, v100_catalog
from flasher.firmware_probe import inspect_firmware
from . import archive, exposure
from .pairing_plan import plan


def build(doc, local, inputs):
    from families import v100_single as linker
    from devices.v100_thiery_delta import V100_DELTAS

    os.environ["LUMAFLASH_BASELINES"] = str(inputs / "baselines")
    row = v100_catalog.metadata(doc["targets"], doc["version"])
    # Check private build inputs here. Edition metadata only binds finished outputs.
    if any(t["input_sha256"] != V100_DELTAS[t["id"]]["stock_sha256"]
           for t in doc["targets"] if t["id"] in row["outputs"]):
        raise ValueError("V100 build input mismatch")
    ref = next(r for r in doc["targets"] if r["id"] == v100_catalog.REFERENCE)
    base = (local / "firmware" / ref["filename"]).read_bytes()

    def compile_with(key):
        return inspect_firmware(linker.build(inputs, key), filename=row["filename"])

    fw = compile_with(pairing.PUBLIC)
    import devices
    from . import display_check
    display_check.verify(v100_catalog.REFERENCE, devices.load(v100_catalog.REFERENCE), fw.raw_bytes)
    exposure.check_image(row["id"], fw.raw_bytes)
    probe = compile_with(pairing.PROBE)
    changes = local_patch.encode(base, fw.raw_bytes)
    row.update(sha256=fw.sha256, pairing_plan=plan(fw, probe, fw.file_size),
               delta_sha256=local_patch.sha(changes), delta=base64.b64encode(changes).decode("ascii"))
    doc[v100_catalog.FIELD] = row
    v100_catalog.validate(doc)
    for key, reference in ((pairing.DEFAULT, fw), ("2867", probe), ("A17C", compile_with(0xA17C))):
        if v100_catalog.materialize(row, base, key).raw_bytes != reference.raw_bytes:
            raise ValueError("V100 single-contact pairing or packaging differs from the source build")
    return fw


def info(doc):
    row = doc[v100_catalog.FIELD]
    item = {k: v for k, v in row.items() if k not in ("pairing_plan", "delta", "delta_sha256", "reference")}
    item.update(edition="单触点", release=doc["version"], commit=doc["commit"],
                pairing=doc["pairing"], note=v100_catalog.HELP)
    return archive.json_bytes(item)
