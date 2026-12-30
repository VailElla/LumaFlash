package io.github.vailella.lumaflash.flasher

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import java.io.File
import java.nio.file.Files
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.MessageDigest
import java.util.zip.CRC32
import io.github.vailella.lumaflash.V100Replay

class FullFirmwareTest {
    @Test fun changingPairingDropsTheImageAndPendingWrite() {
        val session = FlashSession()
        val device = GodoxUsbDeviceInfo("mock", 0x0483, 0x572B, "G3", "G3", null)
        val ticket = requireNotNull(session.beginScan(listOf(device)))
        assertTrue(session.resolve(ticket, device, device.identity, true))
        assertFalse(session.invalidatePairing())
        session.beginImport()
        session.finishImport(FirmwareProbe.inspect(makeValidArmBin(2048), "AD200.bin"))
        session.confirm(true)
        assertNotNull(session.reviewWrite(true))
        assertTrue(session.invalidatePairing())
        assertFalse(session.confirmed)
        assertNull(session.firmware)
        assertNull(session.reviewWrite(true))
        assertNull(session.beginFlash(false, device.identity, true))
    }

    @Test fun recommendationsRespectReportedHardwareAndMount() {
        fun entry(id: String, mount: String, board: String, v2: Boolean) = OnlineFirmware.Entry(
            ReleaseTarget("demo", id, "X2T-$mount", "V1.4", "G3", mount, true),
            "X2T-${mount}_V1.4.bin", 2048, "a".repeat(64), java.net.URI(DEFAULT_SOURCE), false,
            family = "X2T", board = board, container = v2)
        val entries = listOf(entry("x2tc", "C", "Z02", true), entry("x2tc_z01", "C", "Z01", false),
            entry("x2ts", "S", "Z01", false), entry("x2ts_v1", "S", "无 Z01", false))
        val g3 = GodoxUsbDeviceInfo("mock", 0x0483, 0x572B, "G3", "G3", null, true, "X2T-C")
        assertEquals(setOf("x2tc", "x2ts"), recommendedBoards(entries, null))
        assertEquals(setOf("x2tc"), recommendedBoards(entries, g3))
        assertTrue(recommendedBoards(entries, g3.copy(g3DeviceId = "X2T-N")).isEmpty())
        assertEquals(setOf("x2tc_z01", "x2ts"), recommendedBoards(entries, g3.copy(g3V2 = false, g3DeviceId = "")))
    }

    @Test fun v1midRequiresTheExactMountEvenAtTheSameVersion() {
        val mounts = listOf("C", "N", "S", "F", "O")
        val entries = mounts.map { mount ->
            val id = "v1mid" + mount.lowercase()
            val version = if (mount == "N") "V1.01" else "V1.00"
            assertNotNull(id, standardBuild(id))
            OnlineFirmware.Entry(
                ReleaseTarget("demo", id, "V1mid $mount", version, "G3", mount, true),
                "V1mid${mount}_$version.bin", 2048, "a".repeat(64), java.net.URI(DEFAULT_SOURCE), false,
                family = "V1mid", board = "", container = true)
        }
        for (mount in mounts) {
            val device = GodoxUsbDeviceInfo("mock", 0x0483, 0x572B, "G3", "G3", null, true, "V1mid$mount")
            assertEquals(listOf(mount), entries.filter { it.compatibleWith(device) }.map { it.target.mount })
        }
    }

    @Test fun validateKey() {
        assertEquals("D789", Pairing.validate("d789"))
        assertEquals("A17C", Pairing.validate("a17c"))
        for (bad in listOf("", "12345", "00FF!", "0000", "FFFF", "AAAA", "C368")) {
            assertTrue(runCatching { Pairing.validate(bad) }.isFailure)
        }
    }

