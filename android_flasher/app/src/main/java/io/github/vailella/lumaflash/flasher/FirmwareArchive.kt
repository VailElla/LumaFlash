package io.github.vailella.lumaflash.flasher

import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.Closeable
import java.io.File
import java.io.InputStream
import java.io.OutputStream
import java.util.Locale
import java.util.zip.CRC32
import java.util.zip.ZipEntry
import java.util.zip.ZipFile

private const val MIB = 1024 * 1024
internal const val MAX_FIRMWARE_BYTES = 16 * MIB
internal const val MAX_ZIP_BYTES = 32 * MIB
private const val MAX_EXPANDED_BYTES = 64 * MIB
private const val MAX_ENTRIES = 256
private const val MAX_METADATA_BYTES = MIB

// Providers can omit SIZE or report it incorrectly. Stop at the first excess byte.
internal fun InputStream.copyBoundedTo(out: OutputStream, limit: Int) {
    val buffer = ByteArray(32 * 1024)
    var total = 0
    while (true) {
        if (Thread.currentThread().isInterrupted) throw InterruptedException("导入已取消")
        val size = read(buffer, 0, minOf(buffer.size, limit - total + 1))
        if (size < 0) return
        require(size > 0) { "读取固件时未返回数据" }
        total += size
        require(total <= limit) { "文件超出读取上限（$limit 字节）" }
        out.write(buffer, 0, size)
    }
}

internal fun InputStream.readFirmwareBytes(limit: Int = MAX_FIRMWARE_BYTES): ByteArray {
    require(limit in 0..MAX_FIRMWARE_BYTES)
    val out = ByteArrayOutputStream(minOf(limit, 32 * 1024))
    copyBoundedTo(out, limit)
    return out.toByteArray()
}

internal fun String.safeDisplayText(): Boolean =
    isNotBlank() && length <= 512 && none { it.isISOControl() || it.category == CharCategory.FORMAT }

data class ReleaseTarget(
    val version: String,
    val id: String,
    val model: String,
    val inputVersion: String?,
    val generation: String,
    val mount: String,
    val catalogMatched: Boolean,
    val panel: Boolean = false
) {
    fun label(): String = listOf(model, mount, inputVersion ?: "版本未登记", generation)
        .filter { it.isNotBlank() }.joinToString(" · ")
}

/**
 * Retain one bounded snapshot while the user chooses a member. Never expand an
 * archive into the filesystem or reopen a potentially changed document URI.
 */
