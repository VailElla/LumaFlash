package io.github.shengmojiaogexing.openflashtrigger

import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.concurrent.CancellationException
import org.junit.Assert.*
import org.junit.Test

/** Record transfers at the USB boundary, including raw HID block fragments. */
class FlashAbortTest {
    private val payload = ByteArray(2048) { 42 }

    private class Dfu(val fault: String) : FlashDfuTransport {
        val frames = mutableListOf<String>()
        var stopped = false
        var afterStop = 0
        var finish = false

        override fun controlOut(bmRequestType: Int, bRequest: Int, wValue: Int, wIndex: Int,
                                data: ByteArray, timeoutMs: Int): Int {
            if (bRequest != 1) return data.size
            val op = when {
                data.isEmpty() -> "reset"
                data.contentEquals(G1Flasher.buildSelectMemoryUnit()) -> "unit"
                data.contentEquals(G1Flasher.buildSelectPage(0)) -> "page"
                data.contentEquals(G1Flasher.buildEraseChip()) -> "erase"
                data.contentEquals(G1Flasher.buildStartApp()) -> "boot"
                data.first().toInt() == 0x41 -> "sector"
                data.size >= 1024 -> "data"
                else -> "other"
            }
            if (stopped) afterStop++
            frames.add(op)
            if (op == fault) stopped = true
            if (op == "unit" && fault == "interrupt") Thread.currentThread().interrupt()
            if (fault == "short-$op") return data.size - 1
            if (fault == "fail-$op") throw FlashTransportError("failed $op")
            if (fault == "disconnect-$op") throw FlashDisconnected("removed")
            if (op == "reset") finish = true
            return data.size
        }

        override fun controlIn(bmRequestType: Int, bRequest: Int, wValue: Int, wIndex: Int,
                               length: Int, timeoutMs: Int): ByteArray {
            if (bRequest == 2) return ByteArray(length) { 42 }
            if (fault == "handshake") throw FlashTransportError("no device")
            if (!finish) {
                if (fault == "bad-unit" && frames.lastOrNull() == "unit") return byteArrayOf(0,0,0,0,10,0)
                return byteArrayOf(0,0,0,0,2,0)
            }
            return when (fault) {
                "error" -> byteArrayOf(1,0,0,0,10,0)
                "status" -> byteArrayOf(1,0,0,0,7,0)
                "state" -> byteArrayOf(0,0,0,0,10,0)
                "idle" -> byteArrayOf(0,0,0,0,2,0)
                "truncated" -> byteArrayOf(0)
                "lost" -> throw FlashDisconnected("removed")
                else -> byteArrayOf(0,0,0,0,7,0)
            }
        }
        override fun getStringDescriptor(index: Int) = "@Internal Flash /0x08000000/128*002Kg"
        override fun getDfuTransferSize() = 1024
        override fun getDfuInterfaceStringIndex(altSetting: Int) = 4
        override fun close() {}
    }

    private fun dfu(tx: Dfu, one: Boolean, success: Boolean = false): Throwable? {
        val fw = FirmwareProbe.FirmwareInfo(if (one) "G1" else "G2",
            if (one) "G1_FRI" else "G2_DFU", "mock", payload.size, payload.size, "", "", true,
            payload = payload, g2Targets = listOf(FirmwareProbe.DfuTarget(0, "Flash",
                listOf(FirmwareProbe.DfuElement(0x08004000L, payload)))))
        val stages = mutableListOf<String>()
        val cb: (String, Int, Int, String) -> Unit = { stage, _, _, _ ->
            stages.add(stage)
            if (tx.fault == "cancel-$stage") tx.stopped = true
        }
        val result = runCatching {
            if (one) G1Flasher(tx).flash(fw, true, cb) { tx.stopped }
            else G2Flasher(tx).flash(fw, true, cb) { tx.stopped }
        }
        assertEquals(tx.fault, success, result.isSuccess)
        assertEquals(tx.fault, success, "done" in stages)
        assertEquals(tx.fault, 0, tx.afterStop)
        return result.exceptionOrNull()
    }