    @Test fun panelPairingUsesThePrePanelChecksum() {
        val template = makeValidArmBin(2048)
        fun image(key: String) = template.copyOf().also { bytes ->
            val buf = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
            buf.putShort(64, key.toInt(16).toShort())
            buf.putInt(2044, CRC32().apply { update(bytes, 0, 1024) }.value.toInt())
            val profile = MessageDigest.getInstance("SHA-256")
                .digest("LumaFlash-mode-link-v1:$key".toByteArray()).copyOf(16)
            // ARM code may reclaim space inside the prefix. G1 uses a later load table.
            profile.copyInto(bytes, 800)
            profile.forEachIndexed { i, value ->
                val b = value.toInt() and 255
                buf.putShort(1600 + 4 * i, (0xe030 or ((b / 16) shl 8) or (b % 16)).toShort())
                buf.putShort(1602 + 4 * i, 0x933d.toShort())
            }
        }
        val fw = FirmwareProbe.inspect(image("D789"), "panel.bin")
        val plan = JSONObject("""{"sites":[[64,"sync"],[800,"link"],[1600,"avr_link"]],"crc":[2044,1024]}""")
            .put("source", fw.sha256).put("test_sha256", FirmwareProbe.sha256Hex(image("2867")))
        assertArrayEquals(image("A17C"), Pairing.apply(fw, plan, "a17c").rawBytes)
        plan.getJSONArray("crc").put(0, 1620)
        assertThrows(IllegalArgumentException::class.java) { Pairing.apply(fw, plan, "A17C") }
    }

    @Test fun releaseReplay() {
        val path = System.getenv("LUMAFLASH_FULL_TREE") ?: return
        val root = File(path)
        val data = root.resolve("manifest.json").readBytes()
        val doc = JSONObject(String(data))
        val rows = doc.getJSONArray("targets")
        val archiveUrl = rows.getJSONObject(0).getString("url")
        val unified = archiveUrl.endsWith(".zip")
        val source = if (unified) archiveUrl.substringBeforeLast('/') + "/" + FULL_RELEASE_MANIFEST else DEFAULT_SOURCE
        val byUrl = mutableMapOf<String, File>()
        val byDigest = mutableMapOf<String, File>()
        val legacyFile = File(requireNotNull(System.getenv("LUMAFLASH_LEGACY_MANIFEST")))
        val legacyDoc = JSONObject(legacyFile.readText())
        val expected = legacyDoc
            .getJSONArray("targets").let { a -> (0 until a.length()).map { a.getJSONObject(it) }.associateBy { it.getString("id") } }
        val single = V100Edition.parse(doc)
        val options = expected.toMutableMap()
        if (single != null) {
            val item = legacyDoc.getJSONObject(V100Edition.FIELD)
            assertEquals(item.toString(), doc.getJSONObject(V100Edition.FIELD).toString())
            options[single.target.id] = item
            byDigest[single.patch.resultDigest] = root.resolve(single.path)
        }
        repeat(rows.length()) { i ->
            val row = rows.getJSONObject(i)
            for (img in listOfNotNull(row, row.optJSONObject("linked"))) {
                val file = root.resolve(img.getString("path"))
                byDigest[img.getString("sha256")] = file
                if (unified) assertEquals(archiveUrl, img.getString("url"))
                else byUrl[img.getString("url")] = file
            }
        }
        val cache = Files.createTempDirectory("full-reader").toFile()
        try {
            if (unified) {
                assertEquals(doc.getString("version"), unifiedAssetVersion(source, FULL_RELEASE_MANIFEST))
                byUrl[archiveUrl] = root.resolveSibling("assets").resolve(archiveUrl.substringAfterLast('/'))
            }
            val reader = OnlineFirmware(cache) { url, read ->
                if (url.toString() == source) data.inputStream().use(read)
                else byUrl.getValue(url.toString()).inputStream().use(read)
            }
            val entries = reader.catalog(source).entries
            val actual = entries.map { it.target.id }
            assertEquals(options.size, actual.size)
            assertEquals(options.keys, actual.toSet())
            assertEquals(setOf("v1midc", "v1midn", "v1mids", "v1midf", "v1mido"),
                actual.filter { it.startsWith("v1mid") }.toSet())
            actual.filter { it != single?.target?.id }.forEach { assertNotNull(it, standardBuild(it)) }
            assertEquals(if (unified) 0 else 5, entries.count { it.linked != null })
            if (unified) {
                val version = doc.getString("version")
                if (single != null) checkV100Sources(root, data, single, byUrl.getValue(archiveUrl),
                    legacyFile, version, cache)
                val seed = File("build/verified-library")
                val pin = seed.resolve("firmware_library.json")
                if (pin.isFile) {
                    val spec = JSONObject(pin.readText())
                    val base = FirmwareLibrary.open(cache, spec) {
                        seed.resolve("LumaFlash-Firmware-${spec.getString("version")}.zip").inputStream()
                    }
                    val next = LibraryCatalog(version, FirmwareProbe.sha256Hex(data), data, reader, base.catalog)
                    assertEquals(expected.keys, next.images.keys)
                }
            }
            for (entry in entries) {
                for (linked in if (entry.linked != null) listOf(false, true) else listOf(false)) {
                    val normal = reader.load(entry, panel = linked)
                    checkUsbMetadata(normal)
                    val model = entry.target.id
                    if (normal.g3IsV2Container) {
                        val reported = FirmwareProbe.extractModelStem(normal.g3ContainerName)
                        assertTrue(model, FirmwareProbe.g3DeviceIdMatchesFirmware(reported, normal))
                    }
                    assertEquals(linked, normal.target!!.panel)
                    assertArrayEquals(byDigest.getValue(normal.sha256).readBytes(), normal.rawBytes)
                    val legacy = options.getValue(model).let { if (linked) it.getJSONObject("lumasync") else it }
                    val result = reader.load(entry, panel = linked, pairingKey = "A17C")
                    assertTrue(result.valid && result.checksumVerified)
                    assertEquals(model, legacy.getString("sha256"), normal.sha256)
                    assertNotEquals(normal.sha256, result.sha256)
                    assertEquals(normal.sha256, reader.load(entry, panel = linked).sha256)
                }
            }
        } finally {
            cache.deleteRecursively()
        }
    }

