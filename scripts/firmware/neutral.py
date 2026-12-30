"""Independent replay of the original construction and the final layout."""
import hashlib
from identity_output import TARGETS, transform


def review_build(name, source, key, *, options=None):
    """Build the review layer only on a verified device build, never on archive data."""
    import common
    import devices

    if name not in TARGETS:
        raise ValueError("Unreviewed target")
    mod = devices.load(name)
    if hashlib.sha256(source).hexdigest() != mod.DEVICE["sha256"]:
        raise ValueError("Unexpected input image")
    opts = common.normalize_options(mod.DEVICE, options or {})
    reference, _ = mod.apply.__wrapped__(source, key, options=opts)
    common.validate_patch_output(mod.DEVICE, source, reference, options=opts)
    checks = list(mod.verify(reference, key, options=opts))
    if not checks or not all(ok for ok, _ in checks):
        raise ValueError("Pre-transform build failed verification")
    candidate = transform(name, reference)
    common.validate_patch_output(mod.DEVICE, source, candidate, options=opts)
    return candidate
