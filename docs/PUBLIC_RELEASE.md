# Using a LumaFlash release

[Desktop apps](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.28.1) · [Android](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.1/LumaFlash-2026.12.28.1-Android.apk) · [Firmware updates](https://github.com/VailElla/LumaFlash/releases/latest)

The public ZIP contains **125 change files**, `manifest.json` and `SHA256SUMS`. The manifest can also carry an optional LumaSync change set for each of the five X3 Pro mounts. Every choice requires the matching local input. The archive contains no base firmware, external baselines or complete images. Do not send a ZIP or an `.lfp` file to a device.

For X3 Pro, choose the matching mount, then **LumaSync 联动试用版** on the desktop or Android device. On desktop, select the edition before the preparation method. On Android, choose a source first. Earlier packages offer only the standard edition. The linked edition outputs panel events. Bluetooth forwarding and physical light response remain unverified. [Panel workflow](X3PRO-LUMASYNC.md)

**X3 Pro N** accepts two verified V1.14 inputs in the desktop guide. Use automatic preparation or a local build with the dual-controller TTL trial unchecked to keep the shoe firmware intact. The N change sets in this ZIP and on Android require the 1,939,048-byte input and modify the shoe in both editions.

## Choose a local input

Check the hardware label, mount and board revision first. Find your target ID in [the manifest](https://github.com/VailElla/LumaFlash/releases/latest/download/manifest.json). Each row specifies the required input in `patch.base_name`, `patch.base_size` and `patch.base_sha256`. The filename is a hint. The size and SHA-256 must match exactly. Supply only files that you have permission to use.

| Targets | File required for local assembly |
| --- | --- |
| `v100c`, `v100n`, `v100s`, `v100f`, `v100o` | Corresponding [V100 RC9 RTC-Standby Test1 baseline](../keypatch/devices/v100_thiery_delta.py) |
| `it32` | [iT32 V1.18 X5 Gr Test3 baseline](../keypatch/devices/it32_pr3_delta.py) |
| Other 119 targets, including `it32_wz` | The exact device firmware revision identified in the row |

The baseline entries refer to work by T.hiery. Those files must be supplied separately. A full [source rebuild](FIRMWARE.md) also verifies the registered device inputs.

1. In [Studio](../flasher/ONLINE.md), open the flasher on the computer running Studio. On [Android](../android_flasher/README.md), use the online selector or open the downloaded ZIP. Select the exact target.
2. After the client validates the change file, select the requested input. Studio sends the selected file only to its loopback service. Android reads it on the device. Neither client sends this file to GitHub.
3. The client checks the input, applies the changes locally, then checks the resulting file’s size, SHA-256, container and protocol. A verified image can be reused from the local cache. No write starts as part of this process.

[Read the risks](../DISCLAIMER.md) before connecting hardware. Manual selection can override a model warning, including on AD200 Pro and X2T variants. It cannot resolve a mismatched file digest or establish board compatibility.

## Command line without hardware

Use Python 3.12 from the repository root. Place the four assets in a folder named after the version. Keep the ZIP intact. The following example checks the ZIP, embedded manifest, member list, file headers and checksums.

```sh
python scripts/public_release.py verify downloads/2026.12.28.1
```

For the `ad100` target, replace the input path below with the matching file on your computer. The final path must be new and have the correct extension.

```sh
python scripts/public_release.py apply downloads/2026.12.28.1/LumaFlash-2026.12.28.1.zip ad100 ./AD100pro_V1.2.bin ./ad100-local.bin
python -m flasher inspect ./ad100-local.bin --json
```

For another target, change the ID, input and output extension together. A filename alone cannot identify a hardware revision. Compare the standard result with the target’s top-level `sha256`. For an X3 Pro row that has a `lumasync` field, add `--lumasync` to the apply command and compare the result with `lumasync.sha256`. The clients check the five X3 Pro input digests and mount details against their built-in device records. A new device revision needs a matching client update. The ZIP sidecar covers the complete archive. The 126 entries in `SHA256SUMS` cover the manifest and change files. Hashes check integrity. Choose a trusted source.

## Reproduce a distribution

Build an [offline release](FIRMWARE.md) from a clean commit, then run the following commands from the same commit. Keep the private build and the four distributable files in separate directories.

```sh
python scripts/public_release.py build .artifacts/firmware/2026.12.28.1
python scripts/public_release.py verify .artifacts/public/2026.12.28.1 --inputs .local/inputs
```

Only the four files under `.artifacts/public/2026.12.28.1/` belong in a public release. The builder accepts the shared `6B21` profile and verifies every target against the input registry. It omits unchanged bytes, reconstructs all 125 outputs in memory and checks each digest against the private build before completing the package.

## Data format

An optional `lumasync` object in an X3 Pro row contains `format` (`LFP1`), `data` (canonical Base64 of a separate sparse change file, at most 96 KiB when decoded), `patch_sha256` for those decoded bytes and `sha256` for the final result. It uses the same target, verified input and output size as the ordinary variant. Apply it directly to the matching input. Never apply it to the already modified standard result. Keeping this option in the checksummed manifest preserves the one-member-per-device layout for earlier clients. An explicit request for a missing option must fail.

Schema 1 manifests with `distribution` set to `local-patches-v1` use `patches/<id>.lfp` members. The header contains ASCII `LFP1`, the input and output lengths as little-endian 32-bit integers, and both raw SHA-256 digests in that order. The starting buffer is the input truncated to the output length or padded with `0xFF`. Each subsequent record contains a little-endian 32-bit offset and length, then exactly that many nonzero difference bytes. Apply each byte with XOR at its output position. Records are ordered, separated by unchanged bytes and checked against the output bounds. There is no executable payload or script interpreter in the change format.

The [desktop implementation](../flasher/local_patch.py) and [Android implementation](../android_flasher/app/src/main/java/io/github/vailella/lumaflash/flasher/LocalPatch.kt) reject invalid inputs, malformed records and incorrect final digests. Older schema 1 sources without a distribution field can still provide locally built images.
