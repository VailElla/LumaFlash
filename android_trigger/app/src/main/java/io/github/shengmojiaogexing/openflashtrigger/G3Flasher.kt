package io.github.shengmojiaogexing.openflashtrigger

import io.github.vailella.lumaflash.V100Image

import java.nio.ByteBuffer
import java.nio.ByteOrder

class G3ProtocolError(message: String, cause: Throwable? = null) : RuntimeException(message, cause)

class G3Flasher(private val tx: FlashHidTransport) {

    companion object {
        const val REPORT_SIZE = 65
        const val BLOCK_SIZE = 1024
        const val CMD_PREPARE = 0x00
        const val CMD_START = 0x02
        const val CMD_BLOCK_LEGACY = 0x04
        const val CMD_BLOCK_V2 = 0x08
        const val CMD_PROBE = 0xA0
        const val RESP_PROBE_V2 = 0xA1

        fun buildFrame(cmd: Int, payload: ByteArray = ByteArray(0)): ByteArray {
            require(payload.size <= 57)
            val buf = ByteArray(REPORT_SIZE)
            buf[0] = 0x00; buf[1] = 0xAA.toByte(); buf[2] = 0x55; buf[3] = (cmd and 0xFF).toByte()
            if (payload.isNotEmpty()) System.arraycopy(payload, 0, buf, 4, payload.size)
            var sum = 0L
            for (i in 1 until 61) sum += (buf[i].toInt() and 0xFF)
            ByteBuffer.wrap(buf, 61, 4).order(ByteOrder.BIG_ENDIAN).putInt((sum and 0xFFFFFFFFL).toInt())
            return buf
        }

        fun parseResponse(raw: ByteArray): Pair<Int, ByteArray>? {
            if (raw.isEmpty()) return null
            val off = when {
                raw.size >= 65 && raw[0] == 0x00.toByte() && raw[1] == 0xAA.toByte() && raw[2] == 0x55.toByte() -> 1
                raw.size >= 64 && raw[0] == 0xAA.toByte() && raw[1] == 0x55.toByte() -> 0
                else -> return null
            }
            var expected = 0L
            for (i in 0 until 60) expected += (raw[off + i].toInt() and 0xFF)
            val actual = ByteBuffer.wrap(raw, off + 60, 4).order(ByteOrder.BIG_ENDIAN).int.toLong() and 0xFFFFFFFFL
            if (actual != (expected and 0xFFFFFFFFL)) return null
            return (raw[off + 2].toInt() and 0xFF) to raw.copyOfRange(off + 3, off + 60)
        }

        fun padBlock(chunk: ByteArray): ByteArray {
            if (chunk.size == BLOCK_SIZE) return chunk
            require(chunk.size <= BLOCK_SIZE)
            val out = ByteArray(BLOCK_SIZE) { 0xFF.toByte() }
            System.arraycopy(chunk, 0, out, 0, chunk.size)
            return out
        }

        fun buildBlockHeader(blockIdx: Int, totalBlocks: Int, block1024: ByteArray, v2Mode: Boolean): ByteArray {
            var blkSum = 0L
            for (b in block1024) blkSum += (b.toInt() and 0xFF)
            return if (v2Mode) {
                val p = ByteBuffer.allocate(8).order(ByteOrder.BIG_ENDIAN).putInt(blockIdx).putInt((blkSum and 0xFFFFFFFFL).toInt()).array()
                buildFrame(CMD_BLOCK_V2, p)
            } else {
                val cmd = if (totalBlocks > 0xFF) CMD_BLOCK_LEGACY or ((blockIdx ushr 4) and 0xF0) else CMD_BLOCK_LEGACY
                val p = ByteBuffer.allocate(5).order(ByteOrder.BIG_ENDIAN).put((blockIdx and 0xFF).toByte()).putInt((blkSum and 0xFFFFFFFFL).toInt()).array()
                buildFrame(cmd, p)
            }
        }

        private fun parseDeviceId(payload57: ByteArray): String {
            val end = minOf(32, payload57.size)
            var nul = end
            for (i in 0 until end) if (payload57[i] == 0.toByte()) { nul = i; break }
            return String(payload57, 0, nul, Charsets.UTF_8).trim()
        }

        fun probeDevice(
            tx: FlashHidTransport, timeoutMs: Int = 480, retries: Int = 2,
            cancelCheck: (() -> Boolean)? = null
        ): Pair<Boolean, String> {
            val guard = FlashGuard(cancelCheck)
            // A queued A1 belongs to the previous scan. Require a fresh reply.
            drainRx(tx, guard)
            val frame = buildFrame(CMD_PROBE)
            val rounds = maxOf(1, retries)
            val perRoundMs = maxOf(100, timeoutMs / rounds)
            for (rnd in 0 until rounds) {
                repeat(if (rnd == 0) 2 else 1) {
                    guard.check()
                    tx.writeReport(frame)
                }
                val deadline = System.currentTimeMillis() + perRoundMs
                var id: String? = null
                while (System.currentTimeMillis() < deadline) {
                    guard.check()
                    val raw = tx.readReport(minOf(80, maxOf(15, (deadline - System.currentTimeMillis()).toInt())))
                    if (raw.isEmpty()) continue
                    id = probeReply(raw, id)
                }
                if (id != null) return true to id
            }
            return false to ""
        }

        private fun probeReply(raw: ByteArray, previous: String?): String {
            val response = parseResponse(raw)
            if (response?.first != RESP_PROBE_V2) throw G3ProtocolError("G3 握手回包异常或提前收到回执，请重新连接设备")
            val id = parseDeviceId(response.second)
            if (id.isEmpty() || previous != null && !previous.equals(id, ignoreCase = true)) {
                throw G3ProtocolError("G3 握手型号为空或冲突，请重新扫描")
            }
            return id
        }

        private fun drainRx(tx: FlashHidTransport, guard: FlashGuard, lockedId: String? = null, timeoutMs: Int = 10) {
            repeat(16) {
                guard.check()
                val raw = tx.readReport(timeoutMs)
                if (raw.isEmpty()) return
                if (lockedId != null) probeReply(raw, lockedId)
            }
            throw G3ProtocolError("无法排空旧回包，请重新连接设备")
        }
    }

