package io.github.vailella.lumaflash.flasher

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.security.KeyFactory
import java.security.KeyPairGenerator
import java.security.Signature
import java.security.spec.X509EncodedKeySpec
import java.util.Base64
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

class LibraryUpdatesTest {
    @get:Rule val temp = TemporaryFolder()
    private val previous = "26.12.28"
    private var version = "26.12.28.1"
    private val manifest = "LumaFlash-library.json"
    private val remote get() = "https://github.com/VailElla/LumaFlash/releases/download/library-$version/"
    private val key by lazy { KeyPairGenerator.getInstance("RSA").apply { initialize(2048) }.generateKeyPair() }

    private fun index(v: String) = JSONArray().put(JSONObject().put("draft", false).put("prerelease", false)
        .put("tag_name", "library-$v").put("assets", JSONArray().put(JSONObject().put("name", manifest)
            .put("browser_download_url", "https://invalid.invalid/")))).toString().toByteArray()

    private fun zip(vararg files: Pair<String, ByteArray>): ByteArray {
        val out = ByteArrayOutputStream()
        ZipOutputStream(out).use { archive ->
            for ((name, bytes) in files) {
                archive.putNextEntry(ZipEntry(name))
                archive.write(bytes)
                archive.closeEntry()
            }
        }
        return out.toByteArray()
    }

    private fun sha(bytes: ByteArray) = FirmwareProbe.sha256Hex(bytes)
    private fun image(rev: Int) = makeValidArmBin(2048).apply {
        this[40] = rev.toByte()
        val pairing = Pairing.PUBLIC.toInt(16)
        this[512] = pairing.toByte()
        this[513] = (pairing ushr 8).toByte()
        this[514] = this[512]
        this[515] = this[513]
    }

    private fun rowName(v: String) = "images/AD100_LumaFlash_ad100_$v.bin"
    private fun catalog(v: String, bytes: ByteArray, board: String = "", badPlan: Boolean = false,
                        site: Int = 512): ByteArray {
        val probe = bytes.copyOf().apply { this[site] = 0x67; this[site + 1] = 0x28 }
        val row = JSONObject().put("id", "ad100").put("model", "AD100 Pro").put("board", board)
            .put("generation", "G3").put("family", "AD100 Pro").put("source", "AD100.bin")
            .put("kind", "flash").put("category", "demo").put("catalog_matched", true)
            .put("container", false).put("input_sha256", "a".repeat(64)).put("input_version", "V1.2")
            .put("format", "G3_RAW_BIN").put("size", bytes.size).put("sha256", sha(bytes))
            .put("mount", "").put("filename", rowName(v).substringAfterLast('/')).put("path", rowName(v))
            .put("url", "https://invalid.invalid/unused").put("pairing_plan", JSONObject()
                .put("source", sha(bytes)).put("test_sha256", if (badPlan) "a".repeat(64) else sha(probe))
                .put("sites", JSONArray().put(JSONArray().put(site).put("sync"))))
        return JSONObject().put("schema", 1).put("count", 1).put("version", v)
            .put("profile", "author-default").put("pairing", Pairing.PUBLIC).put("commit", "c".repeat(40))
            .put("targets", JSONArray().put(row)).toString().toByteArray()
    }

    private val seed by lazy { embedded(previous, 1) }

    private fun embedded(v: String, revision: Int): FirmwareLibrary {
        val body = image(revision)
        val catalog = catalog(v, body)
        val data = zip("manifest.json" to catalog, rowName(v) to body)
        val spec = JSONObject().put("size", data.size).put("sha256", sha(data))
            .put("manifest", sha(catalog)).put("version", v)
        return FirmwareLibrary.open(temp.root, spec) { data.inputStream() }
    }

    private val files = mutableMapOf<String, ByteArray>()
    private val requests = mutableListOf<String>()
    private val asset get() = remote + "LumaFlash-Library-$version-" + seed.catalog.digest + ".zip"

