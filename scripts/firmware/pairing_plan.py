"""Locate only typed pairing fields, confirmed by independently compiling alternate profiles."""
from flasher import pairing
from flasher.firmware_probe import inspect_firmware


def plan(fw, other, original_size):
    a, b = fw.payload, other.payload
    if len(a) != len(b):
        raise ValueError("Pairing changed application length")
    old, new = pairing.fields(pairing.PUBLIC), pairing.fields(pairing.PROBE)
    sites = []
    for name, value in old.items():
        offset = a.find(value)
        while offset != -1:
            if b[offset:offset + len(value)] == new[name]:
                sites.append([offset, name])
            offset = a.find(value, offset + 1)
    result = dict(sites=sorted(sites), source=fw.sha256, test_sha256=other.sha256)
    # Offsets from the end of the section, FRI, segment and X1T panel footers.
    # The two additional X1T-F/O D5 wrappers extend the rollback table
    # from 96 to 112 bytes. Its CRC still follows the six-byte header.
    x1t = 106 if a[-112:-108] == b[-112:-108] == b"X1M2" else 90
    for distance in (4, 12, 70, x1t):
        start = len(a) - distance
        # X1R and XR store their complete link profile across the -90
        # position. A typed field is never a footer checksum.
        if any(pos < start + 4 and pos + len(old[name]) > start for pos, name in sites):
            continue
        if a[start:start + 4] != b[start:start + 4]:
            if "crc" in result:
                raise ValueError("Ambiguous pairing footer")
            prefix = original_size
            if fw.protocol == "G1" and distance == 12:
                # On X1R the pre-panel application already includes the
                # replay receiver. Its size is recorded by panel_fri.
                from families import panel_fri
                prefix = panel_fri._footer_end(a)
                if not prefix or prefix < original_size or panel_fri._footer_end(b) != prefix:
                    raise ValueError("Invalid G1 panel footer")
            result["crc"] = [start, prefix]
    if pairing.rewrite(fw, result, pairing.PROBE).raw_bytes != other.raw_bytes:
        raise ValueError(f"{fw.filename}: unrecognized pairing layout")
    return result


def build_image(reference, target, inputs):
    import common
    import devices

    mod = devices.load(target)
    raw = (inputs / mod.DEVICE["image"]).read_bytes()
    size = inspect_firmware(raw, filename=reference.filename).payload_size
    opts = common.normalize_options(mod.DEVICE, {})
    with common.local_input_dir(str(inputs)):
        def compile_with(key):
            image, _ = mod.apply(raw, key, options=opts)
            common.validate_patch_output(mod.DEVICE, raw, image, options=opts)
            return image
        fw = inspect_firmware(compile_with(pairing.PUBLIC), filename=reference.filename)
        checks = list(mod.verify(fw.raw_bytes, pairing.PUBLIC, options=opts))
        if not checks or not all(ok for ok, _ in checks):
            raise ValueError(f"{target}: default pairing verification failed")
        other = inspect_firmware(compile_with(pairing.PROBE), filename=fw.filename)
        result = plan(fw, other, size)
        if fw.raw_bytes != reference.raw_bytes:
            raise ValueError(f"{target}: offline and release builds have different default pairing")
        test_key = "A17C"
        actual = pairing.personalize(fw, result, test_key)
        if actual.raw_bytes != compile_with(pairing.parse(test_key)):
            raise ValueError(f"{target}: custom pairing differs from source build")
    return fw, result
