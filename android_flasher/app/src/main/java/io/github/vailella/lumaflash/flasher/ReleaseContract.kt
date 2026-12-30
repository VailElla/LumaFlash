package io.github.vailella.lumaflash.flasher

import org.json.JSONArray

private const val DOWNLOAD_ROOT = "https://github.com/VailElla/LumaFlash/releases/download/"
private const val UNIFIED_TAG = "release-"
private val assetName = Regex("""[A-Za-z0-9][A-Za-z0-9_.-]{0,159}""")

internal data class ReleaseSelection(val tag: String, val version: String, val names: Set<String>) {
    val unified get() = tag == UNIFIED_TAG + version
    fun asset(name: String): String {
        require(assetName.matches(name) && name in names)
        return DOWNLOAD_ROOT + tag + "/" + name
    }
}

internal const val FIRST_UNIFIED = "2026.12.29.4"
internal fun firmwareReleaseVersion(version: String): String =
    if (appVersionKey(version) <= appVersionKey(FIRST_UNIFIED)) displayVersion(version) else version

internal fun displayVersion(version: String): String =
    version.replaceFirst(Regex("""^20(?=\d{2}\.)"""), "")

private fun canonicalReleaseVersion(version: String): String {
    // Historical release tags and signed asset names cannot be renamed.
    val short = appVersionKey(version) > appVersionKey("26.12.30.1")
    val parts = version.split('.').map(String::toInt)
    val year = if (short) (parts[0] % 100).toString().padStart(2, '0') else (2000 + parts[0] % 100).toString()
    return year + "." + parts.drop(1).joinToString(".")
}

private fun releaseCore(version: String): Set<String> {
    val firmware = firmwareReleaseVersion(version)
    val files = setOf("LumaFlash-release.json", "SHA256SUMS", "LumaFlash-updates.json", "App-SHA256SUMS",
        "NOTICES.txt", "LumaFlash-$version-Windows-x64.exe", "LumaFlash-$version-macOS-arm64.dmg",
        "LumaFlash-$version-macOS-arm64.zip", "LumaFlash-$version-Android.apk", "LumaFlash-firmware.json",
        "Firmware-SHA256SUMS", "LumaFlash-Firmware-$firmware.zip", "LumaFlash-patches.json",
        "Patches-SHA256SUMS", "LumaFlash-$firmware.zip", "LumaFlash-$firmware.zip.sha256") +
        setOf("receivers", "speedlights", "strobes", "triggers").map { "LumaFlash-Firmware-$firmware-$it.zip" }
    return if (appVersionKey(version) > appVersionKey(FIRST_UNIFIED)) files.filterNot { it.endsWith("-SHA256SUMS") || it.endsWith(".zip.sha256") }.toSet()
        else files
}

internal fun latestRelease(
    index: JSONArray, current: String, legacyPrefix: String, accepts: (ReleaseSelection) -> Boolean
): ReleaseSelection? {
    val installed = appVersionKey(current)
    var best = installed
    var result: ReleaseSelection? = null
    repeat(index.length()) {
        val row = index.optJSONObject(it) ?: return@repeat
        if (row.opt("draft") != false || row.opt("prerelease") != false) return@repeat
        val tag = row.optString("tag_name")
        val unified = tag.startsWith(UNIFIED_TAG)
        val prefix = if (unified) UNIFIED_TAG else legacyPrefix
        if (!tag.startsWith(prefix)) return@repeat
        val version = tag.removePrefix(prefix)
        val key = runCatching { appVersionKey(version) }.getOrNull() ?: return@repeat
        if (key <= installed || unified && version != canonicalReleaseVersion(version)) return@repeat
        val assets = row.optJSONArray("assets")
        if (unified) require(assets != null && assets.length() <= 128)
        if (assets == null) return@repeat
        val names = (0 until assets.length()).mapNotNull { assets.optJSONObject(it)?.opt("name") as? String }
        if (unified) require(names.size == assets.length() && names.all(assetName::matches) &&
            names.map { it.lowercase() }.toSet().size == names.size && names.toSet().containsAll(releaseCore(version)))
        val entry = ReleaseSelection(tag, version, names.toSet())
        if (accepts(entry) && (key > best || key == best && unified && result?.unified == false)) {
            result = entry
            best = key
        }
    }
    return result
}


internal const val FULL_RELEASE_MANIFEST = "LumaFlash-firmware.json"
internal const val PATCH_RELEASE_MANIFEST = "LumaFlash-patches.json"

internal fun unifiedAssetVersion(source: String, name: String): String? {
    val prefix = DOWNLOAD_ROOT + UNIFIED_TAG
    val suffix = "/" + name
    if (!source.startsWith(prefix) || !source.endsWith(suffix)) return null
    val version = source.removePrefix(prefix).removeSuffix(suffix)
    return runCatching {
        if (version == canonicalReleaseVersion(version)) firmwareReleaseVersion(version) else null
    }.getOrNull()
}
