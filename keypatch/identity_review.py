"""Recognize a complete reviewed descriptor layout before standard device verification.

The release inventory is separate. No ranges are skipped: every replacement has
an exact value, and the ordinary verifier must still accept the restored image.
"""
from functools import wraps
import common
from identity_output import fields as _fields, neutral_output, _FRAME


def _restore(info, image, options):
    name = info["id"]
    override = common.normalize_options(info, options).get("sony_oem_fix", True)
    fields = tuple(_fields(name, sony_oem_fix=override))
    start, first = fields[0]
    if image[start:start + len(first)] != first:
        return image  # Legacy layout. Its normal reconstruction must still be exact.
    source = common.checked_source(info)
    common.validate_patch_output(info, source, image, options=options)
    out = bytearray(image)
    for offset, expected in fields:
        end = offset + len(expected)
        if image[offset:end] != expected:
            raise ValueError("Unrecognized descriptor or model frame")
        out[offset:end] = source[offset:end]
    if name == "v480s" and override:
        # The pre-existing OEM patch, not the stock file, owns these STRB sites.
        pos = _FRAME[name]
        out[pos + 0xE3:pos + 0xE5] = bytes.fromhex("0172")
        out[pos + 0xE7:pos + 0xE9] = bytes.fromhex("4172")
    if name in _FRAME and name != "v100s":
        import container

        # Authenticate the original trailer before reconstructing its predecessor.
        parsed = container.verify(image)
        if not parsed["ok"]:
            raise ValueError("Invalid model frame container")
        return container.build(bytes(out[:parsed["payload"]]), parsed["name"])
    return bytes(out)


def reviewed_layout(info, apply, *, runtime=None):
    def decorate(verify):
        @wraps(verify)
        def checked(patched, key, options=None):
            try:
                prior = _restore(info, patched, options)
                if prior is not patched:
                    # Compare every byte, including the original container name and
                    # regions the hardware emulators do not execute.
                    original = common.checked_source(info)
                    expected, _ = apply.__wrapped__(original, key, options=common.normalize_options(info, options))
                    if prior != expected:
                        return [(False, "Restored image differs from the selected device build")]
            except (OSError, ValueError, common.PatchError) as exc:
                return [(False, str(exc))]
            checks = list(verify(prior, key, options=options))
            if prior is not patched and checks and all(ok for ok, _ in checks):
                checks.append((True, "Verified exact descriptor and model fields"))
                if runtime and common.normalize_options(info, options).get("sony_oem_fix", True):
                    checks.extend(runtime(patched))
            return checks
        return checked
    return decorate