    private fun publish(engine: Int = 1, domain: String = "LumaFlash firmware library v1\n",
                        board: String = "", badPlan: Boolean = false, extra: Boolean = false, revision: Int = 2,
                        pairingOnly: Boolean = false) {
        val image = image(if (pairingOnly) 1 else revision)
        val meta = catalog(version, image, board, badPlan, if (pairingOnly) 514 else 512)
        val members = mutableListOf("manifest.json" to meta)
        if (!pairingOnly) members += "edits/ad100.fw" to image
        if (extra) members += "../bad" to byteArrayOf(1)
        val data = zip(*members.toTypedArray())
        val body = JSONObject().put("version", version).put("schema", "lumaflash-library-1")
            .put("engine", engine).put("manifest", sha(meta)).put("deltas", JSONObject()
                .put(seed.catalog.digest, JSONObject().put("size", data.size).put("sha256", sha(data))))
            .toString().toByteArray()
        val sig = Signature.getInstance("SHA256withRSA").run {
            initSign(key.private)
            update(domain.toByteArray())
            update(body)
            sign()
        }
        val enc = Base64.getEncoder()
        files[INDEX] = index(version)
        files[remote + manifest] = JSONObject().put("key", enc.encodeToString(key.public.encoded))
            .put("signed", enc.encodeToString(body)).put("signature", enc.encodeToString(sig)).toString().toByteArray()
        files[asset] = data
    }

    private fun client() = LibraryUpdates(temp.root, seed, key.public) { uri, consume ->
        requests += uri.toString()
        (files[uri.toString()] ?: throw IOException("offline")).inputStream().use(consume)
    }

    private fun rehearsal(fw: FirmwareProbe.FirmwareInfo) {
        val session = FlashSession()
        session.beginImport()
        session.finishImport(fw)
        val job = requireNotNull(session.beginFlash(true, null, false))
        assertTrue(job.dryRun)
        for (stage in listOf("init", "erase", "write", "done")) job.onProgress(stage) { fail("USB") }
        assertTrue(job.completed)
        session.finish(job)
    }

    @Test fun exactLegacyFileReferenceStillPinsTheSource() {
        val parser = OnlineFirmware(temp.root)
        val previousBytes = catalog(previous, image(1))
        val base = LibraryCatalog(previous, sha(previousBytes), previousBytes, parser)
        fun migrated(name: String): LibraryCatalog {
            val doc = JSONObject(catalog(version, image(2)).decodeToString())
            doc.getJSONArray("targets").getJSONObject(0).put("source", "ref-" + sha(name.toByteArray()))
            val raw = doc.toString().toByteArray()
            return LibraryCatalog(version, sha(raw), raw, parser, base)
        }
        assertEquals(1, migrated("AD100.bin").images.size)
        assertThrows(LibraryUpgradeRequired::class.java) { migrated("ad100.bin") }
    }

    @Test fun onlyTheInitialListingIsSharedAcrossTheTwoUpdateChannels() {
        publish()
        val store = client()
        val app = AppUpdates(temp.newFolder(), "2026.12.28.4", key.public) { uri, consume ->
            requests += uri.toString()
            files.getValue(uri.toString()).inputStream().use(consume)
        }
        val startup = StartupIndex()
        assertNull(app.prepare(startup))
        assertEquals(version, store.check(startup)!!.catalog.version)
        assertEquals(listOf(INDEX, remote + manifest, asset), requests)
        assertNull(app.prepare())
        assertEquals(2, requests.count { it == INDEX })
    }

    @Test fun sharedOfflineStartupDoesNotBlockAFreshManualCheck() {
        val startup = StartupIndex()
        val store = client()
        assertTrue(runCatching { store.check(startup) }.exceptionOrNull() is IOException)
        val app = AppUpdates(temp.newFolder(), "2026.12.28.4", key.public) { _, _ -> fail("Duplicate listing") }
        assertTrue(runCatching { app.prepare(startup) }.exceptionOrNull() is IOException)
        assertSame(seed, store.active)
        publish()
        assertNotNull(store.check())
        assertEquals(2, requests.count { it == INDEX })
    }

