package io.github.vailella.lumaflash.flasher

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.file.Files
import java.security.MessageDigest
import java.util.Base64
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

class LocalPatchTest {
    private val source = "https://example.org/releases/manifest.json"
    private val image = makeValidArmBin(2048)
    private val base = image.copyOf().apply { this[655] = (this[655].toInt() xor 37).toByte() }
    private fun sha(bytes: ByteArray) = FirmwareProbe.sha256Hex(bytes)
    private fun bytes(bytes: ByteArray) = MessageDigest.getInstance("SHA-256").digest(bytes)
    private fun change(offset: Int = 655, length: Int = 1, value: Int = 37): ByteArray =
        ByteBuffer.allocate(85).order(ByteOrder.LITTLE_ENDIAN).apply {
            put("LFP1".toByteArray())
            putInt(base.size)
            putInt(image.size)
            put(bytes(base))
            put(bytes(image))
            putInt(offset)
            putInt(length)
            put(value.toByte())
        }.array()

    private fun document(data: ByteArray): JSONObject {
        val spec = JSONObject().put("filename", "ad200.lfp").put("sha256", sha(data))
            .put("size", data.size).put("format", "LFP1").put("base_name", "AD200 Pro.bin")
            .put("base_kind", "device").put("base_sha256", sha(base)).put("base_size", base.size)
        val row = JSONObject().put("filename", "AD200Pro.bin").put("model", "AD200 Pro")
            .put("id", "ad200").put("generation", "G3").put("size", image.size)
            .put("sha256", sha(image)).put("input_sha256", sha(base)).put("patch", spec)
        return JSONObject().put("version", "demo").put("schema", 1).put("distribution", PATCH_DISTRIBUTION)
            .put("count", 1).put("targets", JSONArray().put(row))
    }

    private fun zip(data: ByteArray, extra: Boolean = false, doc: JSONObject = document(data)): ByteArray {
        val raw = doc.toString().toByteArray()
        val filename = doc.getJSONArray("targets").getJSONObject(0).getJSONObject("patch").getString("filename")
        val sums = (sha(raw) + "  manifest.json\n" + sha(data) + "  patches/$filename\n").toByteArray()
        val buffer = ByteArrayOutputStream()
        ZipOutputStream(buffer).use { zip ->
            fun add(name: String, content: ByteArray) {
                zip.putNextEntry(ZipEntry(name))
                zip.write(content)
                zip.closeEntry()
            }
            add("patches/$filename", data)
            add("manifest.json", raw)
            add("SHA256SUMS", sums)
            if (extra) add("firmware/unexpected.bin", image)
        }
        return buffer.toByteArray()
    }

    private val linked = base.copyOf().apply { this[655] = (this[655].toInt() xor 73).toByte() }
    // Build synthetic headers that describe each registered input without copying any device file.
    // The dummy output bytes also let us exercise the normal and trial cache paths independently.
    private fun panelImage(id: String, trial: Boolean) =
        (if (trial) linked else image).copyOf(x3ProSources.getValue(id).size)

    private fun panelChange(id: String, trial: Boolean): ByteArray {
        val entry = x3ProSources.getValue(id)
        val data = change(value = if (trial) 73 else 37)
        ByteBuffer.wrap(data).order(ByteOrder.LITTLE_ENDIAN).apply {
            position(4)
            putInt(entry.size)
            putInt(entry.size)
            put(entry.digest.chunked(2).map { it.toInt(16).toByte() }.toByteArray())
            put(bytes(panelImage(id, trial)))
        }
        return data
    }

    private fun panelDocument(id: String = "x3pros"): JSONObject {
        val entry = x3ProSources.getValue(id)
        val data = panelChange(id, true)
        val doc = document(panelChange(id, false))
        val row = doc.getJSONArray("targets").getJSONObject(0)
        row.put("id", id).put("mount", entry.mount).put("model", entry.model)
            .put("input_version", entry.version).put("filename", "$id.bin")
            .put("catalog_matched", true).put("source", entry.filename)
            .put("size", entry.size).put("input_sha256", entry.digest)
            .put("sha256", sha(panelImage(id, false)))
        row.getJSONObject("patch").put("filename", "$id.lfp").put("base_name", entry.filename)
            .put("base_size", entry.size).put("base_sha256", entry.digest)
        row.put("lumasync", JSONObject().put("format", "LFP1").put("sha256", sha(panelImage(id, true)))
            .put("patch_sha256", sha(data)).put("data", Base64.getEncoder().encodeToString(data)))
        return doc
    }

