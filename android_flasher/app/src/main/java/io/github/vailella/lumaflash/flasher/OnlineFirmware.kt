package io.github.vailella.lumaflash.flasher

import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.URI
import java.util.zip.ZipFile

internal const val RETIRED_SOURCE = "https://raw.githubusercontent.com/VailElla/LumaFlash/firmware/manifest.json"
internal const val DEFAULT_SOURCE = "https://github.com/VailElla/LumaFlash/releases/latest"
private const val MANIFEST_LIMIT = 1024 * 1024

internal class OnlineFirmware private constructor(
    private val cache: File,
    private val fetch: (URI, (InputStream) -> Unit) -> Unit,
    private val releaseListing: (() -> JSONArray)?
) {
    constructor(cache: File, fetch: (URI, (InputStream) -> Unit) -> Unit) : this(cache, fetch, null)
    constructor(cache: File) : this(cache, ::download, {
        var index: JSONArray? = null
        fetchApp(URI(INDEX)) {
            index = JSONArray(it.readFirmwareBytes(2 * MANIFEST_LIMIT).decodeToString(throwOnInvalidSequence = true))
        }
        requireNotNull(index)
    })

    companion object {
        /** Offline transport for the same first-party discovery route. */
        internal fun rehearsal(cache: File, releaseListing: () -> JSONArray,
                               fetch: (URI, (InputStream) -> Unit) -> Unit) =
            OnlineFirmware(cache, fetch, releaseListing)
    }

    data class Entry(val target: ReleaseTarget, val filename: String, val size: Int, val digest: String,
                     val url: URI, val bundled: Boolean, val patch: LocalPatch? = null,
                     val panel: PanelVariant? = null, val linked: Entry? = null,
                     val pairingPlan: JSONObject? = null, val family: String = "", val board: String = "",
                     val container: Boolean? = null, val inputDigest: String = "",
                     val archiveMember: String? = null, val sourcePairing: String = Pairing.PUBLIC,
                     val single: V100Edition? = null, val reference: Entry? = null) {
        override fun toString() = "${target.label()} · ${target.id}\n$filename"

        fun compatibleWith(device: GodoxUsbDeviceInfo): Boolean {
            if (target.generation != device.protocol) return false
            if (device.protocol != "G3") return true
            if (container != null && container != device.g3V2) return false
            return !device.g3V2 || FirmwareProbe.g3DeviceIdMatchesText(device.g3DeviceId, filename)
        }
    }

    data class Catalog(val entries: List<Entry>, val offline: Boolean) {
        val historical get() = entries.any { it.sourcePairing == Pairing.PREVIOUS || it.linked != null || it.panel != null }
    }

    fun catalog(source: String): Catalog {
        if (source != DEFAULT_SOURCE && source != RETIRED_SOURCE) return readCatalog(source)
        val cached = File(cache, "official-releases.json")
        val rows = try {
            releaseListing?.invoke()
        } catch (e: Exception) {
            if (e !is java.io.IOException && e !is AppQuota) throw e
            null
        }
        fun standard(index: JSONArray) = latestRelease(index, "2000.1.1", "legacy-disabled-") {
            it.unified && appVersionKey(it.version) >= appVersionKey(FIRST_UNIFIED)
        }
        val live = rows?.let(::standard)
        val release = live ?: cached.takeIf { it.isFile }?.inputStream()?.use {
            standard(JSONArray(it.readFirmwareBytes(2 * MANIFEST_LIMIT).decodeToString(throwOnInvalidSequence = true)))
        } ?: ReleaseSelection("release-$FIRST_UNIFIED", FIRST_UNIFIED, setOf(FULL_RELEASE_MANIFEST, PATCH_RELEASE_MANIFEST))
        val catalog = unifiedCatalog(release)
        if (live != null) save(cached, rows.toString().encodeToByteArray())
        return catalog
    }

    internal fun unifiedCatalog(release: ReleaseSelection, patches: Boolean = false): Catalog {
        require(release.unified)
        val version = firmwareReleaseVersion(release.version)
        var full: JSONObject? = null
        val catalog = readCatalog(release.asset(FULL_RELEASE_MANIFEST)) { doc ->
            require(doc.opt("version") == version && doc.isNull("distribution") &&
                doc.opt("profile") == "author-default" && doc.opt("pairing") == "D789" &&
                doc.optString("commit").matches(Regex("[a-f0-9]{40}")))
            val targets = doc.getJSONArray("targets")
            repeat(targets.length()) {
                val item = targets.getJSONObject(it)
                require(!item.has("linked") && !item.has("lumasync")) { "请选择标准固件库。" }
            }
            full = doc
        }
        if (!patches) return catalog
        val original = requireNotNull(full)
        val change = readCatalog(release.asset(PATCH_RELEASE_MANIFEST)) { doc ->
            require(doc.opt("version") == version && doc.opt("distribution") == PATCH_DISTRIBUTION &&
                doc.opt("pairing") == "D789" && doc.opt("commit") == original.opt("commit") &&
                doc.optJSONObject(V100Edition.FIELD)?.toString() == original.optJSONObject(V100Edition.FIELD)?.toString() &&
                manifestHardware(original, "linked") == manifestHardware(doc, "lumasync"))
        }
        return change.copy(offline = change.offline || catalog.offline)
    }

    private fun manifestHardware(doc: JSONObject, option: String): Map<String, List<Any?>> {
        val rows = doc.getJSONArray("targets")
        return (0 until rows.length()).associate { i ->
            val r = rows.getJSONObject(i)
            r.getString("id") to (listOf("model", "generation", "mount", "board",
                "input_version", "input_sha256", "size", "sha256").map(r::opt) + r.optJSONObject(option)?.getString("sha256"))
        }
    }

    private fun readCatalog(source: String, validate: ((JSONObject) -> Unit)? = null): Catalog {
        val uri = https(URI(source))
        val file = File(cache, FirmwareProbe.sha256Hex(source.toByteArray()) + ".json")
        return try {
            val data = receive(uri, MANIFEST_LIMIT)
            validate?.invoke(JSONObject(data.decodeToString(throwOnInvalidSequence = true)))
            val entries = parse(uri, data)
            save(file, data)
            Catalog(entries, false)
        } catch (e: Exception) {
            if (!file.isFile) throw e
            val data = file.inputStream().use { it.readFirmwareBytes(MANIFEST_LIMIT) }
            validate?.invoke(JSONObject(data.decodeToString(throwOnInvalidSequence = true)))
            Catalog(parse(uri, data), true)
        }
    }

    internal fun parse(uri: URI, bytes: ByteArray): List<Entry> {
        val root = JSONObject(bytes.decodeToString(throwOnInvalidSequence = true))
        val rows = root.getJSONArray("targets")
        val version = root.getString("version")
        val patches = root.opt("distribution") == PATCH_DISTRIBUTION
        val profile = if (root.has("pairing")) root.getString("pairing") else Pairing.PUBLIC
        require(!patches || profile == Pairing.PUBLIC) { "更新包配对设置不匹配，请使用新版更新包或完整固件。" }
        require(root.isNull("distribution") || patches) { "未知固件发布格式" }
        require(root.opt("schema") == 1 && rows.length() in 1..256 && root.opt("count") == rows.length()
            && version.matches(Regex("[A-Za-z0-9][A-Za-z0-9_.-]{0,55}"))
            && ".." !in version && !version.endsWith('.')) { "发布清单格式错误" }
        val ids = mutableSetOf<String>()
        val entries = List(rows.length()) { i ->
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
            val unifiedVersion = unifiedAssetVersion(uri.toString(), FULL_RELEASE_MANIFEST)
            require(unifiedVersion == null || unifiedVersion == version)
            val fullArchive = unifiedVersion?.let { "LumaFlash-Firmware-$it.zip" }
            val bundled = row.isNull("url") || fullArchive != null
            val path = fullArchive ?: if (bundled) "LumaFlash-$version.zip" else row.getString("url")
            require(row.has("patch") == patches) { "变更包清单不完整" }
            val spec = if (patches) LocalPatch.parse(row) else null
            val inputDigest = row.optString("input_sha256")
            if (root.opt("profile") == "author-default") {
                for (image in listOfNotNull(row, row.optJSONObject("linked"))) {
                    require(image.optJSONObject("pairing_plan")?.opt("source") == image.getString("sha256")) {
                        "完整固件缺少匹配的配对记录。"
                    }
                }
            }
            val linked = if (row.has("linked")) {
                val source = requireNotNull(x3ProSources[target.id])
                val item = row.getJSONObject("linked")
                val other = item.getString("sha256")
                require(!patches && !row.isNull("url") && !row.has("lumasync") && target.generation == "G3" &&
                    target.mount == source.mount && target.model == source.model &&
                    target.inputVersion == source.version && row.opt("input_sha256") == source.digest &&
                    size == source.size && item.opt("size") == size && name.endsWith(".bin") &&
                    item.getString("filename") == name.dropLast(4) + "_LumaSync.bin" &&
                    other != digest && other.matches(Regex("[a-f0-9]{64}")) &&
                    item.getString("url") != row.optString("url")) { "联动版与型号或卡口不符。" }
                Entry(target.copy(panel = true), item.getString("filename"), size, other,
                    if (fullArchive == null) https(URI(item.getString("url"))) else https(uri.resolve(fullArchive)),
                    fullArchive != null, pairingPlan = item.optJSONObject("pairing_plan"),
                    board = row.optString("board"), container = row.opt("container") as? Boolean, inputDigest = inputDigest,
                    sourcePairing = profile, archiveMember = fullArchive?.let { archiveEntry(item) })
            } else null
            Entry(target, name, size, digest, https(uri.resolve(path)), bundled, spec,
                PanelVariant.parse(row, spec), linked, row.optJSONObject("pairing_plan"),
                row.optString("family"), row.optString("board"), row.opt("container") as? Boolean, inputDigest,
                sourcePairing = profile, archiveMember = fullArchive?.let { archiveEntry(row) })
        }
        val single = V100Edition.parse(root) ?: return entries
        val ref = entries.single { it.target.id == V100Edition.REFERENCE }
        val member = if (patches) null else single.path
        return entries + Entry(single.target, single.patch.resultName, single.patch.resultSize,
            single.patch.resultDigest, ref.url, true, patch = ref.patch, pairingPlan = single.plan,
            family = "V100", container = false, archiveMember = member, single = single, reference = ref)
    }

    fun complete(request: LocalInputRequired, base: ByteArray): FirmwareProbe.FirmwareInfo {
        val (bytes, info) = request.assemble(base)
        save(File(cache, info.sha256 + ".fw"), bytes)
        return info
    }

    fun load(entry: Entry, base: ByteArray? = null, panel: Boolean = false,
             pairingKey: String = Pairing.PUBLIC): FirmwareProbe.FirmwareInfo {
        if (entry.single != null) {
            require(!panel)
            if (entry.patch != null) {
                require(pairingKey == Pairing.PUBLIC)
                val reference = try {
                    loadSelected(requireNotNull(entry.reference), base, null)
                } catch (request: LocalInputRequired) {
                    throw LocalInputRequired(request.spec, entry.target, request.changes, single = entry.single)
                }
                return entry.single.apply(reference.rawBytes, pairingKey)
            }
        }
        if (!panel || entry.linked != null) {
            val selected = if (panel) requireNotNull(entry.linked) else entry
            require(selected.pairingPlan == null || selected.pairingPlan.opt("source") == selected.digest) {
                "配对记录与所选固件不匹配，请重新获取。"
            }
            require(pairingKey == Pairing.PUBLIC || selected.pairingPlan != null) { "请使用完整固件源设置 KEY。" }
            return Pairing.apply(loadSelected(selected, base, null), selected.pairingPlan, pairingKey, selected.sourcePairing)
        }
        require(pairingKey == Pairing.PUBLIC) { "请使用完整固件源设置 KEY。" }
        val option = requireNotNull(entry.panel) { "历史包缺少联动记录。" }
        val spec = option.patch
        return loadSelected(entry.copy(target = entry.target.copy(panel = true),
            filename = spec.resultName, size = spec.resultSize, digest = spec.resultDigest,
            patch = spec, panel = null), base, option.changes)
    }

    private fun loadSelected(entry: Entry, base: ByteArray?, inlineChanges: ByteArray?): FirmwareProbe.FirmwareInfo {
        require(base == null || entry.patch != null) { "此固件源不接受输入文件" }
        // Keep complete images scoped to the selected hardware and edition.
        // A patch result is independently bound by its verified LFP header.
        val binding = if (entry.patch == null) {
            val target = entry.target
            val identity = JSONArray(listOf(target.id, target.generation, target.mount, entry.board,
                entry.inputDigest, target.inputVersion, target.panel))
            "." + FirmwareProbe.sha256Hex(identity.toString().toByteArray())
        } else ""
        val file = File(cache, entry.digest + binding + ".fw")
        val cached = file.takeIf { it.length() == entry.size.toLong() }
            ?.inputStream()?.use { it.readFirmwareBytes(entry.size) }
            ?.takeIf { FirmwareProbe.sha256Hex(it) == entry.digest }
        val spec = entry.patch
        if (spec != null) {
            // Validate the selected patch header even if a same-sized image is cached.
            val path = File(cache, spec.digest + ".lfp")
            val saved = inlineChanges ?: path.takeIf { it.length() == spec.size.toLong() }
                ?.inputStream()?.use { it.readFirmwareBytes(spec.size) }
                ?.takeIf { FirmwareProbe.sha256Hex(it) == spec.digest }
            val request = LocalInputRequired(spec, entry.target, saved ?: extract(entry))
            if (saved == null) save(path, request.changes)
            if (base != null) return complete(request, base)
            if (cached == null) throw request
        }
        val bytes = cached ?: if (entry.bundled) extract(entry) else receive(entry.url, entry.size)
        require(bytes.size == entry.size && FirmwareProbe.sha256Hex(bytes) == entry.digest) { "固件长度或 SHA-256 不符" }
        val fw = FirmwareProbe.inspect(bytes, entry.filename)
        if (entry.single != null) require(fw.v100Single)
        require(fw.valid && fw.protocol == entry.target.generation &&
            (entry.container == null || entry.container == fw.g3IsV2Container)) {
            "固件格式或协议错误：${fw.errors.joinToString()}"
        }
        if (cached == null) save(file, bytes)
        return fw.copy(target = entry.target, checksumVerified = true)
    }

    private fun extract(entry: Entry): ByteArray {
        val temp = File.createTempFile("release", ".zip", cache)
        try {
            val limit = if (entry.archiveMember == null) MAX_ZIP_BYTES else 2 * MAX_ZIP_BYTES
            fetch(entry.url) { input -> temp.outputStream().use { input.copyBoundedTo(it, limit) } }
            return ZipFile(temp).use { zip ->
                val name = entry.archiveMember ?: entry.patch?.let { "patches/" + it.filename } ?: "firmware/" + entry.filename
                val size = entry.patch?.size ?: entry.size
                require(zip.size() in 1..(if (entry.archiveMember == null) 256 else 4096)) { "压缩包成员过多" }
                val member = requireNotNull(zip.entries().asSequence().singleOrNull {
                    it.name.equals(name, ignoreCase = true)
                }) { "压缩包成员缺失或重复" }
                require(member.name == name && member.size == size.toLong()) { "包内文件名或长度错误" }
                zip.getInputStream(member).use { it.readFirmwareBytes(size) }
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

/** A suggestion never overrides a reported device or chooses between distinct editions. */
internal fun recommendedBoards(entries: List<OnlineFirmware.Entry>, device: GodoxUsbDeviceInfo?): Set<String> =
    entries.filter { it.family.isNotBlank() }
        .groupBy { it.family to it.target.mount }.values.mapNotNull { group ->
            if (group.size < 2 || group.any { it.target.id in setOf("it32", "it32_wz", "ad600m", "ad600bm_g3") })
                return@mapNotNull null
            group.filter { device == null || it.compatibleWith(device) }.minByOrNull { entry ->
                when {
                    entry.target.id in setOf("ad200a", "x2tc") || entry.board.contains("新板") -> 0
                    Regex("旧板|早期|无 ").containsMatchIn(entry.board) -> 2
                    else -> 1
                }
            }?.target?.id
        }.toSet()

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


private fun archiveEntry(image: JSONObject): String {
    val value = image.getString("path")
    require(value.length in 1..480 && value.none { it.code < 32 || it == '\\' })
    val parts = value.split('/')
    require(parts.all { it.isNotEmpty() && it != "." && it != ".." } && parts.last() == image.getString("filename"))
    return value
}
