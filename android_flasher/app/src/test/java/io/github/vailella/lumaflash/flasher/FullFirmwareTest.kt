package io.github.vailella.lumaflash.flasher

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import java.io.File
import java.nio.file.Files

class FullFirmwareTest {
    @Test fun validateKey() {
        assertEquals("D798", Pairing.validate("d798"))
        assertEquals("A17C", Pairing.validate("a17c"))
        for (bad in listOf("", "12345", "00FF!", "0000", "FFFF", "AAAA", "C368")) {
            assertTrue(runCatching { Pairing.validate(bad) }.isFailure)
        }
    }

    @Test fun releaseReplay() {
        val path = System.getenv("LUMAFLASH_FULL_TREE") ?: return
        val root = File(path)
        val data = root.resolve("manifest.json").readBytes()
        val rows = JSONObject(String(data)).getJSONArray("targets")
        val byUrl = mutableMapOf<String, File>()
        val expected = JSONObject(File(requireNotNull(System.getenv("LUMAFLASH_LEGACY_MANIFEST"))).readText())
            .getJSONArray("targets").let { a -> (0 until a.length()).map { a.getJSONObject(it) }.associateBy { it.getString("id") } }
        repeat(rows.length()) { i ->
            val row = rows.getJSONObject(i)
            for (img in listOfNotNull(row, row.optJSONObject("linked"))) {
                byUrl[img.getString("url")] = root.resolve(img.getString("path"))
            }
        }
        val cache = Files.createTempDirectory("full-reader").toFile()
        try {
            val reader = OnlineFirmware(cache) { url, read ->
                val bytes = if (url.toString() == DEFAULT_SOURCE) data else byUrl.getValue(url.toString()).readBytes()
                bytes.inputStream().use(read)
            }
            val entries = reader.catalog(DEFAULT_SOURCE).entries
            assertEquals(125, entries.size)
            assertEquals(5, entries.count { it.linked != null })
            for (entry in entries) {
                for (linked in if (entry.linked != null) listOf(false, true) else listOf(false)) {
                    val normal = reader.load(entry, panel = linked)
                    val model = entry.target.id
                    assertEquals(linked, normal.target!!.panel)
                    assertArrayEquals(byUrl.getValue((if (linked) entry.linked!! else entry).url.toString()).readBytes(),
                        normal.rawBytes)
                    val legacy = expected.getValue(model).let { if (linked) it.getJSONObject("lumasync") else it }
                    val result = reader.load(entry, panel = linked, pairingKey = "6B21")
                    assertTrue(result.valid && result.checksumVerified)
                    assertEquals(model, legacy.getString("sha256"), result.sha256)
                    assertNotEquals(normal.sha256, result.sha256)
                    assertEquals(normal.sha256, reader.load(entry, panel = linked).sha256)
                }
            }
        } finally {
            cache.deleteRecursively()
        }
    }
}
