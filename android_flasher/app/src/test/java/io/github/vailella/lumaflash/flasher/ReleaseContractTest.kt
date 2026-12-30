package io.github.vailella.lumaflash.flasher

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.assertThrows
import org.junit.Test
import java.io.ByteArrayOutputStream
import java.nio.file.Files
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

class ReleaseContractTest {
    private val version = "26.12.31"
    private val fw = version
    private val unified = "release-$version"
    private val app = "LumaFlash-updates.json"
    private val apk = "LumaFlash-$version-Android.apk"
    private val library = "LumaFlash-library.json"
    private val core = listOf("LumaFlash-release.json", "SHA256SUMS", app,
        "NOTICES.txt", "LumaFlash-$version-Windows-x64.exe", "LumaFlash-$version-macOS-arm64.dmg",
        "LumaFlash-$version-macOS-arm64.zip", apk, "LumaFlash-firmware.json",
        "LumaFlash-Firmware-$fw.zip", "LumaFlash-patches.json",
        "LumaFlash-$fw.zip") +
        listOf("receivers", "speedlights", "strobes", "triggers").map { "LumaFlash-Firmware-$fw-$it.zip" }

    private fun row(tag: String, names: List<String>, draft: Boolean = false) = JSONObject()
        .put("tag_name", tag).put("draft", draft).put("prerelease", false)
        .put("assets", JSONArray(names.map { JSONObject().put("name", it).put("browser_download_url", "https://wrong.invalid") }))

    @Test fun bridgeAndUnifiedTagsKeepSeparateSignedVersionsAndHost() {
        val bridge = row("apps-2026.12.30", listOf(app, "LumaFlash-2026.12.30-Android.apk"))
        val old = latestRelease(JSONArray(listOf(bridge)), "26.12.29", "apps-") { app in it.names }!!
        assertEquals("apps-2026.12.30", old.tag)
        val now = latestRelease(JSONArray(listOf(bridge, row(unified, core))), "26.12.29", "apps-") { app in it.names }!!
        assertEquals(version, now.version)
        assertEquals("https://github.com/VailElla/LumaFlash/releases/download/$unified/$apk", now.asset(apk))
        assertEquals(fw, firmwareReleaseVersion(now.version))
        assertEquals("00.1.1", firmwareReleaseVersion("2000.1.1"))
    }

    @Test fun shortYearUpgradePrefersUnifiedAndPreservesHistoricalUrls() {
        val installed = "2026.12.30.1"
        assertEquals(appVersionKey(installed), appVersionKey("26.12.30.1"))
        assertTrue(appVersionKey("26.12.31.1") > appVersionKey(installed))
        assertEquals("26.12.30.1", displayVersion(installed))
        assertEquals("V1.14", displayVersion("V1.14"))
        val compat = row("apps-$version", listOf(app, apk))
        val index = JSONArray(listOf(compat, row(unified, core)))
        assertEquals(unified, latestRelease(index, installed, "apps-") { app in it.names }!!.tag)
        assertNull(latestRelease(index, "20$version", "apps-") { true })
        val old = "https://github.com/VailElla/LumaFlash/releases/download/release-$installed/$FULL_RELEASE_MANIFEST"
        assertEquals(installed, unifiedAssetVersion(old, FULL_RELEASE_MANIFEST))
    }

    @Test fun publishedLibraryAndLegacyOnlyRequireTheirOwnSignedManifest() {
        val legacy = row("library-26.12.30", listOf(library))
        val index = JSONArray(listOf(legacy, row(unified, core)))
        assertEquals("library-26.12.30", latestRelease(index, "26.12.29", "library-") { library in it.names }!!.tag)
        index.put(row(unified, core + library))
        assertEquals(unified, latestRelease(index, "26.12.29", "library-") { library in it.names }!!.tag)
        assertNull(latestRelease(JSONArray(listOf(row(unified, core, draft = true))), "26.12.29", "apps-") { app in it.names })
    }

