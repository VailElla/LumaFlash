package io.github.vailella.lumaflash.flasher

import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.URI
import java.security.MessageDigest
import java.security.PublicKey
import java.security.Signature
import java.time.LocalDate
import java.util.Base64

internal const val INDEX = "https://api.github.com/repos/VailElla/LumaFlash/releases?per_page=30"
private const val DOWNLOAD = "https://github.com/VailElla/LumaFlash/releases/download/apps-"
private const val MANIFEST = "LumaFlash-updates.json"
private const val APK_LIMIT = 64 * 1024 * 1024
internal class AppQuota(val retryAt: Long) : Exception()

/** Share only the public listing between the two workers started by this activity. */
internal class StartupIndex {
    private var response: Result<String>? = null

    @Synchronized fun read(load: () -> String): String =
        (response ?: runCatching(load).also { response = it }).getOrThrow()
}

internal fun appRetryAt(code: Int, remaining: String?, reset: String?, after: String?, now: Long): Long {
    if (code != 429 && (code != 403 || (remaining != "0" && after.isNullOrBlank()))) return 0
    val delay = after?.takeIf { it.length <= 8 }?.toLongOrNull() ?: 0
    val epoch = reset?.takeIf { remaining == "0" && it.length <= 11 }?.toLongOrNull() ?: 0
    return maxOf(now + 60, now + delay, epoch) + 1
}

private val appVersion = Regex("""(?:20)?[0-9]{2}\.[0-9]{1,2}\.[0-9]{1,2}(?:\.[1-9][0-9]{0,5})?""")

internal fun appVersionKey(value: String): Long {
    require(appVersion.matches(value))
    val parts = value.split('.').map(String::toInt)
    val day = LocalDate.of(2000 + parts[0] % 100, parts[1], parts[2])
    return day.toEpochDay() * 1000000L + parts.getOrElse(3) { 0 }
}

internal fun trustedAppUri(uri: URI): URI {
    require(uri.toString().length <= 8192 && uri.scheme == "https" && uri.fragment == null &&
        (uri.toString() == INDEX || uri.rawAuthority in setOf(
            "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com")))
    return uri
}

internal fun fetchApp(uri: URI, consume: (InputStream) -> Unit) {
    var current = trustedAppUri(uri)
    repeat(5) {
        val connection = current.toURL().openConnection() as HttpURLConnection
        try {
            connection.instanceFollowRedirects = false
            connection.useCaches = false
            connection.connectTimeout = 8000
            connection.readTimeout = 15000
            connection.setRequestProperty("User-Agent", "LumaFlash-App-Updates/1")
            val code = connection.responseCode
            if (code == 403 || code == 429) {
                val retryAt = appRetryAt(code, connection.getHeaderField("X-RateLimit-Remaining"),
                    connection.getHeaderField("X-RateLimit-Reset"), connection.getHeaderField("Retry-After"),
                    System.currentTimeMillis() / 1000)
                if (retryAt > 0) throw AppQuota(retryAt)
            }
            when (code) {
                200 -> {
                    connection.inputStream.use(consume)
                    return
                }
                301, 302, 303, 307, 308 -> {
                    val location = requireNotNull(connection.getHeaderField("Location"))
                    current = trustedAppUri(current.resolve(location))
                }
                else -> error("应用更新服务暂不可用")
            }
        } finally {
            connection.disconnect()
        }
    }
    error("应用更新地址无效")
}

internal data class AppIdentity(
    val id: String, val version: String, val code: Long, val certificate: String
)

internal data class AppUpdate(val version: String, val size: Int, val digest: String) {
    fun checkIdentity(installed: AppIdentity, candidate: AppIdentity) {
        require(candidate.id == installed.id && candidate.certificate == installed.certificate &&
            candidate.code > installed.code && candidate.version == version &&
            appVersionKey(version) > appVersionKey(installed.version))
    }

