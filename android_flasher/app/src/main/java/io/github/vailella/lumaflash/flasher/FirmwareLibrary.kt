package io.github.vailella.lumaflash.flasher

import org.json.JSONObject
import java.io.File
import java.io.InputStream
import java.net.URI
import java.security.MessageDigest
import java.util.Locale
import java.util.zip.ZipEntry
import java.util.zip.ZipFile

internal const val CATALOG_LIMIT = 1024 * 1024
internal val libraryHash = Regex("[a-f0-9]{64}")
internal class LibraryUpgradeRequired : Exception("请先升级完整应用。")

internal fun File.readBounded(limit: Int): ByteArray {
    require(isFile && length() in 1..limit.toLong())
    return inputStream().use { it.readFirmwareBytes(limit) }
}

internal fun File.verifyLibraryFile(size: Int, digest: String) {
    require(isFile && size in 1..MAX_ZIP_BYTES && length() == size.toLong())
    val hash = MessageDigest.getInstance("SHA-256")
    inputStream().use { stream ->
        val buffer = ByteArray(65536)
        var count = 0
        while (true) {
            val n = stream.read(buffer)
            if (n < 0) break
            count += n
            require(count <= size)
            hash.update(buffer, 0, n)
        }
        require(count == size)
    }
    require(hash.digest().joinToString("") { "%02x".format(it) } == digest)
}

internal fun File.saveLibraryBytes(data: ByteArray) {
    val temp = File.createTempFile("write", ".part", parentFile)
    try {
        temp.outputStream().use { it.write(data); it.fd.sync() }
        check(temp.renameTo(this))
    } finally {
        temp.delete()
    }
}

/** Restricted to pre-authenticated bundles. User-imported archives keep their stricter limits. */
internal fun ZipFile.libraryMembers(): MutableSet<String> {
    require(size() in 1..512)
    var expanded = 0L
    val seen = mutableSetOf<String>()
    val names = mutableSetOf<String>()
    for (entry in entries().asSequence()) {
        val name = entry.name
        require(seen.add(name.lowercase(Locale.ROOT)) && names.add(name) &&
            '\\' !in name && '\u0000' !in name && name.split('/').none { it in setOf("", ".", "..") } &&
            entry.method in setOf(ZipEntry.STORED, ZipEntry.DEFLATED) && entry.size in 0..MAX_FIRMWARE_BYTES.toLong())
        expanded += entry.size
        require(expanded <= 64L * 1024 * 1024)
    }
    return names
}

internal fun ZipFile.memberBytes(name: String, limit: Int): ByteArray {
    val entry = requireNotNull(getEntry(name))
    require(entry.name == name && entry.size in 1..limit.toLong())
    return getInputStream(entry).use { it.readFirmwareBytes(limit) }.also {
        require(it.size.toLong() == entry.size)
    }
}

internal data class LibraryImage(
    val entry: OnlineFirmware.Entry, val path: String, val format: String, val identity: List<Any>
) {
    val digest get() = entry.digest
    val size get() = entry.size

    fun inspect(bytes: ByteArray, key: String): FirmwareProbe.FirmwareInfo {
        require(bytes.size == size && FirmwareProbe.sha256Hex(bytes) == digest)
        val fw = FirmwareProbe.inspect(bytes, entry.filename)
        require(fw.valid && !fw.fromZip && fw.protocol == entry.target.generation &&
            fw.formatId == format && fw.g3IsV2Container == entry.container &&
            (fw.protocol != "G3" || fw.armVectorOk == true))
        return Pairing.apply(fw.copy(target = entry.target, checksumVerified = true), entry.pairingPlan, key, entry.sourcePairing)
    }
}

