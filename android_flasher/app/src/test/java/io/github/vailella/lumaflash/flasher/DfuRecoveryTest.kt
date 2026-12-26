package io.github.vailella.lumaflash.flasher

import org.junit.Assert.*
import org.junit.Test

class DfuRecoveryTest {
    companion object {
        private fun status(state: Int, code: Int = 0, poll: Int = 0) = byteArrayOf(
            code.toByte(), poll.toByte(), (poll ushr 8).toByte(), (poll ushr 16).toByte(), state.toByte(), 0
        )
    }

    private val fri = FirmwareProbe.inspect(makeSampleFri("AD600", 1, makeXmegaApp()), "AD600.fri")
    private val dfu = FirmwareProbe.inspect(makeSampleDfu(0x08003000L, makeValidArmBin(1500)), "AD200.dfu")

    private class FakeDfu : DfuControlTransport {
        val downloads = mutableListOf<ByteArray>()
        val values = mutableListOf<Int>()
        val timeouts = mutableListOf<Int>()
        var clearCount = 0
        var interfaceIndex: Int? = 4
        val stringReads = mutableListOf<Int>()
        var layout = "@Internal Flash /0x08000000/06*002Ka,58*002Kg"
        fun ready() = status(if (downloads.lastOrNull()?.isEmpty() == true) 7 else 2)
        var reply: () -> ByteArray = { ready() }
        var transfer: (ByteArray) -> Int = { it.size }
        var upload: (Int) -> ByteArray = { ByteArray(it) }
        override val interfaceId = 3

        override fun controlOut(
            bmRequestType: Int, bRequest: Int, wValue: Int, wIndex: Int, data: ByteArray, timeoutMs: Int
        ): Int {
            assertEquals(interfaceId, wIndex)
            if (bRequest == G1Flasher.DFU_CLRSTATUS) clearCount++
            if (bRequest != G1Flasher.DFU_DNLOAD) return data.size
            downloads.add(data)
            values.add(wValue)
            return transfer(data)
        }

        override fun controlIn(
            bmRequestType: Int, bRequest: Int, wValue: Int, wIndex: Int, length: Int, timeoutMs: Int
        ): ByteArray {
            assertEquals(interfaceId, wIndex)
            if (bRequest == G1Flasher.DFU_UPLOAD) return upload(length)
            assertEquals(G1Flasher.DFU_GETSTATUS, bRequest)
            timeouts.add(timeoutMs)
            return reply()
        }

        override fun getStringDescriptor(index: Int): String {
            stringReads.add(index)
            return layout
        }
        override fun getDfuTransferSize() = 1024
        override fun getDfuInterfaceStringIndex(altSetting: Int): Int? {
            assertEquals(0, altSetting)
            return interfaceIndex
        }
        override fun close() {}
    }

    @Test fun g1WaitsForSyncBusyAndIdleOnMemorySelectionErasePageAndEachWrite() {
        val tx = FakeDfu()
        val queue = ArrayDeque<ByteArray>()
        tx.transfer = { packet ->
            assertTrue("Did not wait for previous command", queue.isEmpty())
            if (packet.isNotEmpty() && !packet.contentEquals(G1Flasher.buildStartApp())) {
                queue.add(status(3))
                queue.add(status(4, code = if (packet.contentEquals(G1Flasher.buildEraseChip())) 9 else 0))
                queue.add(status(5))
            }
            packet.size
        }
        tx.reply = { if (queue.isEmpty()) status(2) else queue.removeFirst() }
        G1Flasher(tx).flash(fri, verify = false)
        assertEquals(16, tx.timeouts.size)
        assertEquals((0..6).toList(), tx.values)
        assertEquals(1, tx.downloads.count { it.contentEquals(G1Flasher.buildEraseChip()) })
        assertTrue(tx.downloads.last().isEmpty())
    }

    @Test fun g1BusyErrorsCannotBeAcceptedAsWritesOrNewErases() {
        for ((state, code) in listOf(4 to 3, 3 to 9, 10 to 0, 7 to 0)) {
            val tx = FakeDfu()
            tx.reply = { if (tx.downloads.size == 2) status(state, code) else status(2) }
            val failure = assertThrows(G1ProtocolError::class.java) { G1Flasher(tx).flash(fri, false) }
            assertTrue(failure.message!!.contains("bState=$state"))
            assertEquals(2, tx.downloads.size)
            assertEquals(if (state == 10) 1 else 0, tx.clearCount)
        }
        val tx = FakeDfu()
        tx.reply = { if (tx.downloads.size == 4) status(4, code = 9) else status(2) }
        assertThrows(G1ProtocolError::class.java) { G1Flasher(tx).flash(fri, false) }
        assertEquals(4, tx.downloads.size)
    }