    @Test fun g1StopsBeforeEraseAndAtEveryDataBoundary() {
        for (fault in listOf("unit", "cancel-erase", "interrupt", "short-unit", "bad-unit", "handshake",
                             "page", "data", "fail-data", "cancel-verify")) {
            val tx = Dfu(fault)
            try {
                val failure = dfu(tx, true)
                if (fault == "interrupt") assertTrue(Thread.currentThread().isInterrupted)
                if (fault == "unit") assertTrue(failure is CancellationException)
                val erased = fault in listOf("page", "data", "fail-data", "cancel-verify")
                assertEquals(fault, if (erased) 1 else 0, tx.frames.count { it == "erase" })
                val count = when (fault) {
                    "data", "fail-data" -> 1
                    "cancel-verify" -> 2
                    else -> 0
                }
                assertEquals(fault, count, tx.frames.count { it == "data" })
                assertFalse("boot" in tx.frames)
            } finally {
                Thread.interrupted()
            }
        }
    }

    @Test fun bootMustBeDeliveredAndExitConfirmed() {
        for (fault in listOf("fail-boot", "disconnect-boot", "short-boot", "fail-reset", "cancel-boot")) {
            val tx = Dfu(fault)
            dfu(tx, true)
            if (fault != "fail-reset") assertFalse("reset" in tx.frames)
        }
        for (fault in listOf("error", "status", "state", "idle", "truncated", "lost", "fail-reset",
                             "short-reset", "handshake", "cancel-boot")) {
            dfu(Dfu(fault), false)
        }
        dfu(Dfu("disconnect-reset"), true, true)
        for (one in listOf(false, true)) dfu(Dfu("ok"), one, true)
    }

    @Test fun g2DoesNotRetryFailedEraseOrSendDataAfterCancellation() {
        for (fault in listOf("fail-sector", "short-sector", "sector", "cancel-erase", "cancel-write")) {
            val tx = Dfu(fault)
            dfu(tx, false)
            assertEquals(1, tx.frames.count { it == "sector" })
            assertEquals(if (fault == "cancel-write") 1 else 0, tx.frames.count { it == "data" })
            assertFalse("reset" in tx.frames)
        }
    }

    @Test fun hidBindsFixedStatusToTheSameSessionBeforeAllowingAnotherBlock() {
        val name = "iT30ProS_V1.08.bin"
        val bytes = ByteBuffer.allocate(2500).order(ByteOrder.LITTLE_ENDIAN)
            .putInt(0x20010000).putInt(0x08003001).array()
        val fw = FirmwareProbe.inspect(FirmwareProbe.packG3V2Container(bytes, name), name)
        for (variant in listOf("ready", "fixed", "mismatch", "changed")) {
            var blocks = 0
            var remaining = 0
            var reply = byteArrayOf()
            val tx = object : FlashHidTransport {
                override fun writeReport(report65: ByteArray) {
                    val status = "Go".toByteArray()
                    if (remaining > 0) {
                        if (--remaining == 0) {
                            reply = when {
                                variant == "ready" || variant == "changed" && blocks == 2 -> G3Flasher.buildFrame(9)
                                variant == "mismatch" -> G3Flasher.buildFrame(5, "Go?".toByteArray())
                                else -> G3Flasher.buildFrame(5, status)
                            }
                        }
                        return
                    }
                    when (G3Flasher.parseResponse(report65)?.first) {
                        G3Flasher.CMD_PROBE -> reply = G3Flasher.buildFrame(0xA1, "iT30ProS".toByteArray())
                        G3Flasher.CMD_PREPARE -> reply = if (variant == "ready") G3Flasher.buildFrame(0, byteArrayOf(1))
                            else G3Flasher.buildFrame(1, status)
                        G3Flasher.CMD_START -> reply = G3Flasher.buildFrame(3, status)
                        G3Flasher.CMD_BLOCK_V2 -> { remaining = 16; blocks++ }
                    }
                }
                override fun readReport(timeoutMs: Int) = reply.also { reply = byteArrayOf() }
                override fun close() {}
            }
            val result = runCatching { G3Flasher(tx).flash(fw, true, "iT30ProS") }
            val expected = when (variant) { "mismatch" -> 1; "changed" -> 2; else -> 3 }
            assertEquals(variant, expected, blocks)
            assertEquals(variant, expected == 3, result.isSuccess)
        }
    }

