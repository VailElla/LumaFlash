package io.github.vailella.lumaflash.flasher

import org.junit.Assert.*
import org.junit.Test
import java.io.InputStream
import java.net.URI

class FirmwareReferenceTest {
    private val data = "registered input".toByteArray()
    private val original = FirmwareProbe.sha256Hex(data)
    private fun entry(id: String, board: String = "", input: String = original, verified: Boolean = true) =
        OnlineFirmware.Entry(
            ReleaseTarget("26.12.28.5", id, if (id == "it32r") "iT32R" else "AD200 Pro",
                if (id == "it32r") "V1.02 Test5" else "V1.60", "G3", "", verified),
            "$id.bin", 100, original, URI("https://example.invalid/$id.bin"), false,
            board = board, inputDigest = input
        )

    @Test fun onlyRegisteredInputMatchesAndRetainsCatalogProvenance() {
        val rows = listOf(entry("it32r", "Test5 增强底包"), entry("output_only", input = "a".repeat(64)),
            entry("unregistered", verified = false))
        val hints = data.inputStream().use { firmwareReferenceHints(it, rows) }
        assertEquals(1, hints.size)
        assertTrue(hints.single().contains("Test5 增强底包"))
        assertTrue(hints.single().contains("V1.02 Test5"))
        assertTrue(hints.single().contains("(it32r)"))
        val message = firmwareReferenceMessage(hints)
        assertTrue(message.contains("目录登记项"))
        assertTrue(message.contains("设备型号和版本仍需另行核对"))
        assertTrue(message.startsWith("匹配本机 LumaFlash 目录登记项："))
    }

    @Test fun noNameGuessOrImplicitChoiceWhenSeveralBoardsShareTheInput() {
        val rows = listOf(entry("ad200"), entry("ad200a"))
        val hints = data.inputStream().use { firmwareReferenceHints(it, rows) }
        assertTrue(hints[0].contains("(ad200)"))
        assertTrue(hints[1].contains("(ad200a)"))
        assertTrue(firmwareReferenceMessage(hints).contains("多个"))
        val mismatched = "AD200Pro_V1.60.bin".byteInputStream().use { firmwareReferenceHints(it, rows) }
        assertTrue(mismatched.isEmpty())
        assertTrue(firmwareReferenceMessage(mismatched).contains("设备售后确认版本"))
    }

    @Test fun streamAllowsExactMaximumAndReadsOnlyOneBytePastIt() {
        class Content(private val size: Int) : InputStream() {
            var consumed = 0
            override fun read() = error("expected bounded buffered reads")
            override fun read(target: ByteArray, offset: Int, length: Int): Int {
                if (consumed == size) return -1
                val count = minOf(size - consumed, length)
                target.fill(31, offset, offset + count)
                consumed += count
                return count
            }
        }

        val exact = Content(MAX_FIRMWARE_BYTES)
        assertEquals(emptyList<String>(), firmwareReferenceHints(exact, emptyList()))
        assertEquals(MAX_FIRMWARE_BYTES, exact.consumed)
        val oversized = Content(MAX_FIRMWARE_BYTES * 2)
        assertThrows(FirmwareReferenceError::class.java) { firmwareReferenceHints(oversized, emptyList()) }
        assertEquals(MAX_FIRMWARE_BYTES + 1, oversized.consumed)
        assertThrows(FirmwareReferenceError::class.java) { firmwareReferenceHints(Content(0), emptyList()) }
    }
}