    @Test fun reconnectWaitsForAnUnfinishedAtmelEraseAndDoesNotClearUnrelatedBusyErrors() {
        val tx = FakeDfu()
        val pending = ArrayDeque(listOf(status(4, 9), status(3), status(4, 9), status(2)))
        tx.reply = { if (pending.isEmpty()) status(2) else pending.removeFirst() }
        tx.transfer = {
            assertTrue(pending.isEmpty())
            it.size
        }
        G1Flasher(tx).flash(fri, false)
        assertEquals(0, tx.clearCount)
        for (generation in listOf("G1", "G2")) {
            val error = FakeDfu()
            error.reply = { status(4, 3) }
            assertThrows(RuntimeException::class.java) {
                DfuSession(error, error.interfaceId, generation, null).makeIdle()
            }
            assertTrue(error.downloads.isEmpty())
            assertEquals(0, error.clearCount)
        }
    }

    @Test fun bothProtocolsRespectMonotonicDeadlinesAgainstUnboundedPollTimeouts() {
        for (generation in listOf("G1", "G2")) {
            for (state in listOf(3, 4)) {
                val tx = FakeDfu()
                var elapsed = 0L
                tx.reply = { status(state, poll = 0xFFFFFF) }
                val poller = DfuSession(tx, tx.interfaceId, generation, null, { elapsed }, { elapsed += it })
                val error = assertThrows(RuntimeException::class.java) { poller.waitReady("擦除", true, 23) }
                assertTrue(error.message!!.contains("超时"))
                assertEquals(23L, elapsed)
                assertEquals(listOf(23), tx.timeouts)
            }
        }
    }

    @Test fun cancelInterruptsBusyWaitAndDisconnectDoesNotRetryADeadHandle() {
        for (generation in listOf("G1", "G2")) {
            val tx = FakeDfu()
            var elapsed = 0L
            tx.reply = { status(4, poll = 0xFFFFFF) }
            val poller = DfuSession(tx, tx.interfaceId, generation, { elapsed > 0 }, { elapsed }, { elapsed += it })
            assertThrows(RuntimeException::class.java) { poller.waitReady("写入") }
            assertEquals(50L, elapsed)
            assertEquals(1, tx.timeouts.size)
            tx.reply = { throw UsbDisconnected() }
            val live = DfuSession(tx, tx.interfaceId, generation, null)
            val failure = assertThrows(RuntimeException::class.java) { live.waitReady("擦除", erase = true) }
            assertTrue(failure.cause is UsbDisconnected)
            assertEquals(2, tx.timeouts.size)
        }
    }

    @Test fun transientStatusLossRetriesOnlyGetStatusAndNeverReplaysErase() {
        for (generation in listOf("G1", "G2")) {
            val tx = FakeDfu()
            var lost = false
            val eraseIndex = if (generation == "G1") 2 else 1
            tx.reply = {
                if (!lost && tx.downloads.size == eraseIndex) {
                    lost = true
                    throw TransportError("transient")
                }
                tx.ready()
            }
            if (generation == "G1") G1Flasher(tx).flash(fri, false) else G2Flasher(tx).flash(dfu, false)
            assertTrue(lost)
            assertEquals(1, tx.downloads.count {
                it.contentEquals(G1Flasher.buildEraseChip()) || it.firstOrNull() == 0x41.toByte()
            })
        }
    }

    @Test fun g2BusyErrorOrLostStatusFailsWithoutRetryingTheErase() {
        for (busy in listOf(true, false)) {
            val tx = FakeDfu()
            tx.reply = {
                if (tx.downloads.isEmpty()) status(2)
                else if (busy) status(4, code = 3) else throw TransportError("lost")
            }
            assertThrows(G2ProtocolError::class.java) { G2Flasher(tx).flash(dfu, false) }
            assertEquals(1, tx.downloads.size)
            assertEquals(0x41.toByte(), tx.downloads.single().first())
            assertEquals(if (busy) 2 else 4, tx.timeouts.size)
        }
    }