    @Test fun historicalPanelLabelsBindExactMountAndVersion() {
        for ((id, entry) in x3ProSources) {
            val row = panelDocument(id).getJSONArray("targets").getJSONObject(0)
            val label = "X3pro_${entry.mount}_${entry.version.lowercase()}_app.bin"
            val patch = row.getJSONObject("patch")
            patch.put("base_name", label)
            assertThrows(IllegalArgumentException::class.java) { LocalPatch.parse(row) }
            row.put("source", label)
            assertEquals(label, LocalPatch.parse(row).baseName)
            for (wrong in listOf(label.uppercase(), label.replace("_v", "_v0"),
                                 label.replace("_${entry.mount}_", "_Z_"))) {
                row.put("source", wrong)
                patch.put("base_name", wrong)
                assertThrows(IllegalArgumentException::class.java) { LocalPatch.parse(row) }
            }
        }
    }

    @Test fun allPanelMountsKeepTheOrdinaryImageAndRequireAnExplicitChoice() {
        assertEquals(5, x3ProSources.size)
        for ((id, entry) in x3ProSources) {
            val blob = zip(panelChange(id, false), doc = panelDocument(id))
            FirmwareArchive.open(blob.inputStream()).use { archive ->
                val member = archive.search(entry.model).single()
                assertTrue(archive.hasPanel(member))
                for (trial in listOf(false, true)) {
                    val request = assertThrows(LocalInputRequired::class.java) { archive.inspect(member, panel = trial) }
                    assertEquals(trial, request.target.panel)
                    assertEquals(entry.digest, request.spec.baseDigest)
                    assertEquals(sha(panelImage(id, trial)), request.spec.resultDigest)
                    assertEquals(trial, request.target.choiceLabel().contains("LumaSync 联动"))
                    assertThrows(IllegalArgumentException::class.java) { request.assemble(base) }
                    assertThrows(IllegalArgumentException::class.java) { request.assemble(ByteArray(entry.size)) }
                }
            }
        }
    }

    @Test fun relabelledSMountRejectedByBothArchiveAndOnlineReader() {
        val data = panelChange("x3pros", false)
        for (id in x3ProSources.keys - "x3pros") {
            val doc = panelDocument(id)
            val row = doc.getJSONArray("targets").getJSONObject(0)
            val actual = panelDocument().getJSONArray("targets").getJSONObject(0)
            // Recompute every archive checksum. The S file and its digest still belong to S.
            row.put("input_sha256", actual.getString("input_sha256")).put("lumasync", actual.getJSONObject("lumasync"))
            row.put("sha256", actual.getString("sha256")).put("size", actual.getInt("size"))
            val spec = row.getJSONObject("patch")
            for (field in listOf("base_size", "base_sha256", "sha256"))
                spec.put(field, actual.getJSONObject("patch").get(field))
            for (trial in listOf(true, false)) {
                if (!trial) row.remove("lumasync")
                val blob = zip(data, doc = doc)
                val error = assertThrows(IllegalArgumentException::class.java) {
                    FirmwareArchive.open(blob.inputStream()).close()
                }
                assertTrue(error.message.orEmpty().contains("X3 Pro"))
                val cache = Files.createTempDirectory("wrong-mount").toFile()
                try {
                    val client = OnlineFirmware(cache) { _, consume -> consume(doc.toString().byteInputStream()) }
                    assertThrows(IllegalArgumentException::class.java) { client.catalog(source) }
                    assertTrue(cache.listFiles().orEmpty().isEmpty())
                } finally {
                    cache.deleteRecursively()
                }
            }
        }
    }

