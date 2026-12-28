package io.github.vailella.lumaflash.flasher

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.net.URI
import java.security.KeyPairGenerator
import java.security.Signature
import java.util.Base64

class AppUpdatesTest {
    @get:Rule val temp = TemporaryFolder()
    private val current = "2026.12.28.2"
    private val version = "26.12.28.10"
    private val apk = "fixture APK bytes".toByteArray()
    private val digest = FirmwareProbe.sha256Hex(apk)
    private val manifest = "LumaFlash-updates.json"
    private val remote = "https://github.com/VailElla/LumaFlash/releases/download/apps-$version/"
    private val name = "LumaFlash-$version-Android.apk"

    companion object {
        private val keys by lazy { KeyPairGenerator.getInstance("RSA").apply { initialize(2048) }.generateKeyPair() }
    }

    private fun updates() = AppUpdates(temp.root, current, keys.public) { _, _ -> fail("Unexpected network request") }

    private fun row(v: String = version) = JSONObject()
        .put("tag_name", "apps-$v").put("draft", false).put("prerelease", false)
        .put("assets", JSONArray().put(JSONObject().put("name", manifest))
            .put(JSONObject().put("name", "LumaFlash-$v-Android.apk")
                .put("browser_download_url", "https://untrusted.example/other.apk")))

    private fun signed(size: Any = apk.size, hash: String = digest, tag: String = version): JSONObject {
        val payload = JSONObject().put("schema", "lumaflash-apps-1").put("version", tag)
            .put("assets", JSONObject().put("Android", JSONObject().put("size", size).put("sha256", hash)))
            .toString().toByteArray()
        val signature = Signature.getInstance("SHA256withRSA").run {
            initSign(keys.private)
            update("LumaFlash app update v1\n".toByteArray())
            update(payload)
            sign()
        }
        val b64 = Base64.getEncoder()
        return JSONObject().put("signed", b64.encodeToString(payload))
            .put("key", b64.encodeToString(keys.public.encoded))
            .put("signature", b64.encodeToString(signature))
    }

    @Test fun onlyNewerStableApplicationTagsWithBothAssetsAreEligible() {
        val rows = JSONArray().put(row()).put(row("2026.12.28.9")).put(row("2027.02.29"))
            .put(row("2027.01.01").put("draft", true)).put(row("2027.01.02").put("prerelease", true))
            .put(row("2027.01.03").put("assets", JSONArray()))
            .put(row().put("tag_name", "fw-2030.01.01")).put(row().put("tag_name", "v2027.01.01"))
        assertEquals(version, updates().latest(rows))
        assertNull(updates().latest(JSONArray().put(row(current)).put(row("26.12.28.1"))))
        assertTrue(appVersionKey("27.1.1") > appVersionKey("2026.12.31.99"))
        for (bad in listOf("26.13.1", "26.2.30", "26.1.1.-1", "26.1.1.00", "26.1.1/evil", "26.1.1\n")) {
            assertTrue(runCatching { appVersionKey(bad) }.isFailure)
        }
    }

    @Test fun rejectWrongKeySignatureVersionSizeAndDigest() {
        val client = updates()
        assertEquals(AppUpdate(version, apk.size, digest), client.verify(signed(), version))
        for (bad in listOf(signed().put("key", "AAAA"), signed().put("signed", "AAAA"),
            signed().put("signature", "AAAA"), signed(tag = "2026.12.28.11"),
            signed(0), signed("8"), signed(64 * 1024 * 1024 + 1), signed(hash = "ff"))) {
            assertTrue(runCatching { client.verify(bad, version) }.isFailure)
        }
        assertTrue(runCatching { client.verify(signed(tag = current), current) }.isFailure)
    }

    @Test fun downloadUsesOnlyFixedOriginsAndRechecksCachedBytes() {
        val requests = mutableListOf<String>()
        val client = AppUpdates(temp.root, current, keys.public) { uri, consume ->
            requests.add(uri.toString())
            val data = when (uri.toString()) {
                "https://api.github.com/repos/VailElla/LumaFlash/releases?per_page=30" ->
                    JSONArray().put(row()).toString().toByteArray()
                remote + manifest -> signed().toString().toByteArray()
                remote + name -> apk
                else -> error("unexpected URL")
            }
            consume(data.inputStream())
        }
        val update = requireNotNull(client.prepare())
        assertArrayEquals(apk, client.file(update).readBytes())
        client.prepare()
        assertEquals(1, requests.count { it == remote + name })
        client.file(update).writeBytes(ByteArray(apk.size))
        assertTrue(runCatching { update.checkFile(client.file(update)) }.isFailure)
        client.prepare()
        assertEquals(2, requests.count { it == remote + name })
        assertArrayEquals(apk, client.file(update).readBytes())
    }

    @Test fun partialOrCorruptDownloadsLeaveNoInstallableFile() {
        for (bad in listOf(apk.copyOf(apk.size - 1), apk + 1, ByteArray(apk.size))) {
            val client = AppUpdates(temp.root, current, keys.public) { uri, consume ->
                consume(when {
                    uri.host == "api.github.com" -> JSONArray().put(row()).toString().toByteArray()
                    uri.path.endsWith(manifest) -> signed().toString().toByteArray()
                    else -> bad
                }.inputStream())
            }
            assertTrue(runCatching { client.prepare() }.isFailure)
            assertTrue(temp.root.listFiles().orEmpty().isEmpty())
        }
    }

    @Test fun noDowngradesSignerChangesOrPackageSubstitution() {
        val update = updates().verify(signed(), version)
        val original = AppIdentity("installed", current, 4, "cert")
        val next = original.copy(version = version, code = 5)
        update.checkIdentity(original, next)
        for (bad in listOf(next.copy(id = "another"), next.copy(certificate = "changed"),
            next.copy(code = 4), next.copy(code = 3), next.copy(version = "26.12.28.9"))) {
            assertTrue(runCatching { update.checkIdentity(original, bad) }.isFailure)
        }
    }

    @Test fun redirectsStayOnExactHttpsReleaseHosts() {
        trustedAppUri(URI("https://release-assets.githubusercontent.com/asset?token=data"))
        for (bad in listOf("http://github.com/foo", "https://github.com:123/foo",
            "https://evil.example@github.com/foo", "https://github.com.evil.example/foo", "file:///tmp/foo")) {
            assertTrue(runCatching { trustedAppUri(URI(bad)) }.isFailure)
        }
    }

    @Test fun publicQuotaHonorsResetAndRetryAfter() {
        assertEquals(0L, appRetryAt(403, null, null, null, 100))
        assertEquals(0L, appRetryAt(404, "0", "200", "300", 100))
        assertEquals(201L, appRetryAt(403, "0", "200", "75", 100))
        assertEquals(251L, appRetryAt(429, "0", "200", "150", 100))
        assertEquals(161L, appRetryAt(429, null, null, null, 100))
    }
}