    @Test fun distinguishRateLimitsNetworkAndValidationFailuresWithoutExposingDetails() {
        val privateDetail = "private.example/path"
        val failures = listOf(
            AppQuota(1) to "上限", java.net.UnknownHostException(privateDetail) to "检查网络",
            java.net.SocketTimeoutException(privateDetail) to "检查网络",
            javax.net.ssl.SSLHandshakeException(privateDetail) to "安全连接",
            IllegalArgumentException(privateDetail) to "未通过校验",
            java.security.SignatureException(privateDetail) to "未通过校验",
            IOException(privateDetail) to "无法获取或验证"
        )
        for ((failure, hint) in failures) {
            val message = libraryFailureMessage(failure)
            assertTrue(message.contains(hint) && message.contains("仍可离线使用"))
            assertFalse(message.contains(privateDetail))
        }
        assertTrue(libraryFailureMessage(LibraryUpgradeRequired()).contains("升级完整应用"))
    }

    @Test fun disconnectedFirstUseAndCorruptionKeepSeed() {
        val store = client()
        val normal = store.active.select("ad100", false, Pairing.PUBLIC)
        val custom = store.active.select("ad100", false, "A17C")
        assertNotEquals(normal.sha256, custom.sha256)
        assertArrayEquals(image(1), normal.rawBytes)
        assertTrue(requests.isEmpty())
        rehearsal(custom)
        assertTrue(runCatching { store.check() }.isFailure)
        publish()
        files[asset] = files.getValue(asset).copyOf(10)
        assertTrue(runCatching { store.check() }.isFailure)
        assertSame(seed, client().active)
        assertNull(client().ready)
        assertFalse(temp.root.listFiles()!!.any { it.name.endsWith(".part") })
        publish()
        store.check()
        temp.root.resolve(sha(image(2)) + ".fw").writeText("truncated")
        assertTrue(runCatching { store.revalidate() }.isFailure)
        assertSame(seed, client().active)
    }

    @Test fun pairingOnlyUpdateReusesImageButChangesFutureCustomSelections() {
        val old = seed.select("ad100", false, "A17C")
        publish(pairingOnly = true)
        val store = client()
        store.check()
        store.publish(store.revalidate(), FlashSession())
        files.clear()
        val current = client().active
        assertEquals(version, current.catalog.version)
        assertFalse(temp.root.listFiles()!!.any { it.extension == "fw" })
        assertArrayEquals(seed.bytes("ad100"), current.bytes("ad100"))
        val custom = current.select("ad100", false, "A17C")
        assertNotEquals(old.sha256, custom.sha256)
        assertEquals(0x7C.toByte(), old.payload[512])
        assertEquals(0x7C.toByte(), custom.payload[514])
        rehearsal(custom)
    }

    @Test fun rejectDifferentEngineDomainHardwarePairingAndTraversal() {
        for (prepare in listOf<() -> Unit>({ publish(engine = 2) },
            { publish(domain = "LumaFlash app update v1\n") }, { publish(board = "Z02") },
            { publish(badPlan = true) }, { publish(extra = true) })) {
            prepare()
            val result = runCatching { client().check() }
            assertTrue(result.isFailure)
            assertSame(seed, client().active)
            assertNull(client().ready)
        }
        publish(engine = 2)
        requests.clear()
        assertTrue(runCatching { client().check() }.exceptionOrNull() is LibraryUpgradeRequired)
        assertFalse(asset in requests)
    }