    @Test fun onlinePanelCacheIsSeparateAndReopensOffline() {
        val cache = Files.createTempDirectory("panel-test").toFile()
        try {
            val id = "x3pros"
            val doc = panelDocument()
            val normal = panelImage(id, false)
            val trial = panelImage(id, true)
            val client = OnlineFirmware(cache) { url, consume ->
                if (url.toString() == source) consume(doc.toString().byteInputStream())
                else consume(zip(panelChange(id, false), doc = doc).inputStream())
            }
            val entry = client.catalog(source).entries.single()
            assertThrows(LocalInputRequired::class.java) { client.load(entry) }
            cache.resolve(sha(normal) + ".fw").writeBytes(normal)
            assertEquals(sha(normal), client.load(entry).sha256)
            assertThrows(LocalInputRequired::class.java) { client.load(entry, panel = true) }
            assertThrows(IllegalArgumentException::class.java) { client.load(entry, image, panel = true) }
            cache.resolve(sha(trial) + ".fw").writeBytes(trial)
            val offline = OnlineFirmware(cache) { _, _ -> error("offline") }
            val saved = offline.catalog(source).entries.single()
            val info = offline.load(saved, panel = true)
            assertEquals(sha(trial), info.sha256)
            assertTrue(info.target!!.panel && info.checksumVerified)
            assertEquals(sha(normal), offline.load(saved).sha256)
            cache.resolve(sha(trial) + ".fw").writeBytes(normal)
            assertThrows(LocalInputRequired::class.java) { offline.load(saved, panel = true) }
            doc.getJSONArray("targets").getJSONObject(0).remove("lumasync")
            val old = client.catalog(source).entries.single()
            assertNull(old.panel)
            assertThrows(IllegalArgumentException::class.java) { client.load(old, panel = true) }
        } finally {
            cache.deleteRecursively()
        }
    }

    @Test fun rejectsWrongPanelMountUnknownProfileAndAlteredContents() {
        for (mutate in listOf<(JSONObject) -> Unit>(
            { it.put("mount", "C") },
            { it.put("id", "ad200"); it.getJSONObject("patch").put("filename", "ad200.lfp") },
            { it.getJSONObject("lumasync").put("sha256", it.getString("sha256")) },
            { it.getJSONObject("lumasync").put("format", "unknown") },
            { it.getJSONObject("lumasync").put("data", "!") },
            { it.getJSONObject("lumasync").put("patch_sha256", "a".repeat(64)) },
            { it.getJSONObject("lumasync").put("url", "https://example.org/other") }
        )) {
            val doc = panelDocument()
            mutate(doc.getJSONArray("targets").getJSONObject(0))
            assertThrows(IllegalArgumentException::class.java) {
                FirmwareArchive.open(zip(panelChange("x3pros", false), doc = doc).inputStream()).close()
            }
        }
    }

    @Test fun mirrorCannotUseADifferentPairingForTheDefaultPatch() {
        val cache = Files.createTempDirectory("patch-pairing").toFile()
        try {
            val raw = document(change()).put("pairing", "A17C").toString().toByteArray()
            val client = OnlineFirmware(cache) { _, consume -> consume(raw.inputStream()) }
            assertThrows(IllegalArgumentException::class.java) { client.catalog(source) }
        } finally {
            cache.deleteRecursively()
        }
    }

    @Test fun cachedResultMustStillMatchTheSelectedPatchHeader() {
        val cache = Files.createTempDirectory("cached-patch").toFile()
        try {
            val data = change()
            val doc = document(data)
            val client = OnlineFirmware(cache) { url, read ->
                check(url.toString() == source)
                read(doc.toString().byteInputStream())
            }
            cache.resolve(sha(data) + ".lfp").writeBytes(data)
            for (result in listOf(image, linked)) cache.resolve(sha(result) + ".fw").writeBytes(result)
            assertArrayEquals(image, client.load(client.catalog(source).entries.single()).rawBytes)
            doc.getJSONArray("targets").getJSONObject(0).put("sha256", sha(linked))
            val wrong = client.catalog(source).entries.single()
            val error = assertThrows(IllegalArgumentException::class.java) { client.load(wrong) }
            assertTrue(error.message.orEmpty().contains("与目标不匹配"))
        } finally {
            cache.deleteRecursively()
        }
    }

