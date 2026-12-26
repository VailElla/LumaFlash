package io.github.vailella.lumaflash.flasher

import org.json.JSONObject
import java.io.File
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.URI
import java.util.zip.ZipFile

internal const val DEFAULT_SOURCE = "https://github.com/VailElla/LumaFlash/releases/latest/download/manifest.json"
private const val MANIFEST_LIMIT = 1024 * 1024

internal class OnlineFirmware(
    private val cache: File,
    private val fetch: (URI, (InputStream) -> Unit) -> Unit = ::download
) {
    data class Entry(val target: ReleaseTarget, val filename: String, val size: Int, val digest: String,
                     val url: URI, val bundled: Boolean) {
        override fun toString() = "${target.label()} · ${target.id}\n$filename"
    }

    data class Catalog(val entries: List<Entry>, val offline: Boolean)

    fun catalog(source: String): Catalog {
        val uri = https(URI(source))
        val file = File(cache, FirmwareProbe.sha256Hex(source.toByteArray()) + ".json")
        return try {
            val data = receive(uri, MANIFEST_LIMIT)
            val entries = parse(uri, data)
            save(file, data)
            Catalog(entries, false)
        } catch (e: Exception) {
            if (!file.isFile) throw e
            Catalog(parse(uri, file.inputStream().use { it.readFirmwareBytes(MANIFEST_LIMIT) }), true)
        }
    }

    private fun parse(uri: URI, bytes: ByteArray): List<Entry> {
        val root = JSONObject(bytes.decodeToString(throwOnInvalidSequence = true))
        val rows = root.getJSONArray("targets")
        val version = root.getString("version")
        require(root.opt("schema") == 1 && rows.length() in 1..256 && root.opt("count") == rows.length()
            && version.matches(Regex("[A-Za-z0-9][A-Za-z0-9_.-]{0,55}"))) { "发布清单格式错误" }
        val ids = mutableSetOf<String>()
        return List(rows.length()) { i ->
            val row = rows.getJSONObject(i)
            val name = row.getString("filename")
            val digest = row.getString("sha256")
            val size = row.getInt("size")
            val target = ReleaseTarget(version, row.getString("id"), row.getString("model"),
                if (row.isNull("input_version")) null else row.getString("input_version"),
                row.getString("generation"), if (row.isNull("mount")) "" else row.getString("mount"),
                row.optBoolean("catalog_matched"))
            require(ids.add(target.id) && target.id.safeDisplayText() && target.model.safeDisplayText()
                && (target.mount.isEmpty() || target.mount.safeDisplayText())
                && (target.inputVersion?.safeDisplayText() != false)
                && name.matches(Regex("[A-Za-z0-9][A-Za-z0-9_.-]{0,250}\\.(bin|dfu|fri)"))
                && size in 1..MAX_FIRMWARE_BYTES && row.opt("size") == size
                && digest.matches(Regex("[a-f0-9]{64}"))) { "清单目标或摘要无效" }
            val bundled = row.isNull("url")
            val path = if (bundled) "LumaFlash-$version.zip" else row.getString("url")
            Entry(target, name, size, digest, https(uri.resolve(path)), bundled)
        }
    }

    fun load(entry: Entry): FirmwareProbe.FirmwareInfo {
        val file = File(cache, entry.digest + ".fw")
        val cached = file.takeIf { it.length() == entry.size.toLong() }
            ?.inputStream()?.use { it.readFirmwareBytes(entry.size) }
            ?.takeIf { FirmwareProbe.sha256Hex(it) == entry.digest }
        val bytes = cached ?: if (entry.bundled) extract(entry) else receive(entry.url, entry.size)
        require(bytes.size == entry.size && FirmwareProbe.sha256Hex(bytes) == entry.digest) { "固件长度或 SHA-256 不符" }
        val fw = FirmwareProbe.inspect(bytes, entry.filename)
        require(fw.valid && fw.protocol == entry.target.generation) { "固件格式或协议错误：${fw.errors.joinToString()}" }
        if (cached == null) save(file, bytes)
        return fw.copy(target = entry.target, checksumVerified = true)
    }

    private fun extract(entry: Entry): ByteArray {
        val temp = File.createTempFile("release", ".zip", cache)
        try {
            fetch(entry.url) { input -> temp.outputStream().use { input.copyBoundedTo(it, MAX_ZIP_BYTES) } }
            return ZipFile(temp).use { zip ->
                val member = requireNotNull(zip.getEntry("firmware/${entry.filename}")) { "压缩包中缺少所选固件" }
                require(member.size == entry.size.toLong()) { "包内固件长度错误" }
                zip.getInputStream(member).use { it.readFirmwareBytes(entry.size) }
            }
        } finally {
            temp.delete()
        }
    }

    private fun receive(uri: URI, limit: Int): ByteArray {
        lateinit var bytes: ByteArray
        fetch(uri) { bytes = it.readFirmwareBytes(limit) }
        return bytes
    }

    private fun save(file: File, data: ByteArray) {
        val temp = File.createTempFile("firmware", ".part", cache)
        try {
            temp.writeBytes(data)
            check(temp.renameTo(file)) { "无法保存缓存" }
        } finally {
            temp.delete()
        }
    }
}

private fun https(uri: URI): URI {
    require(uri.scheme == "https" && uri.host != null && uri.userInfo == null) { "请使用 HTTPS 固件源" }
    return uri
}

private fun download(uri: URI, consume: (InputStream) -> Unit) {
    val connection = uri.toURL().openConnection() as HttpURLConnection
    try {
        connection.connectTimeout = 8000
        connection.readTimeout = 20000
        connection.useCaches = false
        require(connection.responseCode == 200) { "固件源 HTTP ${connection.responseCode}" }
        https(connection.url.toURI())
        connection.inputStream.use(consume)
    } finally {
        connection.disconnect()
    }
}
