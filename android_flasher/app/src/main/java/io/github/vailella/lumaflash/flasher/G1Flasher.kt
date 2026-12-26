package io.github.vailella.lumaflash.flasher

class G1ProtocolError(message: String, cause: Throwable? = null) : RuntimeException(message, cause)

/**
 * Godox G1 (Atmel XMEGA USB DFU / FLIP v2) 刷写状态机。
 */
class G1Flasher(
    private val tx: DfuControlTransport,
    private val iface: Int = tx.interfaceId
) {
    companion object {
        const val DFU_DNLOAD = 0x01
        const val DFU_UPLOAD = 0x02
        const val DFU_GETSTATUS = 0x03
        const val DFU_CLRSTATUS = 0x04
        const val DFU_ABORT = 0x06

        const val STATE_DFU_IDLE = 2
        const val STATE_DFU_DNLOAD_SYNC = 3
        const val STATE_DFU_DNBUSY = 4
        const val STATE_DFU_DNLOAD_IDLE = 5
        const val STATE_DFU_ERROR = 10

        const val MAX_BLOCK_SIZE = 0x400

        val ATMEL_XMEGA_FOOTER = byteArrayOf(
            0x00, 0x00, 0x00, 0x00,
            0x10, 0x44, 0x46, 0x55, // 0x10, 'D', 'F', 'U'
            0x01, 0x10,
            0xFF.toByte(), 0xFF.toByte(), 0xFF.toByte(), 0xFF.toByte(), 0xFF.toByte(), 0xFF.toByte()
        )

        fun buildXmegaFlashPacket(startAddr16: Int, chunk: ByteArray): ByteArray {
            require(chunk.size in 1..MAX_BLOCK_SIZE) { "G1 写块长度非法: ${chunk.size}" }
            val endAddr16 = startAddr16 + chunk.size - 1
            require(startAddr16 in 0..0xFFFF && endAddr16 <= 0xFFFF) { "G1 写块不得跨 64KB 页边界 (start=0x${startAddr16.toString(16)}, len=${chunk.size})" }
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

        fun buildSelectMemoryUnit(unit: Int = 0): ByteArray =
            byteArrayOf(0x06, 0x03, 0x00, (unit and 0xFF).toByte())

        fun buildSelectPage(page: Int): ByteArray =
            byteArrayOf(0x06, 0x03, 0x01, ((page ushr 8) and 0xFF).toByte(), (page and 0xFF).toByte())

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

    fun flash(
        fw: FirmwareProbe.FirmwareInfo,
        verify: Boolean = true,
        progressCb: ((stage: String, done: Int, total: Int, msg: String) -> Unit)? = null,
        cancelCheck: (() -> Boolean)? = null
    ) {
        val payload = fw.payload
        val total = payload.size
        val base = fw.baseAddr
        if (!fw.valid || fw.protocol != "G1" || fw.formatId != "G1_FRI" || total == 0 ||
            base == null || base !in 0L until FirmwareProbe.G1_APPLICATION_END.toLong() ||
            base + total > FirmwareProbe.G1_APPLICATION_END) {
            throw G1ProtocolError("G1 固件无效或超出应用区")
        }
        val baseAddr = base.toInt()
        val dfu = DfuSession(tx, iface, "G1", cancelCheck)
        fun send(data: ByteArray, action: String, erase: Boolean = false) {
            dfu.dnload(dfu.nextTransaction(), data)
            dfu.waitReady(action, erase = erase)
        }

        progressCb?.invoke("init", 0, total, "正在初始化 G1 ATxmega DFU 状态机...")
        dfu.makeIdle()
        send(buildSelectMemoryUnit(0), "选择 Flash 存储单元")

        progressCb?.invoke("erase", 0, total, "正在执行 G1 全片擦除...")
        send(buildEraseChip(), "全片擦除", erase = true)

        var curPage = -1
        var offset = 0
        while (offset < total) {
            dfu.checkActive()
            val absAddr = baseAddr + offset
            val page = absAddr ushr 16
            val addr16 = absAddr and 0xFFFF
            if (page != curPage) {
                send(buildSelectPage(page), "切换 64 KiB 页 $page")
                curPage = page
            }
            val pageRem = 0x10000 - addr16
            val chunkLen = minOf(MAX_BLOCK_SIZE, total - offset, pageRem)
            val chunk = payload.copyOfRange(offset, offset + chunkLen)
            send(buildXmegaFlashPacket(addr16, chunk), "写入地址 0x${absAddr.toString(16)}")
            offset += chunkLen
            progressCb?.invoke("write", offset, total, "正在写入 G1 Flash ($offset/$total 字节)")
        }

        if (verify) {
            progressCb?.invoke("verify", 0, total, "正在回读校验 G1 Flash...")
            curPage = -1
            var vOff = 0
            while (vOff < total) {
                dfu.checkActive()
                val absAddr = baseAddr + vOff
                val page = absAddr ushr 16
                val addr16 = absAddr and 0xFFFF
                if (page != curPage) {
                    send(buildSelectPage(page), "切换 64 KiB 页 $page")
                    curPage = page
                }
                val pageRem = 0x10000 - addr16
                val chunkLen = minOf(MAX_BLOCK_SIZE, total - vOff, pageRem)
                dfu.dnload(dfu.nextTransaction(), buildReadCmd(addr16, chunkLen))
                val readBack = dfu.upload(dfu.nextTransaction(), chunkLen)
                val expected = payload.copyOfRange(vOff, vOff + chunkLen)
                if (!readBack.contentEquals(expected)) {
                    throw G1ProtocolError("G1 回读校验不匹配！地址 0x${absAddr.toString(16)} 处字节不一致")
                }
                vOff += chunkLen
                progressCb?.invoke("verify", vOff, total, "正在回读校验 G1 ($vOff/$total 字节)")
            }
        }

        progressCb?.invoke("boot", total, total, "正在重启 G1 设备并启动新固件...")
        dfu.dnload(dfu.nextTransaction(), buildStartApp(), 2000)
        dfu.checkActive()
        // A reset disconnect is expected only after the start command was accepted.
        progressCb?.invoke("reset", total, total, "G1 已接收启动命令，正在复位…")
        try {
            dfu.dnload(dfu.nextTransaction(), ByteArray(0), 2000)
        } catch (_: UsbDisconnected) {
            // The device may leave DFU while processing this zero-length transfer.
        }
        progressCb?.invoke("done", total, total, "G1 刷写完成（$total 字节）")
    }
}