internal class FirmwareArchive private constructor(
    private val snapshot: File,
    private val zip: ZipFile
) : Closeable {
    companion object {
        private val digestLine = Regex("([a-fA-F0-9]{64}) [ *](.+)")
        private val fileTypes = mapOf("bin" to "G3", "dfu" to "G2", "fri" to "G1")
        private val targetId = Regex("[a-z][a-z0-9_]{0,63}")
        private val releaseFilename = Regex("[a-zA-Z0-9][a-zA-Z0-9_.-]*")
        private val releaseVersion = Regex("[a-zA-Z0-9][a-zA-Z0-9_.-]{0,55}")

        fun open(input: InputStream, cacheDir: File? = null): FirmwareArchive {
            val snapshot = File.createTempFile("lumaflash-", ".zip", cacheDir)
            try {
                snapshot.outputStream().use { input.copyBoundedTo(it, MAX_ZIP_BYTES) }
                val zip = ZipFile(snapshot, ZipFile.OPEN_READ or ZipFile.OPEN_DELETE)
                try {
                    return FirmwareArchive(snapshot, zip)
                } catch (e: Throwable) {
                    zip.close()
                    throw e
                }
            } catch (e: Throwable) {
                snapshot.delete()
                throw e
            }
        }
    }

    private val files = linkedMapOf<String, ZipEntry>()
    private val checksums = mutableMapOf<String, String>()
    private val targets = mutableMapOf<String, ReleaseTarget>()
    private val markers = mutableMapOf<String, String>()
    private val patches = mutableMapOf<String, LocalPatch>()
    private val panels = mutableMapOf<String, PanelVariant>()
    private val choices = mutableListOf<String>()
    val members: List<String> get() = choices
    private var single: V100Edition? = null

    init {
        require(zip.size() > 0) { "ZIP 为空" }
        // Full libraries have one info.json per image. Only a complete,
        // checksummed manifest may exceed the generic ZIP entry limit.
        require(zip.size() <= MAX_ENTRIES || (zip.size() <= 512 &&
            zip.getEntry("manifest.json") != null && zip.getEntry("SHA256SUMS") != null)) {
            "本机导入最多支持 $MAX_ENTRIES 项。完整固件整包请先解压，再选择对应的 .bin、.dfu 或 .fri 文件。"
        }
        var total = 0L
        val seen = mutableSetOf<String>()
        for (entry in zip.entries()) {
            val path = entry.name
            val segments = path.removeSuffix("/").split('/')
            require(path.safeDisplayText() && '\\' !in path && ':' !in path &&
                segments.none { it.isBlank() || it == ".." || it == "." }) { "ZIP 成员路径无效" }
            require(seen.add(path.lowercase(Locale.ROOT))) { "ZIP 成员重名，无法确认目标" }
            require(entry.size in 0L..MAX_EXPANDED_BYTES.toLong()) { "ZIP 成员大小无效" }
            total += entry.size
            require(total <= MAX_EXPANDED_BYTES) { "ZIP 解压总量超过 64 MiB" }
            if (entry.isDirectory || "__MACOSX" in segments || segments.last().startsWith("._")) continue
            files[path] = entry
        }
        val hasPatches = files.keys.any { it.startsWith("patches/") && it.endsWith(".lfp") }
        choices += files.keys.filter {
            it.substringAfterLast('.', "").lowercase(Locale.ROOT) in fileTypes ||
                (it.startsWith("patches/") && it.endsWith(".lfp"))
        }
            .sortedWith(String.CASE_INSENSITIVE_ORDER)
        require(members.isNotEmpty()) { "ZIP 中未找到 .fri、.dfu 或 .bin 固件" }
        for (member in members) {
            require(files.getValue(member).size in 1L..MAX_FIRMWARE_BYTES.toLong()) {
                "ZIP 中的固件为空或超过 16 MiB"
            }
        }
        if ("SHA256SUMS" in files) {
            val sums = readEntry("SHA256SUMS", MAX_METADATA_BYTES).decodeToString(throwOnInvalidSequence = true)
            for (line in sums.lineSequence().filter { it.isNotBlank() }) {
                val match = requireNotNull(digestLine.matchEntire(line)) { "SHA256SUMS 格式错误" }
                val (digest, path) = match.destructured
                require(path in files && checksums.put(path, digest.lowercase(Locale.ROOT)) == null) {
                    "SHA256SUMS 包含未知或重复文件"
                }
            }
            require(checksums.keys.containsAll(members)) { "SHA256SUMS 未覆盖全部固件" }
        }
        if (hasPatches || ("manifest.json" in files && "SHA256SUMS" in files) ||
            members.any { it.startsWith("firmware/") && "_LumaFlash_" in it }) {
            readReleaseManifest()
        }
        require(!hasPatches || (patches.size == members.size &&
            files.size == members.size + if (single == null) 2 else 1)) {
            "变更包包含非预期文件"
        }
    }

    private fun readEntry(name: String, limit: Int): ByteArray {
        val entry = files.getValue(name)
        require(entry.size <= limit) { "ZIP 成员超过大小上限" }
        val data = zip.getInputStream(entry).use { it.readFirmwareBytes(entry.size.toInt()) }
        require(data.size.toLong() == entry.size && CRC32().apply { update(data) }.value == entry.crc) {
            "ZIP 成员长度或 CRC32 校验失败"
        }
        return data
    }

    private fun readReleaseManifest() {
        require("manifest.json" in checksums) { "LumaFlash 整包缺少清单或 SHA256SUMS" }
        val bytes = readEntry("manifest.json", MAX_METADATA_BYTES)
        require(FirmwareProbe.sha256Hex(bytes) == checksums["manifest.json"]) { "清单 SHA-256 校验失败" }
        val root = JSONObject(bytes.decodeToString(throwOnInvalidSequence = true))
        val rows = root.getJSONArray("targets")
        val version = root.getString("version")
        val local = root.opt("distribution") == PATCH_DISTRIBUTION
        require(root.isNull("distribution") || local) { "未知发布格式" }
        val edition = V100Edition.parse(root)
        single = edition
        val full = !local && root.opt("profile") == "author-default"
        if (zip.size() > MAX_ENTRIES) {
            require(full && members.size <= MAX_ENTRIES && checksums.keys == files.keys - "SHA256SUMS")
        }
        require(root.opt("schema") == 1 && root.opt("count") == rows.length() &&
            rows.length() + (if (!local && edition != null) 1 else 0) == members.size && releaseVersion.matches(version) &&
            ".." !in version && !version.endsWith('.')) { "LumaFlash 清单版本或目标数量错误" }
        val ids = mutableSetOf<String>()
        for (i in 0 until rows.length()) {
            val row = rows.getJSONObject(i)
            val filename = row.getString("filename")
            require(row.has("patch") == local) { "变更文件定义不完整" }
            val spec = if (local) LocalPatch.parse(row) else null
            val name = spec?.let { "patches/" + it.filename } ?: if (full) {
                row.getString("path").also { require(it.endsWith("/$filename")) }
            } else "firmware/$filename"
            // Earlier manifests can explicitly mark an uncatalogued target (e.g. P2400)
            // and have null version/mount fields. Never invent a version or inherit consent.
            val matched = row.opt("catalog_matched") as? Boolean ?: false
            val inputVersion = if (row.isNull("input_version")) null else row.getString("input_version")
            val target = ReleaseTarget(
                version, row.getString("id"), row.getString("model"), inputVersion, row.getString("generation"),
                if (row.isNull("mount")) "" else row.getString("mount"), matched
            )
            require(name in members && name !in targets && ids.add(target.id) && releaseFilename.matches(filename) &&
                targetId.matches(target.id) && target.model.safeDisplayText() &&
                (inputVersion?.safeDisplayText() ?: !matched) &&
                (target.mount.isEmpty() || target.mount.safeDisplayText()) &&
                target.generation == fileTypes[filename.substringAfterLast('.')] &&
                (spec?.size ?: row.opt("size")) == files.getValue(name).size.toInt() &&
                (spec?.digest ?: row.getString("sha256")) == checksums[name]) {
                "LumaFlash 清单的文件、大小、摘要或目标信息不一致"
            }
            targets[name] = target
            row.optString("board").takeIf { it.isNotBlank() && it.safeDisplayText() }?.let { markers[name] = it }
            if (spec != null) patches[name] = spec
            PanelVariant.parse(row, spec)?.let { panels[name] = it }
        }
        if (edition != null) {
            val name = edition.path
            require(name !in targets)
            if (local) {
                require(name !in files)
                choices += name
                patches[name] = patches.getValue("patches/" + V100Edition.REFERENCE + ".lfp")
            } else {
                require(full && name in members && checksums[name] == edition.patch.resultDigest &&
                    files.getValue(name).size == edition.patch.resultSize.toLong())
            }
            targets[name] = edition.target
        }
    }

    internal fun releaseTarget(member: String) = targets[member]
    internal fun boardMarker(member: String) = markers[member].orEmpty()

    fun label(member: String) = targets[member]?.let {
        "${it.label()} · ${it.id}\n${member.substringAfterLast('/')}"
    } ?: member

    fun choiceLabel(member: String) = targets[member]?.displayChoiceLabel() ?: member

    fun search(query: String): List<String> {
        val words = query.trim().split(Regex("\\s+")).filter { it.isNotEmpty() }
        if (words.isEmpty()) return members
        return members.filter { member ->
            targets[member]?.matchesChoice(words, member.substringAfterLast('/'))
                ?: words.all { member.contains(it, ignoreCase = true) }
        }
    }

    fun hasPanel(member: String): Boolean = member in panels

    fun inspect(member: String? = null, panel: Boolean = false): FirmwareProbe.FirmwareInfo {
        val name = requireNotNull(member ?: members.singleOrNull()) { "压缩包中有多个固件，请明确选择目标" }
        require(name in members) { "所选固件不在压缩包中" }
        if (panel) {
            val choice = requireNotNull(panels[name]) { "历史包缺少联动记录。" }
            throw LocalInputRequired(choice.patch, targets.getValue(name).copy(panel = true), choice.changes, name)
        }
        val edition = single?.takeIf { it.path == name }
        val data = readEntry(patches[name]?.let { "patches/" + it.filename } ?: name, MAX_FIRMWARE_BYTES)
        patches[name]?.let { throw LocalInputRequired(it, targets.getValue(name), data, name, edition) }
        val result = FirmwareProbe.inspect(data, name.substringAfterLast('/'))
        if (edition != null) require(result.valid && result.v100Single)
        val target = targets[name]
        checksums[name]?.let { require(it == result.sha256) { "所选固件 SHA-256 与压缩包清单不符" } }
        require(target == null || target.generation == result.protocol) { "清单目标与所选固件的协议不符" }
        return result.copy(fromZip = true, zipMember = name, target = target, checksumVerified = name in checksums)
    }

    override fun close() {
        try {
            zip.close()
        } finally {
            snapshot.delete()
        }
    }
}
