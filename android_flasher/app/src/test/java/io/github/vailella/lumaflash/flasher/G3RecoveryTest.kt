package io.github.vailella.lumaflash.flasher

import org.junit.Assert.*
import org.junit.Test

class G3RecoveryTest {
    private val raw = FirmwareProbe.inspect(makeValidArmBin(2500), "iT32_V1.18.bin")
    private val v2 = FirmwareProbe.inspect(FirmwareProbe.packG3V2Container(raw.payload, raw.filename), raw.filename)

    private class FakeHid(var id: ByteArray? = "iT32".toByteArray()) : HidTransport {
        val inbox = ArrayDeque<ByteArray>()
        val commands = mutableListOf<Int>()
        val blockNumbers = mutableListOf<Int>()
        var fragments = 0
        var remaining = 0
        var corruptProbe = false
        var disconnectAtAck = false
        var onFragment: (Int) -> Unit = {}

        override fun writeReport(report65: ByteArray) {
            assertEquals(65, report65.size)
            if (remaining > 0) {
                onFragment(++fragments)
                if (--remaining == 0) {
                    inbox.addLast(G3Flasher.buildFrame(if (id == null) 5 else 9))
                }
                return
            }
            if (report65.all { it == 0.toByte() }) return
            val (cmd, payload) = requireNotNull(G3Flasher.parseResponse(report65))
            commands.add(cmd)
            when (cmd) {
                G3Flasher.CMD_PROBE -> id?.let {
                    val response = G3Flasher.buildFrame(G3Flasher.RESP_PROBE_V2, it)
                    if (corruptProbe) response[64]++
                    inbox.addLast(response)
                }
                G3Flasher.CMD_PREPARE -> {
                    inbox.addLast(G3Flasher.buildFrame(G3Flasher.RESP_PROBE_V2))
                    inbox.addLast(G3Flasher.buildFrame(1))
                }
                G3Flasher.CMD_START -> inbox.addLast(G3Flasher.buildFrame(3))
                G3Flasher.CMD_BLOCK_LEGACY, G3Flasher.CMD_BLOCK_V2 -> {
                    blockNumbers.add(payload[if (cmd == G3Flasher.CMD_BLOCK_V2) 3 else 0].toInt() and 255)
                    remaining = 16
                }
                else -> fail("Unexpected command $cmd")
            }
        }

        override fun readReport(timeoutMs: Int): ByteArray {
            if (disconnectAtAck && fragments == 16) throw UsbDisconnected()
            if (inbox.isNotEmpty()) return inbox.removeFirst()
            if (timeoutMs > 10) Thread.sleep(minOf(timeoutMs, 10).toLong())
            return ByteArray(0)
        }

        override fun close() {}
    }

    @Test fun aPreviousMatchingA1CannotHideAReplacementDevice() {
        val tx = FakeHid()
        assertEquals(true to "iT32", G3Flasher.probeDevice(tx))
        assertEquals(1, tx.inbox.size)
        tx.id = "iT32R".toByteArray()
        val error = assertThrows(G3ProtocolError::class.java) {
            G3Flasher(tx).flash(v2, true, "iT32")
        }
        assertTrue(error.message!!.contains("设备已更换"))
        assertEquals(List(4) { G3Flasher.CMD_PROBE }, tx.commands)
    }

    @Test fun refuseToSendAProbeWhenOldInputCannotBeDrained() {
        val tx = FakeHid()
        repeat(16) { tx.inbox.addLast(G3Flasher.buildFrame(G3Flasher.RESP_PROBE_V2, "iT32".toByteArray())) }
        assertThrows(TransportError::class.java) { G3Flasher.probeDevice(tx) }
        assertTrue(tx.commands.isEmpty())
    }

    @Test fun v2NeedsAFreshReadableIdAndCannotUseThePreviousValue() {
        for (invalid in listOf(
            byteArrayOf(), "iT32".toByteArray() + (-1).toByte(), "iT\u000132".toByteArray(),
            "----".toByteArray(), "\u202EiT32".toByteArray()
        )) {
            val tx = FakeHid(invalid)
            assertEquals(true to "", G3Flasher.probeDevice(tx))
            val error = assertThrows(G3ProtocolError::class.java) {
                G3Flasher(tx).flash(v2, true, "iT32", force = true)
            }
            assertTrue(error.message!!.contains("型号 ID"))
            assertFalse(tx.commands.contains(G3Flasher.CMD_PREPARE))
        }
    }