    fun checkFile(file: File) {
        require(file.isFile && file.length() == size.toLong())
        val hash = MessageDigest.getInstance("SHA-256")
        file.inputStream().buffered().use { stream ->
            val buffer = ByteArray(64 * 1024)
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
}

/** Authenticate exact bytes using the installed APK's signer and a fixed protocol domain. */
internal fun verifiedPayload(envelope: JSONObject, signer: PublicKey, domain: String): JSONObject {
    require(envelope.length() == 3)
    val decoder = Base64.getDecoder()
    require(decoder.decode(envelope.getString("key")).contentEquals(signer.encoded))
    val payload = decoder.decode(envelope.getString("signed"))
    val signature = Signature.getInstance("SHA256withRSA")
    signature.initVerify(signer)
    signature.update(domain.toByteArray())
    signature.update(payload)
    require(signature.verify(decoder.decode(envelope.getString("signature"))))
    return JSONObject(payload.decodeToString(throwOnInvalidSequence = true))
}

internal class AppUpdates(
    private val cache: File,
    private val current: String,
    private val signer: PublicKey,
    private val fetch: (URI, (InputStream) -> Unit) -> Unit = ::fetchApp
) {
    fun latest(index: JSONArray): String? {
        var best = appVersionKey(current)
        var result: String? = null
        for (i in 0 until index.length()) {
            val row = index.optJSONObject(i) ?: continue
            if (row.opt("draft") != false || row.opt("prerelease") != false) continue
            val tag = row.optString("tag_name")
            if (!tag.startsWith("apps-")) continue
            val version = tag.removePrefix("apps-")
            val key = runCatching { appVersionKey(version) }.getOrNull() ?: continue
            if (key <= best) continue
            val assets = row.optJSONArray("assets") ?: continue
            val names = (0 until assets.length()).map { assets.optJSONObject(it)?.optString("name") }
            if (MANIFEST in names && "LumaFlash-$version-Android.apk" in names) {
                result = version
                best = key
            }
        }
        return result
    }

    fun verify(envelope: JSONObject, version: String): AppUpdate {
        require(appVersionKey(version) > appVersionKey(current))
        val body = verifiedPayload(envelope, signer, "LumaFlash app update v1\n")
        require(body.length() == 3 && body.getString("schema") == "lumaflash-apps-1" &&
            body.get("version") == version)
        val apk = body.getJSONObject("assets").getJSONObject("Android")
        val size = apk.getInt("size")
        val digest = apk.getString("sha256")
        require(apk.length() == 2 && apk.get("size") == size && size in 1..APK_LIMIT &&
            digest.matches(Regex("[a-f0-9]{64}")))
        return AppUpdate(version, size, digest)
    }

    private fun read(url: String, limit: Int): String {
        lateinit var data: String
        fetch(URI(url)) { data = it.readFirmwareBytes(limit).decodeToString(throwOnInvalidSequence = true) }
        return data
    }

    fun file(update: AppUpdate) = File(cache, update.digest + ".apk")

    fun prepare(startup: StartupIndex = StartupIndex()): AppUpdate? {
        val version = latest(JSONArray(startup.read { read(INDEX, 2 * 1024 * 1024) })) ?: return null
        val base = "$DOWNLOAD$version/"
        val update = verify(JSONObject(read(base + MANIFEST, 16 * 1024)), version)
        check(cache.isDirectory || cache.mkdirs())
        val target = file(update)
        if (runCatching { update.checkFile(target) }.isSuccess) return update
        val temp = File.createTempFile("update", ".part", cache)
        try {
            fetch(URI(base + "LumaFlash-$version-Android.apk")) { input ->
                temp.outputStream().use { input.copyBoundedTo(it, update.size) }
            }
            update.checkFile(temp)
            check(temp.renameTo(target))
            cache.listFiles()?.filter { it != target && it.name.matches(Regex("[a-f0-9]{64}[.]apk")) }
                ?.forEach { it.delete() }
            return update
        } finally {
            temp.delete()
        }
    }
}
