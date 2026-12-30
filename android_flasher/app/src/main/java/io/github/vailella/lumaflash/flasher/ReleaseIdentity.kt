package io.github.vailella.lumaflash.flasher

import java.util.Locale

// Release IDs are stable even when the product label or the original manufacturer's
// filename differs. Keep exceptions exact: an arbitrary prefix is never a model.
private fun ReleaseTarget.modelKey(): String = when (id) {
    "ad100", "ad1200", "ad200", "ad300", "ad400" -> id + "pro"
    "ad200_v1" -> "ad200"
    "ad200a" -> "ad200provera"
    "ad200proii_mask" -> "ad200proii"
    "it32_wz" -> "it32"
    "x2tc" -> "x2tcz02"
    "x2ts" -> "x2tsz01"
    "x2tc_v1", "x2ts_v1" -> id.removeSuffix("_v1")
    "x2tc_z01", "x2tn_z01" -> id.replace("_", "")
    "x3pro" -> "x3proc"
    else -> id.removeSuffix("_${generation.lowercase(Locale.ROOT)}").replaceFirst("xpro2", "xproii")
}

private val mountedModel = Regex("(?:ad360ii|it30pro|tt\\d+|v\\d+(?:i{2,3}|mid|pro)?|x[1-3](?:[rt]|pro)?|xpro(?:ii)?)([cnsfolp])(?:z\\d+)?")
private val labelSeparators = Regex("[ _-]+")

internal fun ReleaseTarget.matchesFilename(filename: String, source: String? = null): Boolean {
    val suffix = "_LumaFlash_${id}_$version"
    val stem = filename.substringBeforeLast('.')
    if (!stem.endsWith(suffix)) return false
    val original = stem.removeSuffix(suffix)
    if (source != null && (source.substringBeforeLast('.').replace(' ', '_') != original ||
            !source.substringAfterLast('.').equals(filename.substringAfterLast('.'), ignoreCase = true))) return false

    val key = modelKey()
    val label = when (model) {
        "AD600/AD600B" -> "AD600"
        "AD600M/AD600BM" -> "AD600M"
        "iT32 王者荣耀版" -> if (id == "it32_wz") "iT32" else return false
        "AD200 Pro (VerA)" -> "AD200ProVerA"
        else -> model.removeSuffix(" ($generation)")
    }
    // The user-facing model omits the board marker. Still require the original
    // file stem, exact target suffix, mount and embedded G3 identity below.
    val publicModel = when (id) {
        "ad200a" -> "AD200 Pro"
        "x2tc", "x2tc_z01" -> "X2T-C"
        "x2tn_z01" -> "X2T-N"
        "x2ts" -> "X2T-S"
        else -> null
    }
    if (model != publicModel && labelSeparators.replace(label.lowercase(Locale.ROOT), "") != key) return false
    val expectedMount = mountedModel.matchEntire(key)?.groupValues?.get(1).orEmpty().uppercase(Locale.ROOT)
    if (key == "it32" || key == "it32r") {
        if (mount.isNotEmpty() && mount != "C/N/S/F/O/L") return false
    } else if (mount != expectedMount && (mount.isNotEmpty() || catalogMatched)) return false

    val fileKey = when (id) {
        "ad200a" -> "ad200pro"
        "p2400" -> if (original == "P2400_V2.7" && inputVersion == "V2.7") "p2400" else "p2400godox"
        "v860iin_g3" -> "v860n2"
        "x1rn_g1" -> "x1rnikon"
        "x2tf" -> "x2fuji"
        "x2tc_z01", "x2ts" -> key.removeSuffix("z01")
        else -> if (key.startsWith("v1pro") && expectedMount.isNotEmpty()) "v1${key.last()}pro" else key
    }
    if (original.endsWith("_WZ", true) != (id == "it32_wz") ||
        original.endsWith("_VerA", true) != (id == "ad200a")) return false
    return FirmwareProbe.extractModelStem(original) == fileKey
}

internal fun ReleaseTarget.matchesContent(fw: FirmwareProbe.FirmwareInfo): Boolean {
    if (generation != fw.protocol || !matchesFilename(fw.filename)) return false
    return when (generation) {
        "G1" -> labelSeparators.replace(fw.modelHint.lowercase(Locale.ROOT), "") == modelKey()
        "G2" -> true // DfuSe target names describe memory, not the product.
        "G3" -> !fw.g3IsV2Container ||
            (FirmwareProbe.extractModelStem(fw.g3ContainerName) == FirmwareProbe.extractModelStem(fw.filename) &&
                ("王者荣耀" in fw.g3ContainerName) == (id == "it32_wz"))
        else -> false
    }
}
