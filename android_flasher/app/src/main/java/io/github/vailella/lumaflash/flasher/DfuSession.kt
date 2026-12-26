package io.github.vailella.lumaflash.flasher

/** One connected device and one flash attempt. Never replay a DNLOAD when its reply is lost. */
internal class DfuSession(
    private val tx: DfuControlTransport,
    private val iface: Int,
    private val protocol: String,
    private val cancelled: (() -> Boolean)?,
    private val nowMs: () -> Long = { System.nanoTime() / 1_000_000L },
    private val sleep: (Long) -> Unit = Thread::sleep
) {
    private var transaction = 0
    fun nextTransaction(): Int = transaction++ and 0xFFFF

    private fun fail(message: String, cause: Throwable? = null): Nothing {
        if (protocol == "G1") throw G1ProtocolError("G1 $message", cause)
        throw G2ProtocolError("G2 $message", cause)
    }

    fun checkActive() {
        if (Thread.currentThread().isInterrupted || cancelled?.invoke() == true) fail("刷写已中止")
    }

    fun dnload(value: Int, bytes: ByteArray, timeoutMs: Int = 5000) {
        checkActive()
        val count = tx.controlOut(0x21, 1, value, iface, bytes, timeoutMs)
        if (count != bytes.size) fail("DFU 写入不完整（$count/${bytes.size} 字节）")
    }

    fun upload(value: Int, length: Int): ByteArray {
        checkActive()
        val bytes = tx.controlIn(0xA1, 2, value, iface, length, 5000)
        checkActive()
        if (bytes.size != length) fail("回读长度不足（${bytes.size}/$length 字节）")
        return bytes
    }

    private data class Status(val code: Int, val state: Int, val pollMs: Long)

    private fun status(timeoutMs: Int): Status {
        checkActive()
        val raw = tx.controlIn(0xA1, 3, 0, iface, 6, timeoutMs)
        checkActive()
        if (raw.size != 6) fail("DFU_GETSTATUS 长度错误（${raw.size} 字节）")
        val pollMs = (raw[1].toLong() and 255) or ((raw[2].toLong() and 255) shl 8) or
            ((raw[3].toLong() and 255) shl 16)
        return Status(raw[0].toInt() and 255, raw[4].toInt() and 255, pollMs)
    }

    fun abort() {
        checkActive()
        tx.controlOut(0x21, 6, 0, iface, ByteArray(0), 2000)
    }

    private fun clearStatus() {
        checkActive()
        tx.controlOut(0x21, 4, 0, iface, ByteArray(0), 2000)
    }

    fun makeIdle() {
        repeat(5) {
            val s = status(5000)
            when {
                s.state == 2 && s.code == 0 -> return
                s.state == 10 -> clearStatus()
                s.state == 4 && protocol == "G1" && s.code == 9 ->
                    waitReady("等待上次擦除结束", erase = true, firstPollMs = s.pollMs)
                s.code != 0 -> fail("初始化失败（bStatus=${s.code}, bState=${s.state}）")
                s.state == 3 || s.state == 4 -> waitReady("初始化", firstPollMs = s.pollMs)
                else -> abort()
            }
        }
        val s = status(5000)
        if (s.state != 2 || s.code != 0) fail("无法进入 dfuIDLE（状态 ${s.state}，错误码 ${s.code}）")
    }

    /** Poll only GETSTATUS. A successful bStatus alone does not mean the device is ready. */
    fun waitReady(
        action: String,
        erase: Boolean = false,
        timeoutMs: Long = if (erase && protocol == "G1") 20_000L else 15_000L,
        firstPollMs: Long = 0L
    ) {
        val deadline = nowMs() + timeoutMs
        var errors = 0
        var delay = firstPollMs
        val retries = when {
            protocol == "G2" -> 2
            erase -> 10
            else -> 0
        }
        while (true) {
            // Slice even a corrupt 24-bit bwPollTimeout, so unplug/cancel stays responsive.
            while (delay > 0) {
                checkActive()
                val remaining = deadline - nowMs()
                if (remaining <= 0) fail("$action 超时")
                val step = minOf(50L, remaining, delay)
                sleep(step)
                delay -= step
            }
            val remaining = deadline - nowMs()
            if (remaining <= 0) fail("$action 超时")
            val s = try {
                status(minOf(remaining, 5000L).toInt())
            } catch (e: TransportError) {
                checkActive()
                if (e is UsbDisconnected || ++errors > retries) fail("$action 通信中断（${e.message}）", e)
                delay = 100L
                continue
            }
            errors = 0
            if (nowMs() >= deadline) fail("$action 超时")
            if (s.code == 0 && (s.state == 2 || s.state == 5)) return
            val atmelEraseBusy = protocol == "G1" && erase && s.state == 4 && s.code == 9
            if (atmelEraseBusy || s.code == 0 && (s.state == 3 || s.state == 4)) {
                delay = maxOf(if (erase) 50L else 5L, s.pollMs)
                continue
            }
            if (s.state == 10) clearStatus()
            fail("$action 失败（bStatus=${s.code}, bState=${s.state}）")
        }
    }

    /** After a successful zero-length G2 DNLOAD, the device may reset during GETSTATUS. */
    fun finishManifest() {
        val result = try {
            status(2000)
        } catch (_: UsbDisconnected) {
            return
        }
        if (result.code != 0 || result.state !in setOf(2, 5, 6, 7, 8)) {
            fail("启动失败（bStatus=${result.code}, bState=${result.state}）")
        }
    }
}