    @Test fun fullFirmwareRunsThroughDefaultRehearsalAndSamePageBundle() {
        val root = Files.createTempDirectory("unified-firmware").toFile()
        try {
            val image = makeValidArmBin(2048)
            val digest = FirmwareProbe.sha256Hex(image)
            val member = "引闪器/fixture/fixture.bin"
            val target = JSONObject().put("id", "fixture").put("model", "Fixture").put("generation", "G3")
                .put("filename", "fixture.bin").put("size", image.size).put("sha256", digest)
                .put("path", member).put("url", "https://wrong.invalid/stale-fw-tag")
                .put("pairing_plan", JSONObject().put("source", digest))
            val full = JSONObject().put("schema", 1).put("count", 1).put("version", fw).put("pairing", "D789")
                .put("profile", "author-default").put("commit", "e".repeat(40))
                .put("targets", JSONArray(listOf(target)))
            val bytes = ByteArrayOutputStream()
            ZipOutputStream(bytes).use {
                it.putNextEntry(ZipEntry(member))
                it.write(image)
            }
            val urls = mutableListOf<String>()
            val base = "https://github.com/VailElla/LumaFlash/releases/download/$unified/"
            val client = OnlineFirmware.rehearsal(root, { JSONArray(listOf(row(unified, core))) }) { uri, read ->
                urls.add(uri.toString())
                val data = when (uri.toString()) {
                    base + FULL_RELEASE_MANIFEST -> full.toString().toByteArray()
                    base + "LumaFlash-Firmware-$fw.zip" -> bytes.toByteArray()
                    else -> error("unexpected transport")
                }
                read(data.inputStream())
            }
            val entry = client.catalog(DEFAULT_SOURCE).entries.single()
            assertTrue(client.load(entry).checksumVerified)
            assertEquals(listOf(base + FULL_RELEASE_MANIFEST, base + "LumaFlash-Firmware-$fw.zip"), urls)

            val cold = root.resolve("empty").apply { mkdir() }
            val pin = "https://github.com/VailElla/LumaFlash/releases/download/release-$FIRST_UNIFIED/"
            full.put("version", firmwareReleaseVersion(FIRST_UNIFIED))
            val fallback = OnlineFirmware.rehearsal(cold, { JSONArray() }) { uri, read ->
                assertEquals(pin + FULL_RELEASE_MANIFEST, uri.toString())
                read(full.toString().byteInputStream())
            }
            full.put("pairing", "D798")
            assertThrows(IllegalArgumentException::class.java) { fallback.catalog(DEFAULT_SOURCE) }
            full.put("pairing", "D789")
            target.put("linked", JSONObject())
            assertThrows(IllegalArgumentException::class.java) { fallback.catalog(RETIRED_SOURCE) }
            target.remove("linked")
            assertEquals("D789", fallback.catalog(DEFAULT_SOURCE).entries.single().sourcePairing)
            val offline = OnlineFirmware.rehearsal(cold, { throw java.io.IOException() }) { _, _ ->
                throw java.io.IOException()
            }
            assertTrue(offline.catalog(RETIRED_SOURCE).offline)
        } finally {
            root.deleteRecursively()
        }
    }

    @Test fun coldCacheNeverReadsRetiredCatalog() {
        for (failed in listOf(false, true)) {
            val root = Files.createTempDirectory("cold").toFile()
            try {
                var requests = 0
                val client = OnlineFirmware.rehearsal(root, {
                    if (failed) throw java.io.IOException("offline") else JSONArray()
                }) { uri, _ ->
                    requests++
                    assertEquals("https://github.com/VailElla/LumaFlash/releases/download/release-$FIRST_UNIFIED/$FULL_RELEASE_MANIFEST", uri.toString())
                    throw java.io.IOException("unavailable")
                }
                assertThrows(java.io.IOException::class.java) { client.catalog(RETIRED_SOURCE) }
                assertEquals(1, requests)
            } finally {
                root.deleteRecursively()
            }
        }
    }

    @Test fun incompleteAndDuplicateUnifiedRowsCannotUseOldTagAsFallback() {
        for (names in listOf(core - "LumaFlash-patches.json", core + "lumaflash-updates.json")) {
            assertThrows(IllegalArgumentException::class.java) {
                latestRelease(JSONArray(listOf(row(unified, names))), "26.12.29", "apps-") { app in it.names }
            }
        }
    }
}