    @Test fun downloadsChangesBeforeAskingForInputThenWorksOffline() {
        val cache = Files.createTempDirectory("patch-test").toFile()
        try {
            val data = change()
            var fetches = 0
            val client = OnlineFirmware(cache) { url, consume ->
                fetches++
                when (url.toString()) {
                    source -> consume(document(data).toString().byteInputStream())
                    "https://example.org/releases/LumaFlash-demo.zip" -> consume(zip(data).inputStream())
                    else -> error("unexpected URL")
                }
            }
            val entry = client.catalog(source).entries.single()
            val request = assertThrows(LocalInputRequired::class.java) { client.load(entry) }
            assertEquals(2, fetches)
            assertArrayEquals(data, cache.resolve(sha(data) + ".lfp").readBytes())
            assertEquals("AD200 Pro.bin", request.spec.baseName)
            assertThrows(IllegalArgumentException::class.java) { client.complete(request, image) }
            val verified = cache.resolve(sha(image) + ".fw")
            assertFalse(verified.exists())
            val offline = OnlineFirmware(cache) { _, _ -> error("offline") }
            assertTrue(offline.catalog(source).offline)
            assertTrue(offline.load(entry, base).checksumVerified)
            assertArrayEquals(image, verified.readBytes())
            assertTrue(offline.load(entry).valid)
            assertThrows(IllegalArgumentException::class.java) { offline.load(entry, image) }
            verified.writeBytes(ByteArray(image.size))
            assertThrows(LocalInputRequired::class.java) { offline.load(entry) }
            cache.resolve(sha(data) + ".lfp").writeBytes(ByteArray(data.size))
            assertTrue(client.load(entry, base).valid)
            assertEquals(3, fetches)
        } finally {
            cache.deleteRecursively()
        }
    }

    @Test fun localZipCanBeClosedBeforeTheUserChoosesAnInput() {
        val request = FirmwareArchive.open(zip(change()).inputStream()).use { archive ->
            assertEquals(listOf("patches/ad200.lfp"), archive.search("ad200 G3"))
            assertThrows(LocalInputRequired::class.java) { archive.inspect() }
        }
        val (result, fw) = request.assemble(base)
        assertTrue(fw.valid && fw.checksumVerified && fw.fromZip)
        assertArrayEquals(image, result)
        assertEquals("patches/ad200.lfp", fw.zipMember)
        assertThrows(IllegalArgumentException::class.java) {
            FirmwareArchive.open(zip(change(), extra = true).inputStream()).close()
        }
    }

    @Test fun invalidOffsetsLengthsMasksAndOutputAreRejected() {
        for (bad in listOf(change(-1), change(Int.MAX_VALUE), change(2048),
            change(length = 0), change(length = Int.MAX_VALUE), change(value = 0), change(value = 38))) {
            val row = document(bad).getJSONArray("targets").getJSONObject(0)
            val spec = LocalPatch.parse(row)
            assertThrows(IllegalArgumentException::class.java) { spec.apply(bad, base) }
        }
        val data = change()
        val row = document(data).getJSONArray("targets").getJSONObject(0)
        val spec = LocalPatch.parse(row)
        assertThrows(IllegalArgumentException::class.java) { spec.apply(change(value=1), base) }
        row.getJSONObject("patch").put("filename", "../unexpected.lfp")
        assertThrows(IllegalArgumentException::class.java) { LocalPatch.parse(row) }
    }

    @Test fun inputPromptCannotLeaveAnEarlierImageArmed() {
        val session = FlashSession()
        session.beginImport()
        session.finishImport(FirmwareProbe.inspect(image, "test.bin"))
        assertTrue(session.firmware?.valid == true)
        session.beginImport()
        assertNull(session.firmware)
        session.finishImport(null)
        assertNull(session.firmware)
        assertFalse(session.safety(true, true).allowed)
    }
}