    @Test fun g2WaitsForSyncAndBusyAndSkipsNoWriteAcknowledgement() {
        val tx = FakeDfu()
        var pending = 0
        tx.transfer = { data ->
            assertEquals(0, pending)
            if (data.isNotEmpty()) pending = 3
            data.size
        }
        tx.reply = {
            when (pending) {
                3 -> status(3).also { pending-- }
                2 -> status(4).also { pending-- }
                1 -> status(5).also { pending-- }
                else -> tx.ready()
            }
        }
        G2Flasher(tx).flash(dfu, false)
        assertEquals(listOf(0, 0, 2, 3, 0, 0), tx.values)
    }

    @Test fun noG2EraseOnUnknownMalformedUnmappedOrProtectedSectors() {
        for (layout in listOf(
            "", "@Option Bytes /0x08000000/63*002Kg", "@Internal Flash /0x08000000/INVALID,64*002Kg",
            "@Internal Flash Backup /0x08000000/64*002Kg",
            "@Internal Flash /0x08000000/999999999999*002Kg", "@Internal Flash /0x08000000/64*000Kg",
            "@Internal Flash /0x08000000/64*002Ka", "@Internal Flash /0x08000000/64*002Kf",
            "@Internal Flash /0x08000000/06*002Kg/0x08004000/32*002Kg"
        )) {
            val tx = FakeDfu().apply { this.layout = layout }
            assertThrows(G2ProtocolError::class.java) { G2Flasher(tx).flash(dfu, true) }
            assertTrue(layout, tx.downloads.isEmpty())
        }
        val tx = FakeDfu()
        val first = dfu.g2Targets.single()
        val bad = first.copy(elements = first.elements + FirmwareProbe.DfuElement(0x08000000, ByteArray(16)))
        assertThrows(G2ProtocolError::class.java) { G2Flasher(tx).flash(dfu.copy(g2Targets = listOf(bad))) }
        assertTrue(tx.downloads.isEmpty())
    }

    @Test fun missingAltZeroIndexCannotBorrowAnotherInterfacesWritableMap() {
        for (index in listOf(null, 0, -1, 256)) {
            val tx = FakeDfu().apply { interfaceIndex = index }
            // Every string query would return a perfectly plausible writable @Internal Flash layout.
            assertThrows(G2ProtocolError::class.java) { G2Flasher(tx).flash(dfu, false) }
            assertTrue(tx.stringReads.isEmpty())
            assertTrue(tx.downloads.isEmpty())
        }
        val bound = FakeDfu().apply { interfaceIndex = 12 }
        assertThrows(G2ProtocolError::class.java) { G2Flasher(bound, iface = 4).flash(dfu, false) }
        assertTrue(bound.downloads.isEmpty() && bound.timeouts.isEmpty())
        G2Flasher(bound).flash(dfu, false)
        assertEquals(listOf(12), bound.stringReads)
        assertEquals(0x41.toByte(), bound.downloads.first().first())
    }

    @Test fun descriptorLookupBindsClassSubclassNumberAndAltWithoutFallingThrough() {
        fun iface(id: Int, alt: Int, string: Int, subclass: Int = 1) =
            byteArrayOf(9, 4, id.toByte(), alt.toByte(), 0, 0xFE.toByte(), subclass.toByte(), 2, string.toByte())
        val other = iface(2, 0, 4) + iface(3, 1, 5)
        val current = iface(3, 0, 0xFF)
        assertEquals(0xFF, dfuInterfaceStringIndex(other + current, 3, 0))
        for (raw in listOf(
            other, other + iface(3, 0, 0), iface(3, 0, 0) + current, current + iface(3, 0, 6),
            iface(3, 0, 4, subclass = 2), current.copyOf(8), byteArrayOf(0) + current,
            current + byteArrayOf(9, 4)
        )) assertNull(dfuInterfaceStringIndex(raw, 3, 0))
    }

    @Test fun shortWritesAndFailedReadbackNeverStartOrContinueEitherGeneration() {
        for (generation in listOf("G1", "G2")) {
            for (whenWriting in listOf(true, false)) {
                val tx = FakeDfu()
                var dataBlocks = 0
                tx.transfer = { packet ->
                    if (packet.size > 128) {
                        dataBlocks++
                        if (whenWriting) packet.size - 1 else packet.size
                    } else packet.size
                }
                tx.upload = { ByteArray(it - 1) }
                val failure = assertThrows(RuntimeException::class.java) {
                    if (generation == "G1") G1Flasher(tx).flash(fri, true) else G2Flasher(tx).flash(dfu, true)
                }
                assertTrue(failure.message!!.contains(if (whenWriting) "写入不完整" else "回读长度不足"))
                assertEquals(if (whenWriting) 1 else 2, dataBlocks)
                assertFalse(tx.downloads.any { it.isEmpty() || it.contentEquals(G1Flasher.buildStartApp()) })
            }
        }
    }

