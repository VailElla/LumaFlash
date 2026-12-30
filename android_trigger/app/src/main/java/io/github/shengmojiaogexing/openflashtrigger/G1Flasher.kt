package io.github.shengmojiaogexing.openflashtrigger

class G1ProtocolError(message: String, cause: Throwable? = null) : RuntimeException(message, cause)

class G1Flasher(
    private val tx: FlashDfuTransport,
    private val iface: Int = 0
) {
    companion object {
        const val DFU_DNLOAD = 0x01
        const val DFU_UPLOAD = 0x02
        const val DFU_GETSTATUS = 0x03
        const val DFU_CLRSTATUS = 0x04
        const val DFU_ABORT = 0x06
        const val STATE_DFU_IDLE = 2
        const val STATE_DFU_DNBUSY = 4
        const val STATE_DFU_DNLOAD_IDLE = 5
        const val STATE_DFU_ERROR = 10
        const val MAX_BLOCK_SIZE = 0x400

        val ATMEL_XMEGA_FOOTER = byteArrayOf(
            0x00, 0x00, 0x00, 0x00,
            0x10, 0x44, 0x46, 0x55,
            0x01, 0x10,
            0xFF.toByte(), 0xFF.toByte(), 0xFF.toByte(), 0xFF.toByte(), 0xFF.toByte(), 0xFF.toByte()
        )

        fun buildXmegaFlashPacket(startAddr16: Int, chunk: ByteArray): ByteArray {
            require(chunk.size in 1..MAX_BLOCK_SIZE)
            val endAddr16 = startAddr16 + chunk.size - 1
            require(endAddr16 <= 0xFFFF)
            val headerLen = 0x40 + (startAddr16 and 0x3F)
            val out = ByteArray(headerLen + chunk.size + ATMEL_XMEGA_FOOTER.size)
            out[0] = 0x01
            out[1] = 0x00
            out[2] = ((startAddr16 ushr 8) and 0xFF).toByte()
            out[3] = (startAddr16 and 0xFF).toByte()
            out[4] = ((endAddr16 ushr 8) and 0xFF).toByte()
            out[5] = (endAddr16 and 0xFF).toByte()
            System.arraycopy(chunk, 0, out, headerLen, chunk.size)
            System.arraycopy(ATMEL_XMEGA_FOOTER, 0, out, headerLen + chunk.size, ATMEL_XMEGA_FOOTER.size)
            return out
        }

        fun buildSelectMemoryUnit(unit: Int = 0): ByteArray = byteArrayOf(0x06, 0x03, 0x00, (unit and 0xFF).toByte())
        fun buildSelectPage(page: Int): ByteArray = byteArrayOf(0x06, 0x03, 0x01, ((page ushr 8) and 0xFF).toByte(), (page and 0xFF).toByte())
        fun buildEraseChip(): ByteArray = byteArrayOf(0x04, 0x00, 0xFF.toByte())
        fun buildReadCmd(startAddr16: Int, length: Int): ByteArray {
            val endAddr16 = startAddr16 + length - 1
            return byteArrayOf(
                0x03, 0x00,
                ((startAddr16 ushr 8) and 0xFF).toByte(), (startAddr16 and 0xFF).toByte(),
                ((endAddr16 ushr 8) and 0xFF).toByte(), (endAddr16 and 0xFF).toByte()
            )
        }
        fun buildStartApp(): ByteArray = byteArrayOf(0x04, 0x03, 0x01, 0x00, 0x00)
    }

    private var transaction = 0
    private fun nextTx(): Int = (transaction++ and 0xFFFF)
    private fun dnload(data: ByteArray, timeoutMs: Int = 5000) {
        val sent = tx.controlOut(0x21, DFU_DNLOAD, nextTx(), iface, data, timeoutMs)
        if (sent != data.size) throw G1ProtocolError("G1 DFU 发送不完整 ($sent/${data.size})")
    }
    private fun upload(length: Int, timeoutMs: Int = 5000): ByteArray = tx.controlIn(0xA1, DFU_UPLOAD, nextTx(), iface, length, timeoutMs)

    data class DfuStatus(val status: Int, val pollMs: Int, val state: Int)

    private fun getStatus(timeoutMs: Int = 5000): DfuStatus {
        val raw = tx.controlIn(0xA1, DFU_GETSTATUS, 0, iface, 6, timeoutMs)
        if (raw.size < 6) throw G1ProtocolError("DFU_GETSTATUS 长度不足: ${raw.size}B")
        val st = raw[0].toInt() and 0xFF
        val poll = (raw[1].toInt() and 0xFF) or ((raw[2].toInt() and 0xFF) shl 8) or ((raw[3].toInt() and 0xFF) shl 16)
        return DfuStatus(st, poll, raw[4].toInt() and 0xFF)
    }

    private fun clrStatus() { tx.controlOut(0x21, DFU_CLRSTATUS, 0, iface, ByteArray(0), 2000) }
    private fun abort() { tx.controlOut(0x21, DFU_ABORT, 0, iface, ByteArray(0), 2000) }

    private fun makeIdle() {
        repeat(5) {
            val st = getStatus()
            if (st.state == STATE_DFU_IDLE && st.status == 0) return
            if (st.state == STATE_DFU_ERROR || st.status != 0) clrStatus() else abort()
        }
        val st = getStatus()
        if (st.state != STATE_DFU_IDLE || st.status != 0) throw G1ProtocolError("G1 无法进入 dfuIDLE")
    }

    private fun checkReady(message: String) {
        val st = getStatus()
        if (st.status == 0 && (st.state == STATE_DFU_IDLE || st.state == STATE_DFU_DNLOAD_IDLE)) return
        if (st.state == STATE_DFU_ERROR) clrStatus()
        throw G1ProtocolError("$message (status=${st.status}, state=${st.state})")
    }

    private fun selectMemoryUnit(unit: Int = 0) {
        dnload(buildSelectMemoryUnit(unit))
        checkReady("选择 Flash 单元失败")
    }

    private fun selectPage(page: Int) {
        dnload(buildSelectPage(page))
        checkReady("切换页 $page 失败")
    }

    private fun eraseChip(guard: FlashGuard) {
        val command = buildEraseChip()
        guard.beforeErase()
        dnload(command)
        val deadline = System.currentTimeMillis() + 20_000L
        var errRetries = 0
        while (true) {
            guard.check()
            val st = try { getStatus(5000) } catch (e: FlashTransportError) {
                errRetries++
                if (errRetries > 10 || System.currentTimeMillis() > deadline) throw G1ProtocolError("G1 擦除轮询超时", e)
                guard.pause(100); continue
            }
            if (st.status == 0 && (st.state == STATE_DFU_IDLE || st.state == STATE_DFU_DNLOAD_IDLE)) return
            if (st.state == STATE_DFU_DNBUSY && st.status in listOf(0, 9)) {
                if (System.currentTimeMillis() > deadline) throw G1ProtocolError("G1 擦除超时 (>20s)")
                guard.pause(st.pollMs.toLong().coerceIn(100L, 1000L)); continue
            }
            if (st.state == STATE_DFU_ERROR) clrStatus()
            throw G1ProtocolError("G1 擦除失败 (status=${st.status}, state=${st.state})")
        }
    }

    fun flash(
        fw: FirmwareProbe.FirmwareInfo,
        verify: Boolean = true,
        progressCb: ((stage: String, done: Int, total: Int, msg: String) -> Unit)? = null,
        cancelCheck: (() -> Boolean)? = null
    ) {
        val guard = FlashGuard(cancelCheck)
        guard.check()
        val payload = fw.payload
        val total = payload.size
        if (total <= 0) throw G1ProtocolError("G1 固件有效 payload 为空")
        val baseAddr = (fw.baseAddr ?: 0L).toInt()

        progressCb?.invoke("init", 0, total, "初始化 G1 ATxmega DFU...")
        makeIdle()
        selectMemoryUnit(0)
        progressCb?.invoke("erase", 0, total, "执行 G1 全片擦除...")
        eraseChip(guard)

        var curPage = -1
        var offset = 0
        while (offset < total) {
            guard.check()
            val absAddr = baseAddr + offset
            val page = absAddr ushr 16
            val addr16 = absAddr and 0xFFFF
            if (page != curPage) { selectPage(page); curPage = page }
            val chunkLen = minOf(MAX_BLOCK_SIZE, total - offset, 0x10000 - addr16)
            val packet = buildXmegaFlashPacket(addr16, payload.copyOfRange(offset, offset + chunkLen))
            guard.check()
            dnload(packet)
            checkReady("G1 写入失败 @0x${absAddr.toString(16)}")
            offset += chunkLen
            progressCb?.invoke("write", offset, total, "正在写入 G1 ($offset/$total B)")
        }

        if (verify) {
            curPage = -1
            var vOff = 0
            while (vOff < total) {
                guard.check()
                val absAddr = baseAddr + vOff
                val page = absAddr ushr 16
                val addr16 = absAddr and 0xFFFF
                if (page != curPage) { selectPage(page); curPage = page }
                val chunkLen = minOf(MAX_BLOCK_SIZE, total - vOff, 0x10000 - addr16)
                dnload(buildReadCmd(addr16, chunkLen), 5000)
                val readBack = upload(chunkLen, 5000)
                if (!readBack.contentEquals(payload.copyOfRange(vOff, vOff + chunkLen))) {
                    throw G1ProtocolError("G1 回读校验失败 @0x${absAddr.toString(16)}")
                }
                vOff += chunkLen
                progressCb?.invoke("verify", vOff, total, "正在校验 G1 ($vOff/$total B)")
            }
        }

        progressCb?.invoke("boot", total, total, "重启 G1 并启动固件...")
        guard.check()
        dnload(buildStartApp(), 2000)
        guard.check()
        try {
            dnload(ByteArray(0), 2000)
        } catch (_: FlashDisconnected) {
            // StartApp was accepted. The reset transfer can remove the USB device.
        }
        guard.check()
        progressCb?.invoke("done", total, total, "G1 刷写完成（$total 字节）")
    }
}