    @Test fun malformedReplyCannotBeTreatedAsLegacyAndNoSilentUpgradeIsAllowed() {
        val corrupt = FakeHid().apply { corruptProbe = true }
        assertThrows(G3ProtocolError::class.java) { G3Flasher.probeDevice(corrupt, timeoutMs = 100, retries = 1) }
        val swapped = FakeHid()
        assertThrows(G3ProtocolError::class.java) { G3Flasher(swapped).flash(raw, expectedV2 = false) }
        assertFalse(swapped.commands.contains(G3Flasher.CMD_PREPARE))
    }

    @Test fun cancelledBeforeProbeOrAtEraseSendsNoDestructiveCommand() {
        val tx = FakeHid()
        assertThrows(G3ProtocolError::class.java) { G3Flasher(tx).flash(v2, cancelCheck = { true }) }
        assertTrue(tx.commands.isEmpty())
        var stop = false
        assertThrows(G3ProtocolError::class.java) {
            G3Flasher(tx).flash(v2, true, "iT32", progressCb = { stage, _, _, _ ->
                if (stage == "erase") stop = true
            }, cancelCheck = { stop })
        }
        assertFalse(tx.commands.contains(G3Flasher.CMD_PREPARE))
    }

    @Test fun disconnectMidBlockReportsFragmentAndFreshAttemptRestartsAtBlockZero() {
        val tx = FakeHid().apply { onFragment = { if (it == 19) throw UsbDisconnected() } }
        val events = mutableListOf<String>()
        val error = assertThrows(G3ProtocolError::class.java) {
            G3Flasher(tx).flash(v2, true, "iT32", progressCb = { stage, _, _, _ -> events.add(stage) })
        }
        assertTrue(error.message!!.contains("2/3"))
        assertTrue(error.message!!.contains("3/16"))
        assertTrue(error.cause is UsbDisconnected)
        assertEquals(19, tx.fragments)
        assertEquals(1, events.count { it == "write" })
        assertFalse(events.contains("done"))
        val replacement = FakeHid()
        G3Flasher(replacement).flash(v2, true, "iT32")
        assertEquals(listOf(0, 1, 2), replacement.blockNumbers)
        assertEquals(1, replacement.commands.count { it == G3Flasher.CMD_PREPARE })
        assertEquals(48, replacement.fragments)
    }

    @Test fun detachDuringAFragmentStopsBeforeTheNextUsbWrite() {
        val tx = FakeHid()
        var stop = false
        tx.onFragment = { if (it == 5) stop = true }
        assertThrows(G3ProtocolError::class.java) {
            G3Flasher(tx).flash(v2, true, "iT32", cancelCheck = { stop })
        }
        assertEquals(5, tx.fragments)
        assertEquals(listOf(0), tx.blockNumbers)
    }

    @Test fun lostBlockAckNeverAdvancesProgressOrReplaysTheBlock() {
        val tx = FakeHid().apply { disconnectAtAck = true }
        val stages = mutableListOf<String>()
        val error = assertThrows(G3ProtocolError::class.java) {
            G3Flasher(tx).flash(v2, true, "iT32", progressCb = { stage, _, _, _ -> stages.add(stage) })
        }
        assertTrue(error.message!!.contains("ACK"))
        assertTrue(error.cause is UsbDisconnected)
        assertEquals(listOf(0), tx.blockNumbers)
        assertFalse("write" in stages || "done" in stages)
    }

    @Test fun legacyRoundTripAndLargeBlockHeaderStillWork() {
        val tx = FakeHid(null)
        G3Flasher(tx).flash(raw, expectedV2 = false)
        assertEquals(listOf(0, 1, 2), tx.blockNumbers)
        assertEquals(48, tx.fragments)
        val header = G3Flasher.buildBlockHeader(0xABC, 4096, ByteArray(1024), false)
        assertEquals(0xA4, G3Flasher.parseResponse(header)!!.first)
        assertEquals(0xBC.toByte(), header[4])
    }

    @Test fun rejectShortHidTransfersAndUnverifiedFirmware() {
        for (n in listOf(-1, 0, 1, 63, 65)) assertThrows(TransportError::class.java) { checkHidWrite(n) }
        checkHidWrite(64)
        val tx = FakeHid()
        for (bad in listOf(raw.copy(valid = false), raw.copy(protocol = "G2"), raw.copy(armVectorOk = false))) {
            assertThrows(G3ProtocolError::class.java) { G3Flasher(tx).flash(bad) }
        }
        assertTrue(tx.commands.isEmpty())
    }
}