    @Test fun cancellingBeforeEraseOrDuringWriteDoesNotSendAnotherBlockOrBoot() {
        for (generation in listOf("G1", "G2")) {
            for (at in listOf("erase", "write", "boot")) {
                var cancelled = false
                val stop = { cancelled }
                val tx = FakeDfu()
                val progress: (String, Int, Int, String) -> Unit = { stage, _, _, _ ->
                    if (at == stage) cancelled = true
                }
                assertThrows(RuntimeException::class.java) {
                    if (generation == "G1") G1Flasher(tx).flash(fri, false, progress, stop)
                    else G2Flasher(tx).flash(dfu, false, progress, stop)
                }
                assertEquals(when (at) { "erase" -> 0; "write" -> 1; else -> 2 }, tx.downloads.count { it.size > 128 })
                assertFalse(tx.downloads.any { it.isEmpty() || it.contentEquals(G1Flasher.buildStartApp()) })
                if (at == "erase") {
                    assertFalse(tx.downloads.any { it.contentEquals(G1Flasher.buildEraseChip()) || it.first() == 0x41.toByte() })
                }
            }
        }
    }

    @Test fun failedRecoverySaveStopsBothDfuProtocolsBeforeErase() {
        for (image in listOf(fri, dfu)) {
            val tx = FakeDfu()
            val dev = GodoxUsbDeviceInfo("usb", image.expectedVid!!, image.expectedPid!!, image.protocol, "", null)
            val attempt = FlashAttempt(image, dev, null) { false }
            val progress: (String, Int, Int, String) -> Unit = { stage, _, _, _ -> attempt.onProgress(stage) }
            val error = assertThrows(TransportError::class.java) {
                if (image.protocol == "G1") G1Flasher(tx).flash(image, false, progress)
                else G2Flasher(tx).flash(image, false, progress)
            }
            assertTrue(error.message!!.contains("恢复记录"))
            assertFalse(attempt.completed)
            if (image.protocol == "G1") assertArrayEquals(G1Flasher.buildSelectMemoryUnit(), tx.downloads.single())
            else assertTrue(tx.downloads.isEmpty())
        }
    }

    @Test fun leaveDfuNeedsManifestNotAnOldDownloadIdleOrAnotherNonErrorState() {
        val dev = GodoxUsbDeviceInfo("usb", 0x0483, 0xDF11, "G2", "", null)
        for (reply in listOf(status(5), status(2), status(3), status(4), status(6), status(8),
            status(7, 1), status(10, 3), status(7).copyOf(5))) {
            val tx = FakeDfu()
            val saved = mutableListOf<InterruptedFlash?>()
            val attempt = FlashAttempt(dfu, dev, null) { saved.add(it) }
            val stages = mutableListOf<String>()
            tx.reply = { if (tx.downloads.lastOrNull()?.isEmpty() == true) reply else status(2) }
            assertThrows(G2ProtocolError::class.java) {
                G2Flasher(tx).flash(dfu, false, { stage, _, _, _ ->
                    stages.add(stage)
                    attempt.onProgress(stage)
                })
            }
            assertTrue(attempt.bootStarted)
            assertFalse(attempt.completed)
            assertFalse("reset" in stages || "done" in stages)
            assertEquals(listOf(InterruptedFlash(dfu, dev)), saved)
            assertEquals(1, tx.downloads.count { it.isEmpty() })
        }
    }

    @Test fun onlyFinalResetDisconnectIsExpected() {
        val g1 = FakeDfu()
        g1.transfer = { if (it.contentEquals(G1Flasher.buildStartApp())) throw UsbDisconnected() else it.size }
        assertThrows(UsbDisconnected::class.java) { G1Flasher(g1).flash(fri, false) }
        val reset = FakeDfu()
        reset.transfer = { if (it.isEmpty()) throw UsbDisconnected() else it.size }
        G1Flasher(reset).flash(fri, false)
        val g2 = FakeDfu()
        g2.transfer = { if (it.isEmpty()) throw UsbDisconnected() else it.size }
        assertThrows(UsbDisconnected::class.java) { G2Flasher(g2).flash(dfu, false) }
        val manifest = FakeDfu()
        manifest.reply = { if (manifest.downloads.lastOrNull()?.isEmpty() == true) throw UsbDisconnected() else status(2) }
        val dev = GodoxUsbDeviceInfo("usb", 0x0483, 0xDF11, "G2", "", null)
        val stages = mutableListOf<String>()
        val saved = mutableListOf<InterruptedFlash?>()
        val attempt = FlashAttempt(dfu, dev, null) { saved.add(it) }
        val outcome = G2Flasher(manifest).flash(dfu, false, { stage, _, _, _ ->
            stages.add(stage)
            attempt.onProgress(stage)
        })
        assertEquals(G2Flasher.BootResult.DISCONNECTED_BEFORE_CONFIRMATION, outcome)
        assertFalse("reset" in stages || "done" in stages)
        assertFalse(attempt.completed)
        assertEquals(listOf(InterruptedFlash(dfu, dev)), saved)
        manifest.reply = { if (manifest.downloads.lastOrNull()?.isEmpty() == true) status(10, 3) else status(2) }
        manifest.downloads.clear()
        assertThrows(G2ProtocolError::class.java) { G2Flasher(manifest).flash(dfu, false) }
    }

