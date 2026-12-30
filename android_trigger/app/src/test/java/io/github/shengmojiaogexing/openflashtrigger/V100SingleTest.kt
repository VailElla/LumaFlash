package io.github.shengmojiaogexing.openflashtrigger

import io.github.vailella.lumaflash.V100Image
import io.github.vailella.lumaflash.V100Replay
import io.github.vailella.lumaflash.V100Wire
import org.junit.Assert.*
import org.junit.Test

class V100SingleTest {
    private class Lamp(v2: Boolean = false, badAckAfter: Int = -1) : FlashHidTransport {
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
        val fw = loadFlashFile(name, raw.inputStream())
        assertTrue(id, fw.valid && fw.armVectorOk == true && !fw.g3IsV2Container)
        assertEquals(single, fw.v100Single)
        val dev = GodoxUsbDeviceInfo(id, 0x0483, 0x572B, "G3", id, null, false, hint)
        fun review(device: GodoxUsbDeviceInfo?, permission: Boolean = true, confirmed: Boolean = true) =
            reviewFlashFile(fw, device, dry = false, permitted = permission, confirmed = confirmed)
        assertFalse(review(null).canFlash)
        assertFalse(review(dev, permission = false).canFlash)
        assertFalse(review(dev.copy(protocol = "G2")).canFlash)
        val pending = review(dev, confirmed = false)
        assertTrue(pending.needManual && !pending.canFlash)
        if (single) {
            assertEquals(V100Image.TITLE, fw.modelHint)
            assertEquals(V100Image.NOTE, pending.text)
            assertFalse(review(dev.copy(pid = 0x572a)).canFlash)
            assertFalse(review(dev.copy(g3V2 = true)).canFlash)
        }
        assertTrue(review(dev).canFlash)
        val lamp = Lamp()
        var last = ""
        G3Flasher(lamp).flash(fw, dev.g3V2, dev.g3DeviceId, false, { stage, _, _, _ -> last = stage })
        assertEquals("done", last)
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

    @Test fun interruptAndRestart() {
        val raw = V100Replay.candidate()?.readBytes() ?: return
        val fw = FirmwareProbe.inspect(raw, "review.bin")
        val lamp = Lamp(badAckAfter = 257)
        var last = ""
        assertThrows(G3ProtocolError::class.java) {
            G3Flasher(lamp).flash(fw, false, "V100N", false, { stage, _, _, _ -> last = stage })
        }
        assertEquals("write", last)
        assertEquals(257, lamp.wire.block)
        send("restart", raw, "review.bin", true)
    }
}
