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
    private fun panelDocument(id: String = "x3pros", mount: String = "S"): JSONObject {
        val data = change(value = 73).apply { bytes(linked).copyInto(this, 44) }
        val doc = document(change())
        val row = doc.getJSONArray("targets").getJSONObject(0)
        row.put("id", id).put("mount", mount).put("model", "X3 Pro $mount")
            .put("input_version", "V1.11").put("filename", "$id.bin")
        row.getJSONObject("patch").put("filename", "$id.lfp").put("base_name", "input.bin")
        row.put("lumasync", JSONObject().put("format", "LFP1").put("sha256", sha(linked))
            .put("patch_sha256", sha(data)).put("data", Base64.getEncoder().encodeToString(data)))
        return doc
    }

    @Test fun allPanelMountsKeepTheOrdinaryImageAndRequireAnExplicitChoice() {
        for ((id, mount) in mapOf("x3pro" to "C", "x3pros" to "S", "x3pron" to "N",
            "x3prof" to "F", "x3proo" to "O")) {
            val blob = zip(change(), doc = panelDocument(id, mount))
            val request = FirmwareArchive.open(blob.inputStream()).use { archive ->
                val member = archive.search("X3 Pro $mount").single()
                assertTrue(archive.hasPanel(member))
                val standard = assertThrows(LocalInputRequired::class.java) { archive.inspect(member) }
                assertFalse(standard.target.panel)
                assertArrayEquals(image, standard.assemble(base).first)
                assertThrows(LocalInputRequired::class.java) { archive.inspect(member, panel = true) }
            }
            val (bytes, info) = request.assemble(base)
            assertArrayEquals(linked, bytes)
            assertTrue(info.valid && info.fromZip && info.checksumVerified)
            assertTrue(info.target!!.choiceLabel().contains("LumaSync 联动试用版"))
            assertThrows(IllegalArgumentException::class.java) { request.assemble(image) }
        }
    }

    @Test fun onlinePanelCacheIsSeparateAndReopensOffline() {
        val cache = Files.createTempDirectory("panel-test").toFile()
        try {
            val doc = panelDocument()
            val client = OnlineFirmware(cache) { url, consume ->
                if (url.toString() == source) consume(doc.toString().byteInputStream())
                else consume(zip(change(), doc = doc).inputStream())
            }
            val entry = client.catalog(source).entries.single()
            assertEquals(sha(image), client.load(entry, base).sha256)
            assertThrows(LocalInputRequired::class.java) { client.load(entry, panel = true) }
            assertThrows(IllegalArgumentException::class.java) { client.load(entry, image, panel = true) }
            assertEquals(sha(linked), client.load(entry, base, panel = true).sha256)
            val offline = OnlineFirmware(cache) { _, _ -> error("offline") }
            val saved = offline.catalog(source).entries.single()
            val info = offline.load(saved, panel = true)
            assertEquals(sha(linked), info.sha256)
            assertTrue(info.target!!.panel && info.checksumVerified)
            assertEquals(sha(image), offline.load(saved).sha256)
            cache.resolve(sha(linked) + ".fw").writeBytes(image)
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
            { it.getJSONObject("lumasync").put("sha256", sha(image)) },
            { it.getJSONObject("lumasync").put("format", "unknown") },
            { it.getJSONObject("lumasync").put("data", "!") },
            { it.getJSONObject("lumasync").put("patch_sha256", "a".repeat(64)) },
            { it.getJSONObject("lumasync").put("url", "https://example.org/other") }
        )) {
            val doc = panelDocument()
            mutate(doc.getJSONArray("targets").getJSONObject(0))
            assertThrows(IllegalArgumentException::class.java) {
                FirmwareArchive.open(zip(change(), doc = doc).inputStream()).close()
            }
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