    private fun checkV100Sources(root: File, data: ByteArray, single: V100Edition, full: File,
                                legacy: File, version: String, cache: File) {
        val bytes = root.resolve(single.path).readBytes()
        System.getenv("LUMAFLASH_V100_IMAGE")?.let { assertArrayEquals(File(it).readBytes(), bytes) }
        val id = single.target.id
        val spec = JSONObject().put("version", version).put("manifest", FirmwareProbe.sha256Hex(data))
            .put("size", full.length().toInt()).put("sha256", FirmwareProbe.sha256Hex(full.readBytes()))
        val library = FirmwareLibrary.open(cache.resolve("library"), spec) { full.inputStream() }
        assertArrayEquals(bytes, library.select(id, false, Pairing.PUBLIC).rawBytes)
        assertTrue(library.select(id, false, "A17C").v100Single)
        assertFalse(id in library.catalog.images)
        FirmwareArchive.open(full.inputStream(), cache).use {
            assertEquals(listOf(single.path), it.search("单触点"))
            val selected = it.inspect(single.path)
            assertEquals(id, selected.target?.id)
            assertTrue(selected.checksumVerified && selected.v100Single)
            assertArrayEquals(bytes, selected.rawBytes)
        }
        for ((field, value) in listOf("board" to "O", "extra" to true, "outputs" to JSONObject(), "url" to "https://example.org",
                                        "reference" to "0".repeat(64), "delta" to "AAAA")) {
            val changed = JSONObject(String(data))
            changed.getJSONObject(V100Edition.FIELD).put(field, value)
            assertTrue(field, runCatching { V100Edition.parse(changed) }.isFailure)
        }
        val changes = legacy.resolveSibling("LumaFlash-$version.zip")
        // A local patch and a user-selected restore file need not share a base.
        val reference = System.getenv("LUMAFLASH_V100_PATCH_INPUT")?.let { File(it).readBytes() }
        val restore = V100Replay.stock(V100Edition.REFERENCE)
        fun checkInput(request: LocalInputRequired) {
            assertEquals(id, request.target.id)
            assertTrue(runCatching { request.assemble(ByteArray(request.spec.baseSize)) }.isFailure)
            if (restore != null && FirmwareProbe.sha256Hex(restore) != request.spec.baseDigest) {
                assertTrue(runCatching { request.assemble(restore) }.isFailure)
            }
            reference?.let {
                val (result, info) = request.assemble(it)
                assertArrayEquals(bytes, result)
                assertTrue(info.v100Single && info.checksumVerified)
                assertEquals(id, info.target?.id)
            }
        }
        FirmwareArchive.open(changes.inputStream(), cache).use {
            assertEquals(listOf(single.path), it.search("单触点"))
            checkInput(assertThrows(LocalInputRequired::class.java) { it.inspect(single.path) })
        }
        val selection = ReleaseSelection("release-$version", version, setOf(FULL_RELEASE_MANIFEST, PATCH_RELEASE_MANIFEST))
        val sources = mapOf(selection.asset(FULL_RELEASE_MANIFEST) to root.resolve("manifest.json"),
            selection.asset(PATCH_RELEASE_MANIFEST) to legacy,
            selection.asset(PATCH_RELEASE_MANIFEST).substringBeforeLast('/') + "/" + changes.name to changes)
        val online = OnlineFirmware(cache.resolve("changes").apply { mkdirs() }) { url, read ->
            sources.getValue(url.toString()).inputStream().use(read)
        }
        val entry = online.unifiedCatalog(selection, patches = true).entries.single { it.target.id == id }
        checkInput(assertThrows(LocalInputRequired::class.java) { online.load(entry) })
        reference?.let {
            val selected = online.load(entry, it)
            assertArrayEquals(bytes, selected.rawBytes)
            assertArrayEquals(bytes, online.load(entry).rawBytes)
        }
    }

