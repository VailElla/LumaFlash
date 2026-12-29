# Using a LumaFlash release

LumaFlash builds and flashes enhanced firmware for flashes, wireless triggers and receivers.

**Installing LumaFlash?** Download one file for [Windows x64](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.6/LumaFlash-2026.12.28.6-Windows-x64.exe), [macOS on Apple silicon](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.6/LumaFlash-2026.12.28.6-macOS-arm64.dmg) or [Android 8+](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.6/LumaFlash-2026.12.28.6-Android.apk). Check its SHA-256 against the [app release](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.28.6).

Open **刷写固件** to select your model and firmware from the built-in library. On desktop, use **获取并校验** to prepare the image. On Android, open **文件详情** to check it. Connect the device in update mode, check the connection and confirm the write.

- [Update the installed library](#installed-firmware-library) from the app.
- [Download a complete image](#download-complete-firmware) to keep a local copy.
- [Use a compatibility package](#compatibility-change-packages) with its matching input file.

App and device firmware versions advance independently. Installing an app update leaves your equipment unchanged.

For first-time installation, pairing, firmware testing and USB instructions, follow the [English walkthrough](readme/README.en.md) or the [Chinese guide](USAGE.zh-CN.md).

## Application updates

Packaged clients with the update control can fetch authenticated `apps-` releases. The [application update guide](APP_UPDATES.md) covers first installation, hot Studio refreshes, native upgrades, Android consent, offline recovery and signing the release manifest.

## Installed firmware library

All three installers include **离线固件库** version 26.12.28.5 with all 127 standard images, the five X3 Pro linked editions and a source snapshot of the firmware project. Select an exact hardware revision, optionally set a four-digit hexadecimal pairing KEY and rehearse without a first download or device input. Writing either X3 Pro N edition to the device changes the hot shoe firmware. The older change pack still requires a matching input.

The [earlier library update](https://github.com/VailElla/LumaFlash/releases/tag/library-26.12.28.3) delivered the V1mid N, V100 O and V480 fixes to compatible installations. These installers already include those fixes. Install the full application to add V1mid S and F. Never flash a library ZIP or manifest directly.

The [library guide](OFFLINE_LIBRARY.md) explains how to stage a full application build and sign a separate `library-` release. A delta carries the new catalog with pairing records and only the changed images or their sparse edits. The current library remains usable during downloads. Activate the verified release when device operations finish. Existing selections keep their original bytes. A new device definition or incompatible processing code requires an application upgrade.

## Download complete firmware

Open the [firmware branch](https://github.com/VailElla/LumaFlash/tree/firmware) and choose your category, model family and hardware version. Release `fw-26.12.28.5` covers **127 versions across 40 families**. V1mid S and F each use a separate V1.00 file. V1mid N uses V1.01. Match the model, mount and update protocol. If you cannot distinguish the two G3 Legacy versions of the original AD200 Pro or X2T-S, C or N, try one for that model and mount. If the device behaves incorrectly after a completed write, re-enter update mode and try the other version. X2T-C Z02 uses G3 V2.0 and is separate. Pick the individual `.bin`, `.dfu` or `.fri` file. The five X3 Pro versions each include an optional `LumaSync联动/` edition. Choose one edition. Bluetooth delivery and physical light response are still unverified.

**Writing either downloaded X3 Pro N image to the device updates the hot shoe firmware.** Downloading or rehearsing leaves the device unchanged. Both images use the 1,939,048-byte V1.14 revision. To preserve the shoe on either supported V1.14 revision, use the desktop local build with dual-controller TTL off.

The [fw-26.12.28.5 release](https://github.com/VailElla/LumaFlash/releases/tag/fw-26.12.28.5) includes the whole tree, four separate category ZIPs, the manifest and `SHA256SUMS`. Check the archive digest against that release file. Extract the ZIP, including on Android. Run `shasum -a 256 -c SHA256SUMS` inside the extracted directory, or compare one file with its adjacent `info.json`. Never send a ZIP, JSON or change file to a device. Software checks and virtual transfers cannot establish compatibility with a specific physical unit.

The updated Studio and Android source uses a [fixed manifest](https://raw.githubusercontent.com/VailElla/LumaFlash/firmware/manifest.json). Each schema 1 row omits `distribution` and `patch` and points to a complete file pinned to the release tag. Its optional `linked` object describes a second complete image. The default pairing KEY is `D798`. Use the same KEY throughout the kit. For a custom four-digit hexadecimal KEY, the client updates the verified image in memory, checks the typed field map against a test digest and rebuilds the container. It keeps the public cached bytes intact. A 16-bit pairing value is public configuration and provides no confidentiality.

## Build and maintain the firmware branch

Firmware releases use the source commit date in Taipei time, for example `fw-26.12.28` or `fw-27.1.3`. Additional image releases on the same date append `.1`, `.2` and so on. The migration from `2026.12.28.1` to `26.12.28` preserves all image hashes and pairing plans. Device input versions such as V1.14 and application versions follow their own numbering.

Use the [source build instructions](FIRMWARE.md) for toolchain verification. From a clean commit with authorized inputs, package the native build using this command.

```sh
python scripts/full_release.py .artifacts/firmware/26.12.28.5 .artifacts/full --inputs .local/inputs
python scripts/publish_firmware.py .artifacts/full
```

The second command performs a dry run. The verified output has separate `tree/` and `assets/` directories. The builder compiles the default, linked and comparison profiles, compares local customization with independent builds, checks G1 records, G2 CRC and G3 containers, and replays transfers on virtual bootloaders. Unmodified inputs and external baselines are excluded.

For a change affecting firmware, run the same image checks as the hosted job and commit the updated build record with your source change. Use a fresh output directory each time.

```sh
version=$(python -c 'import json; print(json.load(open("scripts/firmware/release.json"))["version"])')
python scripts/firmware_snapshot.py "$version" --inputs .local/inputs --output .artifacts/snapshot
python scripts/firmware_ci.py .artifacts/snapshot/full --record
```

The [firmware workflow](../.github/workflows/firmware.yml) uses committed generated modules and a pinned, encrypted private input cache. For a cache predating V1mid S/F, CI may fetch only these two missing V1.00 files from Godox and checks each SHA-256 against the registry before staging. Only trusted jobs receive the dedicated read-only key and decryption secret. Fork code has no access. Run native source regeneration and regression separately when changing native modules. The workflow compares the rebuilt target hashes with the record and published tree. A changed image set on main opens a version PR. Review it independently and check CI before merging. The merged version publishes a parentless snapshot on `firmware`, with a lease on the previous branch tip. Version tags retain past releases. Run the workflow manually with simulation enabled to exercise a one-model change without uploading anything.

## Compatibility change packages

The 2026.12.28.6 installers bundle the [26.12.28.5 compatibility archive](https://github.com/VailElla/LumaFlash/releases/tag/v26.12.28.5) for local assembly with the `6B21` profile. This ZIP contains 127 change files, optional X3 Pro changes, a manifest and checksums. These instructions apply to this legacy format.

The desktop guide reads the official firmware catalog first and downloads the matching compatibility release by version. A version can appear in the catalog shortly before its compatibility archive is available. Retry later if the two releases do not match.

Desktop and Android cache complete images separately by target, mount, board, input and edition. Plan to download each image once after upgrading from a client that stored images by digest alone. Keep the matching change file to reopen a locally assembled image from the offline cache.

## Choose a local input

Check the model, mount and update protocol first. Find your target ID in [the manifest](https://github.com/VailElla/LumaFlash/releases/download/v26.12.28.5/manifest.json). Each row specifies the required input in `patch.base_name`, `patch.base_size` and `patch.base_sha256`. The filename is a hint. The size and SHA-256 must match exactly. Supply only files that you have permission to use.

| Targets | File required for local assembly |
| --- | --- |
| `v100c`, `v100n`, `v100s`, `v100f`, `v100o` | Corresponding [V100 RC9 RTC-Standby Test1 baseline](../keypatch/devices/v100_thiery_delta.py) |
| `it32` | [iT32 V1.18 X5 Gr Test3 baseline](../keypatch/devices/it32_pr3_delta.py) |
| Other 121 targets, including `it32_wz` | The exact device firmware revision identified in the row |

The baseline entries refer to work by T.hiery. Those files must be supplied separately. A full [source rebuild](FIRMWARE.md) also verifies the registered device inputs.

1. In [Studio](../flasher/ONLINE.md), select your hardware, then choose **制作增强固件** and **用随附更新包制作** where available. On [Android](../android_flasher/README.md), choose **用随附更新包制作** or import the downloaded compatibility ZIP using **导入本机文件**. Select the exact target. The default online selector downloads complete images with pairing KEY `D798`.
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

For another target, change the ID, input and output extension together. A filename alone cannot identify a hardware revision. Compare the standard result with the target’s top-level `sha256`. For an X3 Pro row that has a `lumasync` field, add `--lumasync` to the apply command and compare the result with `lumasync.sha256`. The clients check the five X3 Pro input digests and mount details against their built-in device records. A new device revision needs a matching client update. The ZIP sidecar covers the complete archive. The 126 entries in `SHA256SUMS` cover the manifest and change files. Hashes check integrity. Choose a trusted source.

## Reproduce a distribution

Build an [offline release](FIRMWARE.md) from a clean commit, then run the following commands from the same commit. Keep the private build and the four distributable files in separate directories.

```sh
python scripts/public_release.py build .artifacts/firmware/26.12.28.5
python scripts/public_release.py verify .artifacts/public/26.12.28.5 --inputs .local/inputs
```

These four files under `.artifacts/public/26.12.28.5/` belong to the compatibility release. The builder accepts the shared `6B21` profile and verifies every target against the input registry. It omits unchanged bytes, reconstructs all 127 outputs in memory and checks each digest against the private build before completing the package.

## Data format

An optional `lumasync` object in an X3 Pro row contains `format` (`LFP1`), `data` (canonical Base64 of a separate sparse change file, at most 96 KiB when decoded), `patch_sha256` for those decoded bytes and `sha256` for the final result. It uses the same target, verified input and output size as the ordinary variant. Apply it directly to the matching input. Never apply it to the already modified standard result. Keeping this option in the checksummed manifest preserves the one-member-per-device layout for earlier clients. An explicit request for a missing option must fail.

Schema 1 manifests with `distribution` set to `local-patches-v1` use `patches/<id>.lfp` members. The header contains ASCII `LFP1`, the input and output lengths as little-endian 32-bit integers, and both raw SHA-256 digests in that order. The starting buffer is the input truncated to the output length or padded with `0xFF`. Each subsequent record contains a little-endian 32-bit offset and length, then exactly that many nonzero difference bytes. Apply each byte with XOR at its output position. Records are ordered, separated by unchanged bytes and checked against the output bounds. There is no executable payload or script interpreter in the change format.

The [desktop implementation](../flasher/local_patch.py) and [Android implementation](../android_flasher/app/src/main/java/io/github/vailella/lumaflash/flasher/LocalPatch.kt) reject invalid inputs, malformed records and incorrect final digests. Older schema 1 sources without a distribution field can still provide locally built images.
