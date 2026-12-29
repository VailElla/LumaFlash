# Using a LumaFlash release

LumaFlash builds and flashes enhanced firmware for flashes, wireless triggers and receivers.

**Installing LumaFlash?** Download one file for [Windows x64](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.6/LumaFlash-2026.12.28.6-Windows-x64.exe), [macOS on Apple silicon](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.6/LumaFlash-2026.12.28.6-macOS-arm64.dmg) or [Android 8+](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.6/LumaFlash-2026.12.28.6-Android.apk). Check its SHA-256 against the [app release](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.28.6).

Open **刷写固件** to select your model and firmware from the built-in library. On desktop, use **获取并校验** to prepare the image. On Android, open **文件详情** to check the file.

The pinned installers above remain available during migration. New releases use one [Latest page](https://github.com/VailElla/LumaFlash/releases/latest) with a single `release-YYYY.M.D[.revision]` tag. The installer, firmware, patches and optional library update share that date and revision. Firmware filenames retain the short year for compatibility. Installing the app leaves equipment unchanged.

For first-time installation, pairing, firmware testing and USB instructions, follow the [English walkthrough](readme/README.en.md) or the [Chinese guide](USAGE.zh-CN.md).

## Application updates

Packaged clients with the update control can fetch signed application updates from the same page. The [application update guide](APP_UPDATES.md) covers first installation, hot Studio refreshes, native upgrades, Android consent, offline recovery and signing the release manifest.

## Installed firmware library

The pinned historical installers include **离线固件库** version 26.12.28.5 with all 127 standard images, the five X3 Pro linked editions and a source snapshot of the firmware project. Select an exact hardware revision, optionally set a four-digit hexadecimal pairing KEY and rehearse without a first download or device input. Writing either X3 Pro N edition to the device changes the hot shoe firmware. The older change pack still requires a matching input.

The [earlier library update](https://github.com/VailElla/LumaFlash/releases/tag/library-26.12.28.3) delivered the V1mid N, V100 O and V480 fixes to compatible installations. These installers already include those fixes. Install the full application to add V1mid S and F. Never flash a library ZIP or manifest directly.

The [library guide](OFFLINE_LIBRARY.md) explains how to stage a full application build and sign an optional library update for the same release. A delta carries the new catalog with pairing records and only the changed images or their sparse edits. The current library remains usable during downloads. Activate the verified release when device operations finish. Existing selections keep their original bytes. A new device definition or incompatible processing code requires an application upgrade.

## Download complete firmware

Use the complete ZIP or one of four category ZIPs from the same page. The 40 families have 127 hardware targets. Match the label, board, mount and base version. Each target has one image and an adjacent `info.json`. Verify the ZIP against the top-level `SHA256SUMS`, extract, then run `shasum -a 256 -c SHA256SUMS` inside. Only the matching .bin, .dfu or .fri is flashable. Never write a ZIP, manifest or patch directly.

X3 Pro C, F, N, O and S include LumaSync and continuous lighting in the standard image. Bluetooth and physical light response remain unverified. **Writing X3 Pro N updates the hot shoe** on the registered 1,939,048-byte V1.14 revision. To preserve the shoe, use desktop local preparation with dual-controller TTL off.

Desktop and Android select `LumaFlash-firmware.json` and the matching ZIP on that page. The default KEY is `D789`. A custom KEY changes a verified copy in memory. This public pairing value provides no confidentiality.

## Build and verify

Use the [source build instructions](FIRMWARE.md) and a clean commit with authorized inputs. Keep the build outside tracked files. Commit the reviewed record with the source change, then rebuild from that commit.

```sh
version=$(python -c 'import json; print(json.load(open("scripts/firmware/release.json"))["version"])')
python scripts/firmware_snapshot.py "$version" --inputs .local/inputs --output .artifacts/snapshot
python scripts/firmware_ci.py .artifacts/snapshot/full --record
python tests/check_unified_release.py .artifacts/snapshot
```

The [release workflow](../.github/workflows/release.yml) verifies Windows, Linux, Android and the firmware snapshot. Only trusted jobs read the sealed inputs. It uses committed modules, verifies the record, reconstructs the patches and exercises transfers with virtual bootloaders. Rebuild changed native modules separately. macOS builds, signing and final [assembly and publication](UNIFIED_RELEASE.md) stay local. Merging a PR publishes nothing.

## Compatibility change packages

The page includes `LumaFlash-patches.json`, `Patches-SHA256SUMS`, a ZIP with 127 changes and its SHA-256 sidecar. The `D789` profile must use the same hardware, version and source as the full images. For old installations the historical [bundled package](https://github.com/VailElla/LumaFlash/releases/tag/v26.12.28.5) remains available. Keep the change file to reopen cached results.

## Choose a local input

Check the hardware label, mount and board revision first. Find your target ID in `LumaFlash-patches.json`. Each row specifies the required input in `patch.base_name`, `patch.base_size` and `patch.base_sha256`. The filename is a hint. The size and SHA-256 must match exactly. Supply only files that you have permission to use.

| Targets | File required for local assembly |
| --- | --- |
| `v100c`, `v100n`, `v100s`, `v100f`, `v100o` | Corresponding [V100 RC9 RTC-Standby Test1 baseline](../keypatch/devices/v100_thiery_delta.py) |
| `it32` | [iT32 V1.18 X5 Gr Test3 baseline](../keypatch/devices/it32_pr3_delta.py) |
| Other 121 targets, including `it32_wz` | The exact device firmware revision identified in the row |

The baseline entries refer to work by T.hiery. Those files must be supplied separately. A full [source rebuild](FIRMWARE.md) also verifies the registered device inputs.

1. In [Studio](../flasher/ONLINE.md), select your hardware, then choose **制作增强固件** and **用随附更新包制作** where available. On [Android](../android_flasher/README.md), choose **用随附更新包制作** or import the downloaded compatibility ZIP using **导入本机文件**. Select the exact target. The default online selector downloads complete images with pairing KEY `D789`.
2. After the client validates the change file, select the requested input. Studio sends the selected file only to its loopback service. Android reads it on the device. Neither client sends this file to GitHub.
3. The client checks the input, applies the changes locally, then checks the resulting file’s size, SHA-256, container and protocol. A verified image can be reused from the local cache. No write starts as part of this process.

[Read the risks](../DISCLAIMER.md) before connecting hardware. Manual selection can override a model warning, including on AD200 Pro and X2T variants. It cannot resolve a mismatched file digest or establish board compatibility.

## Command line without hardware

Use Python 3.12 from the repository root. Place the four assets in a folder named after the version. Keep the ZIP intact. The following example checks the ZIP, embedded manifest, member list, file headers and checksums.

```sh
python scripts/public_release.py verify downloads/26.12.28.5
```

For the `ad100` target, replace the input path below with the matching file on your computer. The final path must be new and have the correct extension.

```sh
python scripts/public_release.py apply downloads/26.12.28.5/LumaFlash-26.12.28.5.zip ad100 ./AD100pro_V1.2.bin ./ad100-local.bin
python -m flasher inspect ./ad100-local.bin --json
```

For another target, change the ID, input and output extension together. A filename alone cannot identify a hardware revision. Compare the standard result with the target’s top-level `sha256`. For historical split packages the CLI selects the embedded X3 Pro link changes and checks their own digest. The clients check the five X3 Pro input digests and mount details against their built-in device records. A new device revision needs a matching client update. The ZIP sidecar covers the complete archive. The 128 entries in the internal `SHA256SUMS` cover the manifest and change files. Hashes check integrity. Choose a trusted source.

## Reproduce a distribution

Build an [offline release](FIRMWARE.md) from a clean commit, then run the following commands from the same commit. Keep the private build and the four distributable files in separate directories.

```sh
python scripts/public_release.py build .artifacts/firmware/26.12.28.5
python scripts/public_release.py verify .artifacts/public/26.12.28.5 --inputs .local/inputs
```

These four files under `.artifacts/public/26.12.28.5/` belong to the compatibility release. The builder accepts the shared `D789` profile and verifies every target against the input registry. It omits unchanged bytes, reconstructs all 127 outputs in memory and checks each digest against the private build before completing the package.

## Data format

Only in historical packages, an optional `lumasync` object in an X3 Pro row contains `format` (`LFP1`), `data` (canonical Base64 of a separate sparse change file, at most 96 KiB when decoded), `patch_sha256` for those decoded bytes and `sha256` for the final result. It uses the same target, verified input and output size as the ordinary variant. Apply it directly to the matching input. Never apply it to the already modified standard result. Keeping this option in the checksummed manifest preserves the one-member-per-device layout for earlier clients. An explicit request for a missing option must fail.

Schema 1 manifests with `distribution` set to `local-patches-v1` use `patches/<id>.lfp` members. The header contains ASCII `LFP1`, the input and output lengths as little-endian 32-bit integers, and both raw SHA-256 digests in that order. The starting buffer is the input truncated to the output length or padded with `0xFF`. Each subsequent record contains a little-endian 32-bit offset and length, then exactly that many nonzero difference bytes. Apply each byte with XOR at its output position. Records are ordered, separated by unchanged bytes and checked against the output bounds. There is no executable payload or script interpreter in the change format.

The [desktop implementation](../flasher/local_patch.py) and [Android implementation](../android_flasher/app/src/main/java/io/github/vailella/lumaflash/flasher/LocalPatch.kt) reject invalid inputs, malformed records and incorrect final digests. Older schema 1 sources without a distribution field can still provide locally built images.
