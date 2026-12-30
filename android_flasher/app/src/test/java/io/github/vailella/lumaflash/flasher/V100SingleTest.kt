package io.github.vailella.lumaflash.flasher

import io.github.vailella.lumaflash.V100Image
import io.github.vailella.lumaflash.V100Replay
import io.github.vailella.lumaflash.V100Wire
import org.junit.Assert.*
import org.junit.Test

class V100SingleTest {
    private class Lamp(v2: Boolean = false, badAckAfter: Int = -1) : HidTransport {
        val wire = V100Wire({ G3Flasher.parseResponse(it) }, { cmd, data -> G3Flasher.buildFrame(cmd, data) }, v2, badAckAfter)
        override fun writeReport(report65: ByteArray) = wire.write(report65)
        override fun readReport(timeoutMs: Int) = wire.read(timeoutMs)
        override fun close() {}
    }

    @Test fun damagedFilesAndChangedProtocol() {
        val raw = V100Replay.candidate()?.readBytes() ?: return
        for (pos in listOf(0, 0x3b67e, 0xe1400, 0xe142c, raw.lastIndex)) {
            val damaged = raw.copyOf()
            damaged[pos]++
            assertFalse(FirmwareProbe.inspect(damaged, "other.bin").valid)
        }
        for (size in listOf(1024, 0xe1400, raw.size - 1))
            assertFalse(FirmwareProbe.inspect(raw.copyOf(size), "other.bin").valid)
        val fw = FirmwareProbe.inspect(raw, "custom-beta.bin")
        assertTrue(fw.v100Single && fw.valid)
        val v2 = Lamp(true)
        assertThrows(G3ProtocolError::class.java) { G3Flasher(v2).flash(fw, false, force = true) }
        assertFalse(v2.wire.prepared)
        raw[0x1000]++
        val tx = Lamp()
        assertThrows(G3ProtocolError::class.java) { G3Flasher(tx).flash(fw, false) }
        assertFalse(tx.wire.prepared)
    }

    private fun send(id: String, raw: ByteArray, name: String, single: Boolean, hint: String = "") {
        val records = mutableListOf<InterruptedFlash?>()
        val session = FlashSession { records.add(it) }
        val dev = GodoxUsbDeviceInfo(id, 0x0483, 0x572B, "G3", "HID", null, false, hint)
        session.beginImport()
        val fw = FirmwareProbe.inspect(raw, name)
        session.finishImport(fw)
        assertEquals(single, fw.v100Single)
        assertTrue(session.safety(true, false).allowed)
        val scan = requireNotNull(session.beginScan(listOf(dev)))
        assertTrue(session.resolve(scan, dev, dev.identity, true))
        if (!single) session.confirm(true)
        val guide = session.guide(true, false)
        assertTrue(guide.mayReview)
        val review = requireNotNull(session.reviewWrite(true))
        assertFalse(review.conflict)
        if (single) {
            assertFalse(guide.showManual)
            assertTrue(review.message.contains(V100Image.TITLE))
            assertFalse(review.message.contains("卡口"))
        }
        val attempt = requireNotNull(session.beginFlash(false, dev.identity, true))
        assertEquals(!single, attempt.manual)
        val lamp = Lamp()
        G3Flasher(lamp).flash(attempt.firmware, dev.g3V2, dev.g3DeviceId, attempt.manual,
            { stage, _, _, _ -> attempt.onProgress(stage) }, { attempt.stopped })
        assertTrue(attempt.completed)
        assertEquals(fw.sha256, InterruptedFlash.decode(requireNotNull(records.first()).encode())?.sha256)
        assertNull(records.last())
        session.finish(attempt)
        lamp.wire.verify(raw)
    }

    @Test fun fiveMountsAndRecovery() {
        val file = V100Replay.candidate() ?: return
        val raw = file.readBytes()
        for (id in V100Replay.models) {
            val before = V100Replay.previous(id)
            val stock = V100Replay.stock(id)
            if (before != null) send(id, before, "previous.bin", false)
            send(id, raw, file.name, true)
            send(id, raw, "local-preview.bin", true, if (id == "v100s") "V100N" else "V100S")
            if (stock != null) send(id, stock, "recovery.bin", false)
            if (before != null) send(id, before, "previous.bin", false)
            println("$id ${FirmwareProbe.sha256Hex(raw)} 992 blocks, restore tested=${before != null && stock != null}")
        }
    }

    @Test fun interruptAndRestartWithDifferentLegacyHint() {
        val raw = V100Replay.candidate()?.readBytes() ?: return
        val firmware = FirmwareProbe.inspect(raw, "review.bin")
        var marker: String? = null
        for (restart in listOf(false, true)) {
            val dev = GodoxUsbDeviceInfo("one", 0x0483, 0x572B, "G3", "HID", null, false,
                if (restart) "" else "V100N")
            val session = FlashSession(InterruptedFlash.decode(marker)) { marker = it?.encode(); true }
            if (restart) assertTrue(session.safety(false, true).message.contains(firmware.sha256.take(16)))
            session.beginImport()
            session.finishImport(firmware)
            assertTrue(session.resolve(requireNotNull(session.beginScan(listOf(dev))), dev, dev.identity, true))
            assertTrue(session.guide(true, false).mayReview)
            assertFalse(requireNotNull(session.reviewWrite(true)).conflict)
            val attempt = requireNotNull(session.beginFlash(false, dev.identity, true))
            val lamp = Lamp(badAckAfter = if (restart) -1 else 257)
            fun runWriter() = G3Flasher(lamp).flash(attempt.firmware, false, dev.g3DeviceId, false,
                { stage, _, _, _ -> attempt.onProgress(stage) }, { attempt.stopped })
            if (!restart) {
                assertThrows(G3ProtocolError::class.java) { runWriter() }
                assertEquals(257, lamp.wire.block)
                assertFalse(attempt.completed)
                val state = requireNotNull(InterruptedFlash.decode(marker))
                assertEquals(firmware.sha256, state.sha256)
                assertEquals("", state.model)
            } else {
                runWriter()
                assertTrue(attempt.completed)
                lamp.wire.verify(raw)
                assertNull(marker)
            }
            session.finish(attempt)
        }
    }
}
