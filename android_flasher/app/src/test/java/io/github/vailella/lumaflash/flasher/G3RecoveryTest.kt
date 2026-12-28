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
        var secondId: ByteArray? = null
        var probeAtSync: ByteArray? = null
        var lateProbe: ByteArray? = null
        var prepareAck = 0x01
        var startAck = 0x03
        var blockAck = if (id == null) 0x05 else 0x09
        var legacyAck: ((Int) -> Int)? = null
        var disconnectAtAck = false
        var onFragment: (Int) -> Unit = {}

        override fun writeReport(report65: ByteArray) {
            assertEquals(65, report65.size)
            if (remaining > 0) {
                onFragment(++fragments)
                if (--remaining == 0) {
                    inbox.addLast(G3Flasher.buildFrame(legacyAck?.invoke(blockNumbers.last()) ?: blockAck))
                }
                return
            }
            if (report65.all { it == 0.toByte() }) {
                probeAtSync?.let { inbox.addLast(G3Flasher.buildFrame(G3Flasher.RESP_PROBE_V2, it)) }
                return
            }
            val (cmd, payload) = requireNotNull(G3Flasher.parseResponse(report65))
            commands.add(cmd)
            when (cmd) {
                G3Flasher.CMD_PROBE -> id?.let {
                    val model = if (commands.size == 2) secondId ?: it else it
                    val response = G3Flasher.buildFrame(G3Flasher.RESP_PROBE_V2, model)
                    if (corruptProbe) response[64]++
                    inbox.addLast(response)
                }
                G3Flasher.CMD_PREPARE -> {
                    (lateProbe ?: id)?.let { inbox.addLast(G3Flasher.buildFrame(G3Flasher.RESP_PROBE_V2, it)) }
                    inbox.addLast(G3Flasher.buildFrame(prepareAck))
                }
                G3Flasher.CMD_START -> inbox.addLast(G3Flasher.buildFrame(startAck))
                G3Flasher.CMD_BLOCK_V2 -> {
                    blockNumbers.add(payload[3].toInt() and 255)
                    remaining = 16
                }
                else -> {
                    assertEquals(G3Flasher.CMD_BLOCK_LEGACY, cmd and 15)
                    blockNumbers.add(((cmd and 0xf0) shl 4) or (payload[0].toInt() and 255))
                    remaining = 16
                }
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

    @Test fun x3LegacyAcknowledgementsFollowTheCurrentBankOrStayAtFive() {
        val image = FirmwareProbe.inspect(makeValidArmBin(1021468), "X3_C_v1.38_app.bin")
        assertEquals("G3_RAW_BIN", image.formatId)
        for (style in listOf("bank", "plain", "wrong", "changed")) {
            val tx = FakeHid(null).apply {
                legacyAck = { index ->
                    when {
                        style == "wrong" && index == 256 -> 0x25
                        style == "changed" && index == 257 -> 0x05
                        style == "plain" -> 0x05
                        else -> (index / 256) * 16 + 5
                    }
                }
            }
            var confirmed = 0
            fun transfer() = G3Flasher(tx).flash(image, false, progressCb = { stage, done, _, _ ->
                if (stage == "write") confirmed = done
            })
            if (style == "wrong" || style == "changed") {
                assertThrows(G3ProtocolError::class.java) { transfer() }
                assertEquals((if (style == "wrong") 256 else 257) * 1024, confirmed)
            } else {
                transfer()
                assertEquals(image.payloadSize, confirmed)
                assertEquals((0 until 998).toList(), tx.blockNumbers)
                assertEquals(998 * 16, tx.fragments)
            }
        }
    }

    @Test fun aPreviousMatchingA1CannotHideAReplacementDevice() {
        val tx = FakeHid()
        assertEquals(true to "iT32", G3Flasher.probeDevice(tx))
        assertTrue(tx.inbox.isEmpty())
        tx.inbox.addLast(G3Flasher.buildFrame(G3Flasher.RESP_PROBE_V2, "iT32".toByteArray()))
        tx.id = "iT32R".toByteArray()
        val error = assertThrows(G3ProtocolError::class.java) {
            G3Flasher(tx).flash(v2, true, "iT32")
        }
        assertTrue(error.message!!.contains("设备已更换"))
        assertEquals(List(4) { G3Flasher.CMD_PROBE }, tx.commands)
    }

    @Test fun everyA1InTheProbeRoundMustAgreeBeforeErase() {
        for (other in listOf("iT32R", "XR", "")) {
            val tx = FakeHid().apply { secondId = other.toByteArray() }
            assertThrows(G3ProtocolError::class.java) { G3Flasher(tx).flash(v2, true, "iT32") }
            assertEquals(listOf(G3Flasher.CMD_PROBE, G3Flasher.CMD_PROBE), tx.commands)
        }
        val same = FakeHid().apply { secondId = "IT32".toByteArray() }
        assertEquals(true to "iT32", G3Flasher.probeDevice(same))
        assertTrue(same.inbox.isEmpty())
    }

    @Test fun conflictingTrailingA1AndForcedContainerDowngradeCannotReachErase() {
        val late = FakeHid().apply { probeAtSync = "iT32R".toByteArray() }
        assertThrows(G3ProtocolError::class.java) { G3Flasher(late).flash(v2, true, "iT32") }
        assertFalse(G3Flasher.CMD_PREPARE in late.commands)
        val legacy = FakeHid(null)
        assertThrows(G3ProtocolError::class.java) { G3Flasher(legacy).flash(v2, false, force = true) }
        assertFalse(G3Flasher.CMD_PREPARE in legacy.commands)
    }

    @Test fun manuallyChosenBoardReachesTheMockEvenWithDifferentContainerAndReportedNames() {
        for (model in listOf("AD200Pro", "X2TS")) {
            val image = v2.copy(filename = "${model}_Z01.bin")
            val dev = GodoxUsbDeviceInfo("usb", 0x0483, 0x572B, "G3", "USB", null, true, model)
            val session = FlashSession()
            val scan = requireNotNull(session.beginScan(listOf(dev)))
            assertTrue(session.resolve(scan, dev, dev.identity, true))
            session.beginImport()
            session.finishImport(image)
            assertFalse(session.safety(false, true).allowed)
            session.confirm(true)
            val attempt = requireNotNull(session.beginFlash(false, dev.identity, true))
            val tx = FakeHid(model.toByteArray())
            G3Flasher(tx).flash(attempt.firmware, true, model, force = attempt.manual)
            assertTrue(tx.blockNumbers.isNotEmpty())
        }
    }

    @Test fun wrongPhaseOrProtocolAckNeverAdvancesTheTransfer() {
        for (stage in listOf("prepare", "start", "late A1", "stale start", "legacy ack", "v2 ack")) {
            val legacy = stage == "v2 ack"
            val tx = if (legacy) FakeHid(null) else FakeHid()
            when (stage) {
                "prepare" -> tx.prepareAck = 0x03
                "start" -> tx.startAck = 0x01
                "late A1" -> tx.lateProbe = "iT32R".toByteArray()
                "stale start" -> tx.blockAck = 0x03
                "legacy ack" -> tx.blockAck = 0x05
                "v2 ack" -> tx.blockAck = 0x09
            }
            val stages = mutableListOf<String>()
            assertThrows(stage, G3ProtocolError::class.java) {
                G3Flasher(tx).flash(if (legacy) raw else v2, !legacy,
                    progressCb = { step, _, _, _ -> stages.add(step) })
            }
            if (stage == "prepare" || stage == "late A1") assertFalse(G3Flasher.CMD_START in tx.commands)
            assertEquals(stage, if (stage in listOf("prepare", "start", "late A1")) 0 else 16, tx.fragments)
            assertFalse(stage, "write" in stages || "done" in stages)
        }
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

    @Test fun failedRecoverySaveStopsBeforeHidErase() {
        val tx = FakeHid()
        val dev = GodoxUsbDeviceInfo("usb", 0x0483, 0x572B, "G3", "", null, true, "iT32")
        val attempt = FlashAttempt(v2, dev, null) { false }
        assertThrows(TransportError::class.java) {
            G3Flasher(tx).flash(v2, true, "iT32", progressCb = { stage, _, _, _ -> attempt.onProgress(stage) })
        }
        assertEquals(List(2) { G3Flasher.CMD_PROBE }, tx.commands)
        assertEquals(0, tx.fragments)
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