    private fun waitAck(
        stepName: String,
        guard: FlashGuard,
        expected: Int,
        alternate: Int? = null,
        fixedStatus: ByteArray? = null,
        timeoutMs: Long = 10_000L,
        pollMs: Int = 400,
        heartbeatCb: ((Long) -> Unit)? = null
    ): Pair<Int, ByteArray> {
        val t0 = System.currentTimeMillis()
        val deadline = t0 + timeoutMs
        var lastHb = t0
        var lastUnparsed: ByteArray? = null
        while (System.currentTimeMillis() < deadline) {
            guard.check()
            val now = System.currentTimeMillis()
            if (heartbeatCb != null && now - lastHb >= 2000L) {
                lastHb = now; heartbeatCb((now - t0) / 1000L)
            }
            val raw = tx.readReport(minOf(maxOf(50, pollMs), maxOf(15L, deadline - now).toInt()))
            if (raw.isEmpty()) continue
            val parsed = parseResponse(raw)
            if (parsed == null) {
                if (raw.any { it != 0.toByte() }) lastUnparsed = raw.copyOf(minOf(16, raw.size))
                continue
            }
            guard.check()
            // Some loaders reply with the prepare opcode and a ready byte.
            if (expected == CMD_PREPARE + 1 && parsed.first == CMD_PREPARE && parsed.second[0] == 1.toByte()) {
                return parsed
            }
            if (fixedStatus != null && parsed.first == CMD_BLOCK_LEGACY + 1) {
                if (!parsed.second.contentEquals(fixedStatus)) throw G3ProtocolError("G3 $stepName 状态回执不符")
                return parsed
            }
            if (parsed.first != expected && parsed.first != alternate) {
                throw G3ProtocolError("G3 $stepName 回执错误 (${parsed.first})")
            }
            return parsed
        }
        val hint = lastUnparsed?.let { "（末次非标准回包前缀: ${it.toHexSpaced()}）" }.orEmpty()
        throw G3ProtocolError("G3 $stepName 等待设备 ACK 超时 (${timeoutMs / 1000}s)$hint")
    }