    @Test fun confirmedManifestAllowsResetDetachAndClearsTheRecordExactlyOnce() {
        val dev = GodoxUsbDeviceInfo("usb", 0x0483, 0xDF11, "G2", "", null)
        val saved = mutableListOf<InterruptedFlash?>()
        val attempt = FlashAttempt(dfu, dev, null) { saved.add(it) }
        val tx = FakeDfu()
        var reads = 0
        tx.reply = {
            if (tx.downloads.lastOrNull()?.isEmpty() == true) {
                reads++
                status(7)
            } else status(2)
        }
        val result = G2Flasher(tx).flash(dfu, false, { stage, _, _, _ ->
            attempt.onProgress(stage)
            if (stage == "reset") {
                assertEquals(1, reads)
                assertFalse(attempt.stop(detached = true))
            }
        }, { attempt.stopped })
        assertEquals(G2Flasher.BootResult.MANIFEST_CONFIRMED, result)
        assertEquals(1, reads)
        assertTrue(attempt.completed)
        assertEquals(listOf(InterruptedFlash(dfu, dev), null), saved)
    }

    @Test fun genericTransferFailuresAtResetAreNotAnAcknowledgedReboot() {
        val tx = FakeDfu()
        tx.transfer = { if (it.isEmpty()) throw TransportError("timeout") else it.size }
        assertThrows(TransportError::class.java) { G1Flasher(tx).flash(fri, false) }
        val manifest = FakeDfu()
        manifest.reply = { if (manifest.downloads.lastOrNull()?.isEmpty() == true) throw TransportError("timeout") else status(2) }
        assertThrows(TransportError::class.java) { G2Flasher(manifest).flash(dfu, false) }
    }

    @Test fun g1RechecksTheActualApplicationBeforeAnyUsbCommand() {
        val tx = FakeDfu()
        for (bad in listOf(
            fri.copy(baseAddr = 0x100, payload = byteArrayOf(1), payloadSize = 1),
            fri.copy(baseAddr = 4), fri.copy(payload = fri.payload.copyOf(512)),
            fri.copy(payload = fri.payload.copyOf(512), payloadSize = 512),
            fri.copy(payload = fri.payload.copyOf().apply { this[lastIndex]++ }),
            fri.copy(rawBytes = fri.rawBytes.copyOf().apply { this[lastIndex]++ }),
            fri.copy(g1ArchFlag = 0), fri.copy(expectedPid = 0x2FED),
            fri.copy(payload = ByteArray(fri.payloadSize)),
            fri.copy(payload = fri.payload.copyOf().apply { this[0] = 0 }),
            fri.copy(payload = fri.payload.copyOf().apply { fill(-1, 0x144, 0x148) })
        )) {
            assertThrows(G1ProtocolError::class.java) { G1Flasher(tx).flash(bad, false) }
            assertTrue(tx.timeouts.isEmpty() && tx.downloads.isEmpty())
        }
    }

    @Test fun invalidOrWrongGenerationNeverTouchesUsb() {
        val tx = FakeDfu()
        assertThrows(G1ProtocolError::class.java) { G1Flasher(tx).flash(dfu) }
        assertThrows(G2ProtocolError::class.java) { G2Flasher(tx).flash(fri) }
        assertThrows(G1ProtocolError::class.java) { G1Flasher(tx).flash(fri.copy(baseAddr = 0x1DFFFL)) }
        assertThrows(G2ProtocolError::class.java) { G2Flasher(tx).flash(dfu.copy(valid = false)) }
        assertTrue(tx.timeouts.isEmpty() && tx.downloads.isEmpty())
    }
}