// Normalize only the exact pre-migration labels. The input digest and ID remain binding.
private val historicalLabels = mapOf(
    "ad200" to listOf("无 Version A 贴纸", "候选 1", "AD200 Pro", "AD200 Pro"),
    "ad200a" to listOf("有 Version A 贴纸", "候选 2", "AD200 Pro (VerA)", "AD200 Pro"),
    "x2tc" to listOf("Z02", "G3 V2.0", "X2T-C Z02", "X2T-C"),
    "x2tc_v1" to listOf("早期无标", "候选 1", "X2T-C", "X2T-C"),
    "x2tc_z01" to listOf("Z01", "候选 2", "X2T-C Z01", "X2T-C"),
    "x2ts_v1" to listOf("无 Z01", "候选 1", "X2T-S", "X2T-S"),
    "x2ts" to listOf("Z01", "候选 2", "X2T-S Z01", "X2T-S"),
    "x2tn" to listOf("无 Z01", "", "X2T-N", "X2T-N"),
    "x2tn_z01" to listOf("Z01", "", "X2T-N Z01", "X2T-N"),
)

internal class LibraryCatalog(
    val version: String, val digest: String, val raw: ByteArray, parser: OnlineFirmware,
    base: LibraryCatalog? = null
) {
    val entries: List<OnlineFirmware.Entry>
    val single: V100Edition?
    val images = linkedMapOf<String, LibraryImage>()

    init {
        appVersionKey(version)
        require(raw.size in 1..CATALOG_LIMIT && FirmwareProbe.sha256Hex(raw) == digest)
        val doc = JSONObject(raw.decodeToString(throwOnInvalidSequence = true))
        require(doc.opt("version") == version && doc.opt("pairing") in setOf(Pairing.PUBLIC, Pairing.PREVIOUS) &&
            doc.opt("profile") == "author-default" && !doc.has("distribution") &&
            doc.getString("commit").matches(Regex("[a-f0-9]{40}")))
        entries = parser.parse(URI(DEFAULT_SOURCE), raw)
        single = entries.singleOrNull { it.single != null }?.single
        val rows = doc.getJSONArray("targets")
        entries.filter { it.single == null }.forEachIndexed { i, entry ->
            val row = rows.getJSONObject(i)
            val id = entry.target.id
            require(id.matches(Regex("[a-z][a-z0-9_]{0,63}")) && entry.container != null &&
                entry.inputDigest.matches(libraryHash) && !row.has("lumasync"))
            val identity = listOf("model", "mount", "board", "generation", "input_version",
                "input_sha256", "format", "container", "family", "category", "kind", "source",
                "catalog_matched").map { field ->
                if (field == "source" && id !in x3ProSources) {
                    val source = row.getString(field)
                    if (source.startsWith("ref-") && libraryHash.matches(source.removePrefix("ref-"))) source
                    else "ref-" + FirmwareProbe.sha256Hex(source.toByteArray(Charsets.UTF_8))
                } else row.get(field)
            }.toMutableList()
            historicalLabels[id]?.let { labels ->
                if (identity[2] == labels[0] && identity[0] == labels[2]) {
                    identity[2] = labels[1]
                    identity[0] = labels[3]
                }
            }
            for (image in listOfNotNull(entry, entry.linked)) {
                val linked = image.target.panel
                val data = if (linked) row.getJSONObject("linked") else row
                if (linked) require(data.keys().asSequence().toSet() ==
                    setOf("filename", "format", "pairing_plan", "path", "sha256", "size", "url"))
                val suffix = "_LumaFlash_" + id + "_" + version + if (linked) "_LumaSync" else ""
                val path = data.getString("path")
                val plan = requireNotNull(image.pairingPlan)
                require(image.filename.substringBeforeLast('.').endsWith(suffix) &&
                    path.endsWith("/" + image.filename) &&
                    plan.keys().asSequence().all { it in setOf("source", "sites", "crc", "test_sha256") } &&
                    plan.getString("test_sha256").matches(libraryHash))
                val name = id + if (linked) "-linked" else ""
                images[name] = LibraryImage(image, path, data.getString("format"), identity)
            }
        }
        require(images.values.map { it.digest }.toSet().size == images.size &&
            images.values.sumOf { it.size.toLong() } <= 64L * 1024 * 1024)
        val retired = x3ProSources.keys.map { "$it-linked" }.toSet()
        val consolidated = base != null && base.images.keys - images.keys == retired &&
            images.keys.containsAll(x3ProSources.keys) && images.keys.none { it.endsWith("-linked") }
        val expected = if (consolidated) requireNotNull(base).images.keys - retired else base?.images?.keys
        if (base != null && (expected != images.keys || images.any { (key, image) ->
                val prior = base.images.getValue(key)
                prior.identity != image.identity || prior.format != image.format
            })) throw LibraryUpgradeRequired()
        if (base != null) {
            val owners = base.images.entries.associate {
                it.value.digest to if (consolidated) it.key.removeSuffix("-linked") else it.key
            }
            require(images.all { (key, image) -> owners.getOrDefault(image.digest, key) == key })
        }
    }
}