    @Test fun activationWaitsForImportsPermissionsAndFlashesAndPreservesSelection() {
        publish()
        val first = client()
        val old = first.active.select("ad100", false, "A17C")
        first.check()
        assertSame(seed, first.active)
        files.clear()
        val store = client()
        val candidate = store.revalidate()
        val session = FlashSession()
        val dev = GodoxUsbDeviceInfo("mock", 0x0483, 0x572B, "G3", "G3", null)
        assertNotNull(session.beginScan(listOf(dev)))
        assertTrue(runCatching { store.publish(candidate, session) }.isFailure)
        session.beginScan(emptyList())
        session.beginImport()
        assertTrue(runCatching { store.publish(candidate, session) }.isFailure)
        session.finishImport(old)
        val job = requireNotNull(session.beginFlash(true, null, false))
        assertTrue(runCatching { store.publish(candidate, session) }.isFailure)
        assertSame(seed, client().active)
        job.onProgress("done")
        session.finish(job)
        store.publish(candidate, session)
        assertSame(old, session.firmware)
        assertNotEquals(old.sha256, client().active.select("ad100", false, "A17C").sha256)
        temp.root.resolve("active.json").writeText("corrupt")
        assertSame(seed, client().active)
    }

    @Test fun repairingTheSameSignedCandidateCanActivateImmediately() {
        publish()
        val original = client()
        original.check()
        original.publish(original.revalidate(), FlashSession())
        temp.root.resolve(sha(image(2)) + ".fw").writeText("power loss")
        val repaired = client()
        assertSame(seed, repaired.active)
        repaired.check()
        repaired.publish(repaired.revalidate(), FlashSession())
        assertEquals(version, repaired.active.catalog.version)
        assertArrayEquals(image(2), repaired.active.bytes("ad100"))
    }

    @Test fun slowDownloaderCannotReplaceNewerReadyCatalogAndOldDataIsPruned() {
        val slower = client()
        val first = version
        version = "26.12.28.2"
        publish(revision = 3)
        client().check()
        version = first
        publish()
        assertEquals("26.12.28.2", slower.check()!!.catalog.version)
        val store = client()
        assertEquals("26.12.28.2", store.ready!!.catalog.version)
        store.publish(store.revalidate(), FlashSession())
        temp.root.resolve("unrelated.fw").writeText("keep")
        for (n in 3..7) {
            version = "26.12.28.$n"
            publish(revision = n + 1)
            store.check()
            store.publish(store.revalidate(), FlashSession())
            store.prune()
        }
        assertEquals(2, temp.root.listFiles()!!.count { it.nameWithoutExtension.matches(libraryHash) && it.extension == "fw" })
        assertEquals(2, temp.root.listFiles()!!.count { it.nameWithoutExtension.matches(libraryHash) && it.extension == "json" })
        assertTrue(temp.root.resolve("unrelated.fw").isFile)
        temp.root.resolve("active.json").writeText("corrupt")
        assertEquals("26.12.28.6", client().active.catalog.version)
    }

    @Test fun newApkSeedSupersedesDistinctActiveAndReadyUpdatesOffline() {
        publish()
        val old = client()
        old.check()
        old.publish(old.revalidate(), FlashSession())
        version = "26.12.28.2"
        publish(revision = 3)
        old.check()
        val before = client()
        assertEquals("26.12.28.1", before.active.catalog.version)
        assertEquals(version, before.ready!!.catalog.version)

        val installed = embedded("26.12.28.3", 4)
        val upgraded = LibraryUpdates(temp.root, installed, key.public) { _, _ -> fail("Unexpected network") }
        assertSame(installed, upgraded.active)
        assertNull(upgraded.ready)
        assertArrayEquals(image(4), upgraded.active.bytes("ad100"))
        val digest = sha(image(4))
        verifySelections(upgraded.active, JSONObject().put(digest, digest))
    }

