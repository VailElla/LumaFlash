package io.github.vailella.lumaflash.flasher

import org.junit.Assert.*
import org.junit.Test
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.nio.file.Files
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

class OnlineFirmwareTest {
    @Test fun mirrorBundleSingleFileOfflineAndCorruptCache() {
        val dir = Files.createTempDirectory("online").toFile()
        try {
            val data = makeValidArmBin(2048)
            val sha = FirmwareProbe.sha256Hex(data)
            val manifest = """{"schema":1,"version":"demo","count":2,"targets":[
                {"id":"x2t","model":"X2T","generation":"G3","filename":"X2T.bin","size":2048,"sha256":"$sha"},
                {"id":"ad200","model":"AD200 Pro","generation":"G3","filename":"AD200.bin","size":2048,
                 "sha256":"$sha","url":"files/AD200.bin"}]}"""
            val zip = ByteArrayOutputStream()
            ZipOutputStream(zip).use {
                it.putNextEntry(ZipEntry("firmware/X2T.bin"))
                it.write(data)
            }
            val source = "https://mirror.example/fw/manifest.json"
            var online = true
            var corrupt = false
            val client = OnlineFirmware(dir) { url, consume ->
                check(online)
                val bytes = when (url.toString()) {
                    source -> manifest.toByteArray()
                    "https://mirror.example/fw/LumaFlash-demo.zip" -> zip.toByteArray()
                    "https://mirror.example/fw/files/AD200.bin" -> if (corrupt) ByteArray(2048) else data
                    else -> error("unexpected URL")
                }
                consume(bytes.inputStream())
            }
            val entries = client.catalog(source).entries
            assertTrue(client.load(entries.first()).checksumVerified)
            online = false
            assertTrue(client.catalog(source).offline)
            assertEquals(sha, client.load(entries.first()).sha256)
            val wrong = entries.first().copy(pairingPlan = JSONObject().put("source", "c".repeat(64)))
            assertThrows(IllegalArgumentException::class.java) { client.load(wrong) }
            val current = entries.first().copy(pairingPlan = JSONObject().put("source", sha))
            for (other in listOf(current.copy(target = current.target.copy(id = "x2tc", mount = "C")),
                    current.copy(board = "Z01"), current.copy(inputDigest = "1".repeat(64)))) {
                assertThrows(IllegalStateException::class.java) { client.load(other) }
            }
            assertEquals(sha, client.load(current).sha256)
            dir.listFiles()!!.single { it.extension == "fw" }.writeBytes(ByteArray(2048))
            online = true
            corrupt = true
            assertThrows(IllegalArgumentException::class.java) { client.load(entries.last()) }
            corrupt = false
            assertTrue(client.load(entries.last()).valid)
            assertThrows(IllegalArgumentException::class.java) { client.catalog("http://example.org") }
        } finally {
            dir.deleteRecursively()
        }
    }
}