/** A captured snapshot remains usable while a later release is staged or activated. */
internal class FirmwareLibrary(
    val catalog: LibraryCatalog,
    private val embedded: File,
    private val root: File,
    private val seed: LibraryCatalog = catalog,
    val envelope: ByteArray? = null
) {
    fun bytes(name: String): ByteArray {
        val image = catalog.images.getValue(name)
        val original = seed.images.getValue(name)
        val data = if (original.digest == image.digest) {
            ZipFile(embedded).use { it.memberBytes(original.path, image.size) }
        } else {
            File(root, image.digest + ".fw").readBounded(image.size)
        }
        require(data.size == image.size && FirmwareProbe.sha256Hex(data) == image.digest)
        return data
    }

    fun select(id: String, linked: Boolean, key: String): FirmwareProbe.FirmwareInfo {
        catalog.single?.let { single ->
            if (id == single.target.id) {
                require(!linked)
                return single.apply(bytes(V100Edition.REFERENCE), key)
            }
        }
        val name = id + if (linked) "-linked" else ""
        return catalog.images.getValue(name).inspect(bytes(name), key)
    }

    fun verifyAll() {
        catalog.images.keys.forEach { bytes(it) }
        catalog.single?.let { select(it.target.id, false, "2867") }
    }

    companion object {
        fun open(root: File, spec: JSONObject, asset: () -> InputStream): FirmwareLibrary {
            check(root.isDirectory || root.mkdirs())
            val digest = spec.getString("sha256")
            val size = spec.getInt("size")
            require(digest.matches(libraryHash) && size in 1..MAX_ZIP_BYTES)
            val file = File(root, "$digest.zip")
            if (runCatching { file.verifyLibraryFile(size, digest) }.isFailure) {
                val temp = File.createTempFile("seed", ".part", root)
                try {
                    asset().use { input -> temp.outputStream().use { input.copyBoundedTo(it, size); it.fd.sync() } }
                    temp.verifyLibraryFile(size, digest)
                    check(temp.renameTo(file))
                } finally {
                    temp.delete()
                }
            }
            val raw = ZipFile(file).use {
                it.libraryMembers()
                it.memberBytes("manifest.json", CATALOG_LIMIT)
            }
            val catalog = LibraryCatalog(spec.getString("version"), spec.getString("manifest"), raw,
                OnlineFirmware(root))
            val library = FirmwareLibrary(catalog, file, root)
            catalog.single?.let { single ->
                val full = ZipFile(file).use { it.memberBytes(single.path, single.patch.resultSize) }
                require(full.contentEquals(library.select(single.target.id, false, Pairing.PUBLIC).rawBytes))
            }
            // An APK replacement stops the old process. Keep only this version's verified seed.
            root.listFiles()?.filter {
                it != file && it.extension == "zip" && it.nameWithoutExtension.matches(libraryHash)
            }?.forEach { it.delete() }
            return library
        }
    }

    fun withCatalog(next: LibraryCatalog, signed: ByteArray) =
        FirmwareLibrary(next, embedded, root, seed, signed)
}