    @Test fun hidRequiresAnAckForTheCurrentCompleteBlock() {
        val name = "iT30ProS_V1.08.bin"
        val bytes = ByteBuffer.allocate(2500).order(ByteOrder.LITTLE_ENDIAN)
            .putInt(0x20010000).putInt(0x08003001).array()
        val fw = FirmwareProbe.inspect(FirmwareProbe.packG3V2Container(bytes, name), name)
        for (fault in listOf("duplicate", "header", "fragment", "previous", "zero", "ok")) {
            val replies = ArrayDeque<ByteArray>()
            var blocks = 0
            var packets = 0
            var confirmed = 0
            var done = false
            fun ack(index: Int) {
                val numbered = fault in listOf("ok", "previous", "zero")
                val data = if (numbered) ByteBuffer.allocate(4).putInt(index).array() else byteArrayOf()
                replies.addLast(G3Flasher.buildFrame(9, data))
            }
            val tx = object : FlashHidTransport {
                override fun writeReport(report65: ByteArray) {
                    if (packets < blocks * 16) {
                        packets++
                        if (packets == 47 && fault == "fragment") ack(1)
                        if (packets % 16 == 0) {
                            if (blocks < 3 || fault == "ok") ack(blocks - 1)
                            if (blocks == 2 && fault == "duplicate") ack(1)
                            if (blocks == 3 && fault == "previous") ack(1)
                            if (blocks == 3 && fault == "zero") ack(0)
                        }
                        return
                    }
                    when (G3Flasher.parseResponse(report65)?.first) {
                        G3Flasher.CMD_PROBE -> replies.addLast(G3Flasher.buildFrame(0xA1, "iT30ProS".toByteArray()))
                        G3Flasher.CMD_PREPARE -> replies.addLast(G3Flasher.buildFrame(1))
                        G3Flasher.CMD_START -> replies.addLast(G3Flasher.buildFrame(3))
                        G3Flasher.CMD_BLOCK_V2 -> if (++blocks == 3 && fault == "header") ack(1)
                    }
                }
                override fun readReport(timeoutMs: Int) = replies.removeFirstOrNull() ?: byteArrayOf()
                override fun close() {}
            }
            val result = runCatching {
                G3Flasher(tx).flash(fw, true, "iT30ProS", progressCb = { stage, n, _, _ ->
                    if (stage == "write") confirmed = n
                    if (stage == "done") done = true
                })
            }
            assertEquals(fault, fault == "ok", result.isSuccess)
            if (fault != "ok") assertTrue(fault, result.exceptionOrNull() is G3ProtocolError)
            assertEquals(fault, fault == "ok", done)
            assertEquals(fault, if (done) 2500 else 2048, confirmed)
            assertEquals(fault, when (fault) {
                "duplicate" -> 32
                "header", "fragment" -> 47
                else -> 48
            }, packets)
        }
    }