    private fun checkUsbMetadata(fw: FirmwareProbe.FirmwareInfo) {
        val target = requireNotNull(fw.target)
        val vid = requireNotNull(fw.expectedVid)
        val pid = requireNotNull(fw.expectedPid)
        val v2 = fw.g3IsV2Container
        val model = if (v2) FirmwareProbe.extractModelStem(fw.g3ContainerName) else ""
        assertEquals(fw.protocol, GodoxUsbCatalog.protocol(vid, pid))
        assertNull(GodoxUsbCatalog.protocol(0x0483, 0x672D))
        val old = GodoxUsbDeviceInfo("mock-1", vid, pid, fw.protocol, "Godox_IAP", null, v2, model)
        val marker = requireNotNull(InterruptedFlash.decode(InterruptedFlash(fw, old).encode()))
        for (label in listOf("Godox_IAP", "", "Neutral", "Other model")) {
            val device = old.copy(description = label)
            val session = FlashSession()
            session.beginImport()
            session.finishImport(fw)
            assertNull(session.beginScan(listOf(device, device.copy(deviceName="mock-2"))))
            val ticket = requireNotNull(session.beginScan(listOf(device)))
            assertTrue(session.resolve(ticket, device, device.identity, true))
            session.confirm(true)
            assertNotNull(target.id, session.reviewWrite(true))
            assertFalse(session.safety(false, true).conflict)
            assertTrue(session.detach(device.identity))
            assertNull(session.reviewWrite(true))
            assertFalse(session.resolve(ticket, device, device.identity, true))
            val replug = device.copy(deviceName = "mock-2", description = "")
            assertTrue(marker.matchesTransport(replug))
            val recovery = FlashSession(marker)
            recovery.beginImport()
            recovery.finishImport(fw)
            val second = requireNotNull(recovery.beginScan(listOf(replug)))
            assertTrue(recovery.resolve(second, replug, replug.identity, true))
            assertFalse(recovery.confirmed)
            recovery.confirm(true)
            assertNotNull(target.id, recovery.reviewWrite(true))
            assertFalse(recovery.safety(false,true).conflict)
            val wrong = replug.copy(vid=0x0483,pid=0x672D)
            val bad = requireNotNull(recovery.beginScan(listOf(wrong)))
            assertFalse(recovery.resolve(bad,wrong,wrong.identity,true))
            assertNull(recovery.reviewWrite(true))
            if (v2) {
                val missing = device.copy(g3DeviceId="")
                val empty = requireNotNull(session.beginScan(listOf(missing)))
                assertFalse(session.resolve(empty, missing, missing.identity, true))
            }
        }
    }
}