    @Test fun replaySignedDesktopDeltaAndAllOfflineSelections() {
        val path = System.getenv("LUMAFLASH_LIBRARY_TEST")
        assumeTrue("requires two reviewed public releases", path != null)
        val folder = File(requireNotNull(path))
        val spec = JSONObject(folder.resolve("base.json").readText())
        val embedded = FirmwareLibrary.open(temp.root, spec) { folder.resolve("base.zip").inputStream() }
        val release = folder.resolve("release")
        val envelope = JSONObject(release.resolve(manifest).readText())
        val decoder = Base64.getDecoder()
        val signer = KeyFactory.getInstance("RSA").generatePublic(X509EncodedKeySpec(decoder.decode(envelope.getString("key"))))
        val version = JSONObject(String(decoder.decode(envelope.getString("signed")))).getString("version")
        val store = LibraryUpdates(temp.root, embedded, signer) { uri, consume ->
            if (uri.toString() == INDEX) index(version).inputStream().use(consume)
            else release.resolve(uri.path.substringAfterLast('/')).inputStream().use(consume)
        }
        store.check()
        store.publish(store.revalidate(), FlashSession())
        val offline = LibraryUpdates(temp.root, embedded, signer) { _, _ -> fail("Unexpected network") }.active
        assertEquals(version, offline.catalog.version)
        assertEquals(embedded.catalog.images.keys, offline.catalog.images.keys)
        verifySelections(offline, folder)
        val changes = offline.catalog.images.count { (id, row) -> row.digest != embedded.catalog.images.getValue(id).digest }
        assertEquals(changes, temp.root.listFiles()!!.count { it.name.endsWith(".fw") })
        println("Replayed ${offline.catalog.images.size} offline images, $changes changed")

        // CI installs the current APK's complete seed over this verified, older cache.
        val pin = folder.resolve("installed.json")
        if (pin.isFile) {
            val installed = FirmwareLibrary.open(temp.root, JSONObject(pin.readText())) {
                folder.resolve("installed.zip").inputStream()
            }
            val upgraded = LibraryUpdates(temp.root, installed, signer) { _, _ -> fail("Unexpected network") }
            assertSame(installed, upgraded.active)
            assertNull(upgraded.ready)
            assertEquals(1, temp.root.listFiles()!!.count { it.extension == "zip" })
            val catalog = installed.catalog
            if (catalog.images.keys != offline.catalog.images.keys) {
                assertThrows(LibraryUpgradeRequired::class.java) {
                    LibraryCatalog(catalog.version, catalog.digest, catalog.raw, OnlineFirmware(temp.root), offline.catalog)
                }
            }
            verifySelections(upgraded.active, folder)
            println("Verified ${catalog.images.size} bundled images after application update")
        }
    }

    private fun verifySelections(offline: FirmwareLibrary, folder: File) {
        // Match the desktop's D789 output even for an immutable older archive.
        val expected = JSONObject(folder.resolve(offline.catalog.digest + ".defaults.json").readText())
        verifySelections(offline, expected)
    }

    private fun verifySelections(offline: FirmwareLibrary, expected: JSONObject) {
        assertEquals(offline.catalog.images.size, expected.length())
        val advertised = JSONObject(offline.catalog.raw.decodeToString()).optJSONObject(V100Edition.FIELD)
        assertEquals(advertised != null, offline.catalog.single != null)
        offline.catalog.single?.let { single ->
            val normal = offline.select(single.target.id, false, Pairing.PUBLIC)
            val custom = offline.select(single.target.id, false, "2867")
            assertTrue(normal.v100Single && custom.v100Single)
            assertEquals(requireNotNull(advertised).getString("sha256"), normal.sha256)
            assertEquals(single.plan.getString("test_sha256"), custom.sha256)
            assertEquals(single.target, custom.target)
            rehearsal(normal)
            rehearsal(custom)
            println("Verified the offline V100 single-contact edition and custom pairing")
        }
        for (image in offline.catalog.images.values) {
            val entry = image.entry
            val normal = offline.select(entry.target.id, entry.target.panel, Pairing.PUBLIC)
            val custom = offline.select(entry.target.id, entry.target.panel, "2867")
            assertEquals(expected.getString(entry.digest), normal.sha256)
            assertEquals(entry.digest, offline.select(entry.target.id, entry.target.panel, entry.sourcePairing).sha256)
            assertEquals(entry.pairingPlan!!.getString("test_sha256"), custom.sha256)
            assertEquals(entry.target, custom.target)
            rehearsal(custom)
        }
    }
}