    fun flash(
        fw: FirmwareProbe.FirmwareInfo,
        expectedV2: Boolean? = null,
        expectedDeviceId: String = "",
        force: Boolean = false,
        progressCb: ((stage: String, done: Int, total: Int, msg: String) -> Unit)? = null,
        cancelCheck: (() -> Boolean)? = null
    ) {
        val guard = FlashGuard(cancelCheck)
        fun send(report: ByteArray) {
            guard.check()
            tx.writeReport(report)
        }
        val payload = fw.payload
        val totalBytes = payload.size
        val single = fw.v100Single || V100Image.detected(payload)
        if (single && (!fw.valid || fw.g3IsV2Container || fw.protocol != "G3" ||
                !V100Image.valid(payload) || FirmwareProbe.sha256Hex(payload) != fw.sha256)) {
            throw G3ProtocolError(V100Image.DAMAGED)
        }
        if (totalBytes <= 0) throw G3ProtocolError("G3 固件有效 payload 为空")

        progressCb?.invoke("init", 0, totalBytes, "开刷前实时 A0 握手复核...")
        val (liveV2, liveIdRaw) = probeDevice(tx, cancelCheck = cancelCheck)
        val liveId = liveIdRaw.trim()
        val expId = expectedDeviceId.trim()
        if (single && (expectedV2 == true || liveV2)) throw G3ProtocolError("V100 单触点需要 G3 Legacy。")

        if (expectedV2 == false && liveV2) throw G3ProtocolError("硬件复核冲突：接入了 G3 V2.0 ('$liveId')，已中止")
        if (expectedV2 == true && !liveV2) throw G3ProtocolError("硬件复核失败：预期 G3 V2.0 ('$expId')，已拒绝降级为 Legacy")
        if (liveV2 && expId.isNotEmpty() && liveId.isNotEmpty() && !liveId.equals(expId, ignoreCase = true)) {
            throw G3ProtocolError("设备已更换：预期 '$expId'，实测 '$liveId'，已中止")
        }

        val v2Mode = liveV2
        val devId = liveId.ifEmpty { expId }
        if (v2Mode && !force) {
            if (devId.isEmpty() || !FirmwareProbe.g3DeviceIdMatchesFirmware(devId, fw)) {
                throw G3ProtocolError("G3 V2.0 设备 ID '${devId.ifEmpty { "未知" }}' 与固件主干不匹配，已阻止写入。")
            }
        } else if (!v2Mode && fw.g3IsV2Container && !force) {
            throw G3ProtocolError("固件为 G3 V2.0 容器，但设备未响应 V2.0 握手，已拒绝降级写入。")
        }

        val totalBlocks = (totalBytes + BLOCK_SIZE - 1) / BLOCK_SIZE
        if (!v2Mode && totalBlocks > 4096) throw G3ProtocolError("G3 Legacy 块号超出 4096 上限")

        val protoLabel = if (v2Mode) "G3 V2.0 (${devId.ifEmpty { "A1" }})" else "G3 Legacy"
        progressCb?.invoke("init", 0, totalBytes, "锁定 $protoLabel · $totalBytes B ($totalBlocks 块)")
        drainRx(tx, guard, liveId)
        send(ByteArray(REPORT_SIZE))
        guard.pause(50)

        val eraseTimeoutMs = maxOf(45_000L, 25_000L + totalBlocks * 30L)
        progressCb?.invoke("erase", 0, totalBytes, "发送擦除指令 (cmd=0x00，最长等待 ${eraseTimeoutMs / 1000}s)...")
        drainRx(tx, guard, liveId)
        val prepare = buildFrame(CMD_PREPARE)
        guard.beforeErase()
        tx.writeReport(prepare)
        val prepared = waitAck(
            "准备/擦除 (cmd=0x00)", guard, CMD_PREPARE + 1,
            timeoutMs = eraseTimeoutMs,
            pollMs = 500,
            heartbeatCb = { sec -> progressCb?.invoke("erase", 0, totalBytes, "设备正在擦除 Flash，请勿拔线（已等 ${sec}s）...") }
        )

        progressCb?.invoke("erase", 0, totalBytes, "擦除完成，启动写入 (cmd=0x02)...")
        drainRx(tx, guard, liveId)
        send(buildFrame(CMD_START))
        val started = waitAck("启动传输 (cmd=0x02)", guard, CMD_START + 1, timeoutMs = 12_000L)
        // iT30ProS may use 05 for a fixed Go status. Bind it to both
        // setup replies in this session, as in flasher/proto_g3.py.
        val fixedStatus = started.second.takeIf {
            (!v2Mode || devId.equals("iT30ProS", ignoreCase = true)) && prepared.first == CMD_PREPARE + 1 &&
                it[0] == 'G'.code.toByte() && it[1] == 'o'.code.toByte() && it.contentEquals(prepared.second)
        }
        var v2Ack: Int? = null
        var legacyFixed = false
        var numberedAck = false

        val pkt65 = ByteArray(REPORT_SIZE)
        var bankEcho = false
        for (blkIdx in 0 until totalBlocks) {
            val startOff = blkIdx * BLOCK_SIZE
            val endOff = minOf(totalBytes, startOff + BLOCK_SIZE)
            val block1024 = padBlock(payload.copyOfRange(startOff, endOff))
            val header = buildBlockHeader(blkIdx, totalBlocks, block1024, v2Mode)
            // As in proto_g3.py, a duplicate can arrive between blocks or during
            // the next block. No ACK is valid until all 16 fragments are sent.
            drainRx(tx, guard, liveId, 1)
            send(header)
            for (sub in 0 until 16) {
                if (sub == 15) drainRx(tx, guard, liveId, 1)
                pkt65[0] = 0x00
                System.arraycopy(block1024, sub * 64, pkt65, 1, 64)
                send(pkt65)
            }
            // Legacy bootloaders either echo the bank nibble or always use 05.
            val paired = (header[3].toInt() and 0xff) or 1
            val learn = !v2Mode && blkIdx == 256
            val expected = if (v2Mode || bankEcho) paired else CMD_BLOCK_LEGACY + 1
            val (ack, echo) = waitAck("第 ${blkIdx + 1}/$totalBlocks 块", guard, expected,
                alternate = if (learn) paired else null, fixedStatus = if (v2Mode) fixedStatus else null)
            if (v2Mode) {
                if (v2Ack != null && ack != v2Ack) throw G3ProtocolError("G3 块回执类型发生变化")
                v2Ack = ack
            } else {
                if (blkIdx == 0) legacyFixed = fixedStatus != null && echo.contentEquals(fixedStatus)
                if (legacyFixed && !echo.contentEquals(fixedStatus)) throw G3ProtocolError("G3 固定状态回执发生变化")
            }
            // Empty replies are valid until a numbered reply establishes the format.
            if (!legacyFixed && !(v2Mode && ack == CMD_BLOCK_LEGACY + 1) &&
                (numberedAck || echo.any { it != 0.toByte() })) {
                numberedAck = true
                val width = if (v2Mode) 4 else 1
                if ((0 until width).any { echo[it] != header[4 + it] }) {
                    throw G3ProtocolError("G3 回执块号与当前块不符，已停止写入")
                }
            }
            if (learn) bankEcho = ack == paired
            progressCb?.invoke("write", endOff, totalBytes, "写入 $protoLabel (${blkIdx + 1}/$totalBlocks 块 · $endOff/$totalBytes B)")
        }
        guard.check()
        progressCb?.invoke("done", totalBytes, totalBytes, "$protoLabel 刷写完成（$totalBytes 字节）！")
    }
}