    @Test fun legacyChecksTheBankAndLowByteOrKeepsTheSetupStatus() {
        val bytes = ByteArray(259 * 1024)
        val fw = FirmwareProbe.FirmwareInfo("G3", "G3_RAW_BIN", "legacy.bin", bytes.size, bytes.size,
            "", "", true, payload = bytes)
        for (variant in listOf("fixed", "changed", "bank", "flat", "wrong-index", "wrong-bank")) {
            val status = "Go".toByteArray()
            var reply = byteArrayOf()
            var remaining = 0
            var block = -1
            var confirmed = 0
            val tx = object : FlashHidTransport {
                override fun writeReport(report65: ByteArray) {
                    if (remaining > 0) {
                        if (--remaining == 0) {
                            val fixed = variant == "fixed" || variant == "changed" && block < 257
                            val flat = variant == "flat" || variant == "wrong-bank" && block == 257
                            val index = if (variant == "wrong-index" && block == 257) 0 else block
                            val op = if (flat || block < 256) 5 else 0x15
                            reply = G3Flasher.buildFrame(op, if (fixed) status else byteArrayOf(index.toByte()))
                        }
                        return
                    }
                    val op = G3Flasher.parseResponse(report65)?.first ?: return
                    when (op) {
                        G3Flasher.CMD_PROBE -> return
                        G3Flasher.CMD_PREPARE, G3Flasher.CMD_START -> reply = G3Flasher.buildFrame(op + 1, status)
                        else -> {
                            block++
                            remaining = 16
                            assertEquals(if (block < 256) 4 else 0x14, op)
                            assertEquals(block.toByte(), report65[4])
                        }
                    }
                }
                override fun readReport(timeoutMs: Int) = reply.also { reply = byteArrayOf() }
                override fun close() {}
            }
            val result = runCatching {
                G3Flasher(tx).flash(fw, false, progressCb = { stage, n, _, _ -> if (stage == "write") confirmed = n })
            }
            val success = variant in listOf("fixed", "bank", "flat")
            assertEquals(variant, success, result.isSuccess)
            if (!success) assertTrue(variant, result.exceptionOrNull() is G3ProtocolError)
            assertEquals(variant, if (success) bytes.size else 257 * 1024, confirmed)
            assertEquals(variant, if (success) 258 else 257, block)
        }
    }

    @Test fun hidNeverSendsAnotherFrameAfterStopOrBadAck() {
        val name = "iT30ProS_V1.08.bin"
        val bytes = ByteBuffer.allocate(2500).order(ByteOrder.LITTLE_ENDIAN)
            .putInt(0x20010000).putInt(0x08003001).array()
        val fw = FirmwareProbe.inspect(FirmwareProbe.packG3V2Container(bytes, name), name)
        for (fault in listOf("sync", "erase", "prepare-ack", "wrong", "start", "header", "packet", "interrupt")) {
            val frames = mutableListOf<String>()
            var stopped = false
            var ack: Int? = null
            var late = 0
            val tx = object : FlashHidTransport {
                override fun writeReport(report65: ByteArray) {
                    if (stopped) late++
                    val op = when (G3Flasher.parseResponse(report65)?.first) {
                        G3Flasher.CMD_PROBE -> { ack = 0xA1; return }
                        G3Flasher.CMD_PREPARE -> { ack = if (fault == "wrong") 3 else 1; "prepare" }
                        G3Flasher.CMD_START -> { ack = 3; "start" }
                        G3Flasher.CMD_BLOCK_V2 -> "header"
                        else -> if (frames.isEmpty()) "sync" else "packet"
                    }
                    frames.add(op)
                    if (fault == op) stopped = true
                    if (fault == "interrupt" && op == "sync") Thread.currentThread().interrupt()
                }
                override fun readReport(timeoutMs: Int): ByteArray {
                    val resp = ack ?: return byteArrayOf()
                    ack = null
                    if (fault == "prepare-ack" && resp == 1) stopped = true
                    return G3Flasher.buildFrame(resp, "iT30ProS".toByteArray())
                }
                override fun close() {}
            }
            val stages = mutableListOf<String>()
            try {
                val result = runCatching {
                    G3Flasher(tx).flash(fw, true, "iT30ProS", progressCb = { s, _, _, _ ->
                        stages.add(s)
                        if (fault == "erase" && s == "erase") stopped = true
                    }) { stopped }
                }
                assertTrue(fault, result.isFailure)
                assertFalse("done" in stages)
                assertEquals(0, late)
                val n = when (fault) {
                    "sync", "interrupt", "erase" -> 1
                    "wrong", "prepare-ack" -> 2
                    "start" -> 3
                    "header" -> 4
                    else -> 5
                }
                assertEquals(fault, listOf("sync", "prepare", "start", "header", "packet").take(n), frames)
            } finally {
                Thread.interrupted()
            }
        }
    }
}
