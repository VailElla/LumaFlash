package io.github.vailella.lumaflash.flasher

import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.InputStream
import java.net.SocketException
import java.net.SocketTimeoutException
import java.net.URI
import java.net.UnknownHostException
import java.security.PublicKey
import java.util.concurrent.locks.ReentrantLock
import java.util.zip.ZipFile
import kotlin.concurrent.withLock

private const val PREFIX = "library-"
private const val ENVELOPE = "LumaFlash-library.json"
private const val DOMAIN = "LumaFlash firmware library v1\n"
private const val ENGINE = 1
private const val SIGNED_LIMIT = 16 * 1024
private val publishLock = ReentrantLock()

internal val FlashSession.libraryBusy get() = active != null || importing || scan != null

/** Show a useful recovery step without exposing a URL, filename or server response. */
internal fun libraryFailureMessage(error: Throwable): String = when (error) {
    is LibraryUpgradeRequired -> "请先升级完整应用，再更新固件库。"
    is AppQuota -> "更新检查次数已达上限，请稍后再试。当前固件库仍可离线使用。"
    is UnknownHostException, is SocketException, is SocketTimeoutException ->
        "无法连接更新服务，请检查网络。当前固件库仍可离线使用。"
    is javax.net.ssl.SSLException -> "无法验证更新服务的安全连接。当前固件库仍可离线使用。"
    is IllegalArgumentException, is java.security.GeneralSecurityException ->
        "固件库更新未通过校验。当前固件库仍可离线使用。"
    else -> "无法获取或验证更新，当前固件库仍可离线使用。"
}

/** All retrieval and verification runs on a worker. Only publish() runs on the UI thread. */
internal class LibraryUpdates(
    private val root: File,
    private val seed: FirmwareLibrary,
    private val signer: PublicKey,
    private val fetch: (URI, (InputStream) -> Unit) -> Unit = ::fetchApp
) {
    @Volatile var active = load("active") ?: load("previous") ?: seed
        private set
    @Volatile var ready = load("ready")?.takeIf { newer(it) }
        private set

    private fun newer(next: FirmwareLibrary) =
        appVersionKey(next.catalog.version) > appVersionKey(active.catalog.version)

    private fun verify(signed: ByteArray, version: String? = null): JSONObject {
        require(signed.size in 1..SIGNED_LIMIT)
        val body = verifiedPayload(JSONObject(signed.decodeToString(throwOnInvalidSequence = true)), signer, DOMAIN)
        require(body.length() == 5 && body.opt("schema") == "lumaflash-library-1" &&
            body.getString("manifest").matches(libraryHash) && (version == null || body.opt("version") == version))
        appVersionKey(body.getString("version"))
        if (body.opt("engine") != ENGINE) throw LibraryUpgradeRequired()
        val deltas = body.getJSONObject("deltas")
        require(deltas.length() in 1..32)
        for (base in deltas.keys()) {
            val asset = deltas.getJSONObject(base)
            require(base.matches(libraryHash) && asset.length() == 2 && asset.getString("sha256").matches(libraryHash)
                && asset.opt("size") == asset.getInt("size") && asset.getInt("size") in 1..MAX_ZIP_BYTES)
        }
        return body
    }

    private fun load(slot: String): FirmwareLibrary? = try {
        val signed = File(root, "$slot.json").readBounded(SIGNED_LIMIT)
        val meta = verify(signed)
        val version = meta.getString("version")
        require(appVersionKey(version) > appVersionKey(seed.catalog.version))
        val digest = meta.getString("manifest")
        val catalog = LibraryCatalog(version, digest, File(root, "$digest.json").readBounded(CATALOG_LIMIT),
            OnlineFirmware(root), seed.catalog)
        seed.withCatalog(catalog, signed).also { it.verifyAll() }
    } catch (_: Exception) {
        null
    }

    private fun latest(index: JSONArray): String? {
        var best = appVersionKey(active.catalog.version)
        var result: String? = null
        repeat(index.length()) {
            val row = index.optJSONObject(it) ?: return@repeat
            if (row.opt("draft") != false || row.opt("prerelease") != false) return@repeat
            val tag = row.optString("tag_name")
            if (!tag.startsWith(PREFIX)) return@repeat
            val version = tag.removePrefix(PREFIX)
            val key = runCatching { appVersionKey(version) }.getOrNull() ?: return@repeat
            val assets = row.optJSONArray("assets") ?: return@repeat
            if (key > best && (0 until assets.length()).any { assets.optJSONObject(it)?.opt("name") == ENVELOPE }) {
                result = version
                best = key
            }
        }
        return result
    }

    private fun receive(url: String, limit: Int): ByteArray {
        lateinit var result: ByteArray
        fetch(URI(url)) { result = it.readFirmwareBytes(limit) }
        return result
    }

    fun check(startup: StartupIndex = StartupIndex(), progress: (String) -> Unit = {}): FirmwareLibrary? {
        ready?.let { return it }
        val index = startup.read { receive(INDEX, 2 * CATALOG_LIMIT).decodeToString(throwOnInvalidSequence = true) }
        val version = latest(JSONArray(index)) ?: return null
        val url = "https://github.com/VailElla/LumaFlash/releases/download/$PREFIX$version/"
        val signed = receive(url + ENVELOPE, SIGNED_LIMIT)
        val meta = verify(signed, version)
        val deltas = meta.getJSONObject("deltas")
        val base = listOf(active, seed).firstOrNull { deltas.has(it.catalog.digest) }
            ?: throw LibraryUpgradeRequired()
        val digest = base.catalog.digest
        val asset = deltas.getJSONObject(digest)
        val size = asset.getInt("size")
        val temp = File.createTempFile("delta", ".part", root)
        try {
            progress("下载增量包 · " + (size + 1023) / 1024 + " KB")
            fetch(URI(url + "LumaFlash-Library-$version-$digest.zip")) { input ->
                temp.outputStream().use { input.copyBoundedTo(it, size) }
            }
            temp.verifyLibraryFile(size, asset.getString("sha256"))
            progress("校验固件和配对数据…")
            return publishLock.withLock {
                // An older background download must not displace a newer verified candidate.
                val existing = listOfNotNull(load("active"), load("ready"))
                    .maxByOrNull { appVersionKey(it.catalog.version) }
                val result = if (existing != null && appVersionKey(existing.catalog.version) >= appVersionKey(version)) {
                    require(appVersionKey(existing.catalog.version) != appVersionKey(version) ||
                        existing.catalog.digest == meta.getString("manifest"))
                    if (!newer(existing)) return@withLock null
                    existing
                } else {
                    val catalog = ZipFile(temp).use { reconstruct(it, base, version, meta.getString("manifest")) }
                    seed.withCatalog(catalog, signed).also {
                        it.verifyAll()
                        File(root, catalog.digest + ".json").saveLibraryBytes(catalog.raw)
                    }
                }
                File(root, "ready.json").saveLibraryBytes(requireNotNull(result.envelope))
                ready = result
                result
            }
        } finally {
            temp.delete()
        }
    }

    private fun reconstruct(zip: ZipFile, base: FirmwareLibrary, version: String, digest: String): LibraryCatalog {
        val remaining = zip.libraryMembers()
        val raw = zip.memberBytes("manifest.json", CATALOG_LIMIT)
        remaining.remove("manifest.json")
        val catalog = LibraryCatalog(version, digest, raw, OnlineFirmware(root), base.catalog)
        for ((name, image) in catalog.images) {
            if (Thread.currentThread().isInterrupted) throw InterruptedException()
            val prior = base.catalog.images.getValue(name)
            val data = when {
                prior.digest == image.digest -> base.bytes(name)
                remaining.remove("edits/$name.lfp") -> {
                    val changes = zip.memberBytes("edits/$name.lfp", image.size - 1)
                    // The signature binds the patch. LFP1 binds the verified old and new images.
                    LocalPatch("$name.lfp", changes.size, FirmwareProbe.sha256Hex(changes),
                        prior.entry.filename, "library", prior.size, prior.digest,
                        image.entry.filename, image.size, image.digest).apply(changes, base.bytes(name))
                }
                else -> {
                    require(remaining.remove("edits/$name.fw"))
                    zip.memberBytes("edits/$name.fw", image.size)
                }
            }
            image.inspect(data, "2867")
            if (image.digest != seed.catalog.images.getValue(name).digest && image.digest != prior.digest) {
                File(root, image.digest + ".fw").saveLibraryBytes(data)
            }
        }
        require(remaining.isEmpty())
        return catalog
    }

    fun revalidate(): FirmwareLibrary {
        val candidate = load("ready")
        if (candidate == null || !newer(candidate) || candidate.catalog.digest != ready?.catalog?.digest) {
            ready = null
            error("固件库已变化，请重新检查。")
        }
        return candidate
    }

    /** The same main thread admits scans, permission requests, imports and flash attempts. */
    fun publish(candidate: FirmwareLibrary, session: FlashSession) {
        check(publishLock.tryLock()) { "固件库正在校验，请稍后再试。" }
        try {
            activate(candidate, session)
        } finally {
            publishLock.unlock()
        }
    }

    private fun activate(candidate: FirmwareLibrary, session: FlashSession) {
        check(!session.libraryBusy && newer(candidate) && candidate.catalog.digest == ready?.catalog?.digest)
        val envelope = requireNotNull(candidate.envelope)
        require(File(root, "ready.json").readBounded(SIGNED_LIMIT).contentEquals(envelope))
        val pointer = File(root, "active.json")
        val same = pointer.isFile && runCatching { pointer.readBounded(SIGNED_LIMIT).contentEquals(envelope) }
            .getOrDefault(false)
        if (pointer.isFile && !same) {
            val other = runCatching { verify(pointer.readBounded(SIGNED_LIMIT)).getString("version") }.getOrNull()
            if (other != null) require(appVersionKey(candidate.catalog.version) > appVersionKey(other))
        }
        if (!same) active.envelope?.let { File(root, "previous.json").saveLibraryBytes(it) }
        pointer.saveLibraryBytes(envelope)
        active = candidate
        ready = null
    }

    /** Only our digest-named objects are eligible for collection, off the UI thread. */
    fun prune() = publishLock.withLock {
        val retained = listOfNotNull(active, ready, load("active"), load("ready"), load("previous"))
        val catalogs = retained.map { it.catalog.digest }.toSet()
        val images = retained.flatMap { it.catalog.images.values }.map { it.digest }.toSet()
        root.listFiles()?.forEach { file ->
            val digest = file.nameWithoutExtension
            if (digest.matches(libraryHash) && ((file.extension == "json" && digest !in catalogs) ||
                    (file.extension == "fw" && digest !in images))) file.delete()
        }
    }
}
