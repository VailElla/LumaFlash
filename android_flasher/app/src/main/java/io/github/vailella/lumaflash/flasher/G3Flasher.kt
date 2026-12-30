package io.github.vailella.lumaflash.flasher

import io.github.vailella.lumaflash.V100Image

import java.nio.ByteBuffer
import java.nio.ByteOrder

class G3ProtocolError(message: String, cause: Throwable? = null) : RuntimeException(message, cause)

/**
 * Godox G3 (STM32 / AT32 USB HID IAP) 刷写状态机。
 *
 * 刷写前与传输中的保护：
 * - 开刷前对真实 HID 句柄实时 A0 -> A1 握手复核（拒绝 V2.0 误降级为 Legacy / 换线错机）
 * - V2.0 硬件设备 ID 与固件容器名/文件名默认主干匹配，手动选版可覆盖
 * - 50ms 预同步稳定延时、动态擦除超时、2s 进度心跳与分片取消
 */
class G3Flasher(private val tx: HidTransport) {

    companion object {
        const val REPORT_SIZE = 65
        const val BLOCK_SIZE = 1024
        const val CMD_PREPARE = 0x00
        const val CMD_START = 0x02
        const val CMD_BLOCK_LEGACY = 0x04
        const val CMD_BLOCK_V2 = 0x08
        const val CMD_PROBE = 0xA0
        const val RESP_PROBE_V2 = 0xA1
        private const val ACK_PREPARE = 0x01
        private const val ACK_START = 0x03
        private const val ACK_BLOCK_LEGACY = 0x05
        private const val ACK_BLOCK_V2 = 0x09

        fun buildFrame(cmd: Int, payload: ByteArray = ByteArray(0)): ByteArray {
            require(payload.size <= 57) { "G3 payload 长度超过 57B: ${payload.size}" }
            val buf = ByteArray(REPORT_SIZE)
            buf[0] = 0x00
            buf[1] = 0xAA.toByte()
            buf[2] = 0x55
            buf[3] = (cmd and 0xFF).toByte()
            if (payload.isNotEmpty()) {
                System.arraycopy(payload, 0, buf, 4, payload.size)
            }
            var sum = 0L
            for (i in 1 until 61) sum += (buf[i].toInt() and 0xFF)
            ByteBuffer.wrap(buf, 61, 4).order(ByteOrder.BIG_ENDIAN).putInt((sum and 0xFFFFFFFFL).toInt())
            return buf
        }

        fun parseResponse(raw: ByteArray): Pair<Int, ByteArray>? {
            if (raw.isEmpty()) return null
            val off = when {
                raw.size == 65 && raw[0] == 0x00.toByte() && raw[1] == 0xAA.toByte() && raw[2] == 0x55.toByte() -> 1
                raw.size == 64 && raw[0] == 0xAA.toByte() && raw[1] == 0x55.toByte() -> 0
                else -> return null
            }
            var expected = 0L
            for (i in 0 until 60) expected += (raw[off + i].toInt() and 0xFF)
            val actual = ByteBuffer.wrap(raw, off + 60, 4).order(ByteOrder.BIG_ENDIAN).int.toLong() and 0xFFFFFFFFL
            if (actual != (expected and 0xFFFFFFFFL)) return null
            val respCmd = raw[off + 2].toInt() and 0xFF
            val payload = raw.copyOfRange(off + 3, off + 60)
            return respCmd to payload
        }

        fun padBlock(chunk: ByteArray): ByteArray {
            if (chunk.size == BLOCK_SIZE) return chunk
            require(chunk.size <= BLOCK_SIZE) { "块长度超过 1024B: ${chunk.size}" }
            val out = ByteArray(BLOCK_SIZE) { 0xFF.toByte() }
            System.arraycopy(chunk, 0, out, 0, chunk.size)
            return out
        }

        fun buildBlockHeader(blockIdx: Int, totalBlocks: Int, block1024: ByteArray, v2Mode: Boolean): ByteArray {
            require(block1024.size == BLOCK_SIZE) { "block1024 必须为 1024B" }
            var blkSum = 0L
            for (b in block1024) blkSum += (b.toInt() and 0xFF)
            return if (v2Mode) {
                val payload = ByteBuffer.allocate(8).order(ByteOrder.BIG_ENDIAN)
                    .putInt(blockIdx)
                    .putInt((blkSum and 0xFFFFFFFFL).toInt())
                    .array()
                buildFrame(CMD_BLOCK_V2, payload)
            } else {
                val cmd = if (totalBlocks > 0xFF) {
                    CMD_BLOCK_LEGACY or ((blockIdx ushr 4) and 0xF0)
                } else {
                    CMD_BLOCK_LEGACY
                }
                val payload = ByteBuffer.allocate(5).order(ByteOrder.BIG_ENDIAN)
                    .put((blockIdx and 0xFF).toByte())
                    .putInt((blkSum and 0xFFFFFFFFL).toInt())
                    .array()
                buildFrame(cmd, payload)
            }
        }

        private fun parseDeviceId(payload: ByteArray): String {
            val end = (0 until minOf(32, payload.size)).firstOrNull { payload[it] == 0.toByte() }
                ?: minOf(32, payload.size)
            val id = try {
                payload.decodeToString(0, end, throwOnInvalidSequence = true)
            } catch (_: java.nio.charset.CharacterCodingException) {
                return ""
            }
            // Invalid A1 replies still identify V2, never Legacy. Do not normalize bad bytes into a model.
            if (!id.safeDisplayText() || id.count { it in 'A'..'Z' || it in 'a'..'z' || it in '0'..'9' } < 2) {
                return ""
            }
            return id.trim()
        }

        private fun nowMs() = System.nanoTime() / 1_000_000L

        private fun checkActive(cancelCheck: (() -> Boolean)?) {
            if (Thread.currentThread().isInterrupted || cancelCheck?.invoke() == true) {
                throw G3ProtocolError("G3 刷写已中止")
            }
        }

        private fun checkLateProbe(id: String, payload: ByteArray) {
            if (id.isEmpty() || !id.equals(parseDeviceId(payload), ignoreCase = true)) {
                throw G3ProtocolError("G3 迟到的 A1 回包与已锁定的协议或型号冲突")
            }
        }

        private fun drainRx(tx: HidTransport, cancelCheck: (() -> Boolean)?, lockedId: String? = null) {
            repeat(16) {
                checkActive(cancelCheck)
                val raw = tx.readReport(10)
                if (raw.isEmpty()) return
                if (lockedId != null && raw.any { it != 0.toByte() }) {
                    val parsed = parseResponse(raw)
                    if (parsed?.first != RESP_PROBE_V2) throw G3ProtocolError("G3 擦除前收到异常回包")
                    checkLateProbe(lockedId, parsed.second)
                }
            }
            throw TransportError("G3 无法排空旧回包，请重新连接设备")
        }

        fun probeDevice(
            tx: HidTransport, timeoutMs: Int = 480, retries: Int = 2, cancelCheck: (() -> Boolean)? = null
        ): Pair<Boolean, String> {
            // The last scan sends two A0s, so even a well-formed queued A1 can be stale.
            drainRx(tx, cancelCheck)
            val frame = buildFrame(CMD_PROBE)
            val rounds = maxOf(1, retries)
            val perRoundMs = maxOf(100, timeoutMs / rounds)
            for (rnd in 0 until rounds) {
                var reportedId: String? = null
                repeat(if (rnd == 0) 2 else 1) {
                    checkActive(cancelCheck)
                    tx.writeReport(frame)
                }
                val deadline = nowMs() + perRoundMs
                while (nowMs() < deadline) {
                    checkActive(cancelCheck)
                    val rem = maxOf(10, (deadline - nowMs()).toInt())
                    val raw = tx.readReport(minOf(rem, 80))
                    if (raw.isEmpty()) continue
                    val parsed = parseResponse(raw)
                    if (parsed?.first == RESP_PROBE_V2) {
                        val id = parseDeviceId(parsed.second)
                        if (reportedId != null && !reportedId.equals(id, ignoreCase = true)) {
                            throw G3ProtocolError("G3 同轮 A1 握手返回的型号冲突，请重新连接设备")
                        }
                        if (reportedId == null) reportedId = id
                    } else if (raw.any { it != 0.toByte() }) {
                        throw G3ProtocolError("G3 握手回包异常，请重连后重新扫描")
                    }
                }
                // The first round sends two probes. Consume the whole reply window before locking the ID.
                if (reportedId != null) return true to reportedId
            }
            return false to ""
        }
    }

    private fun waitAck(
        stepName: String,
        expectedAck: Int,
        deviceId: String,
        timeoutMs: Long = 10_000L,
        pollMs: Int = 400,
        cancelCheck: (() -> Boolean)? = null,
        heartbeatCb: ((Long) -> Unit)? = null,
        alternateAck: Int? = null
    ): Int {
        val t0 = nowMs()
        val deadline = t0 + timeoutMs
        var lastHb = t0
        var lastUnparsed: ByteArray? = null
        while (nowMs() < deadline) {
            checkActive(cancelCheck)
            val now = nowMs()
            if (heartbeatCb != null && now - lastHb >= 2000L) {
                lastHb = now
                heartbeatCb((now - t0) / 1000L)
            }
            val rem = maxOf(15L, deadline - now)
            val raw = try {
                tx.readReport(minOf(rem.toInt(), maxOf(50, pollMs)))
            } catch (e: TransportError) {
                throw G3ProtocolError("G3 $stepName 等待 ACK 时通信中断（${e.message}）", e)
            }
            checkActive(cancelCheck)
            if (raw.isEmpty()) continue
            val parsed = parseResponse(raw)
            if (parsed == null) {
                if (raw.any { it != 0.toByte() }) lastUnparsed = raw.copyOf(minOf(16, raw.size))
                continue
            }
            if (parsed.first == RESP_PROBE_V2) {
                checkLateProbe(deviceId, parsed.second)
                continue
            }
            if (parsed.first != expectedAck && parsed.first != alternateAck) {
                throw G3ProtocolError("G3 $stepName 收到错误 ACK（应为 0x${expectedAck.toString(16)}，" +
                    "收到 0x${parsed.first.toString(16)}）")
            }
            return parsed.first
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
        val payload = fw.payload
        val totalBytes = payload.size
        val single = fw.v100Single || V100Image.detected(payload)
        if (single && (!fw.valid || fw.g3IsV2Container || fw.protocol != "G3" ||
                !V100Image.valid(payload) || FirmwareProbe.sha256Hex(payload) != fw.sha256)) {
            throw G3ProtocolError(V100Image.DAMAGED)
        }
        if (!fw.valid || fw.protocol != "G3" || fw.armVectorOk != true || totalBytes <= 0) {
            throw G3ProtocolError("G3 固件校验未通过")
        }

        progressCb?.invoke("init", 0, totalBytes, "正在开刷前实时复核 G3 协议与硬件型号 ID (A0 握手)...")
        val (liveV2, liveIdRaw) = probeDevice(tx, timeoutMs = 480, retries = 2, cancelCheck = cancelCheck)
        val liveId = liveIdRaw.trim()
        val expId = expectedDeviceId.trim()
        if (single && (expectedV2 == true || liveV2)) throw G3ProtocolError("V100 单触点需要 G3 Legacy。")

        if (expectedV2 == false && liveV2) {
            throw G3ProtocolError("硬件实时复核冲突：此前为 Legacy，但当前接入了 G3 V2.0 设备 ('$liveId')！已中止。")
        }
        if (expectedV2 == true && !liveV2) {
            throw G3ProtocolError("硬件实时复核失败：预期为 G3 V2.0 ('$expId')，但 A0 握手无响应，已拒绝降级按 Legacy 写入！")
        }
        if (liveV2 && liveId.isEmpty()) {
            throw G3ProtocolError("G3 V2.0 实时握手未返回有效型号 ID，请重新扫描")
        }
        if (liveV2 && expId.isNotEmpty() && !liveId.equals(expId, ignoreCase = true)) {
            throw G3ProtocolError("设备已更换：预期 '$expId'，实测 '$liveId'，已中止刷写。")
        }

        val v2Mode = liveV2
        val devId = liveId

        if (v2Mode && !force) {
            if (devId.isEmpty() || !FirmwareProbe.g3DeviceIdMatchesFirmware(devId, fw)) {
                throw G3ProtocolError(
                    "G3 V2.0 设备 ID '${devId.ifEmpty { "未知" }}' 与固件 '${fw.g3ContainerName.ifEmpty { fw.filename }}' 主干不匹配，已阻止写入。"
                )
            }
        } else if (!v2Mode && !FirmwareProbe.isG3RawImage(fw)) {
            throw G3ProtocolError(
                "固件 '${fw.filename}' 为 G3 V2.0 容器，但实测设备未响应 V2.0 握手（表现为 Legacy），已拒绝降级写入。"
            )
        }

        val totalBlocks = (totalBytes + BLOCK_SIZE - 1) / BLOCK_SIZE
        if (!v2Mode && totalBlocks > 4096) {
            throw G3ProtocolError("G3 Legacy 协议块号上限 4096 块 (4 MiB)，当前需 $totalBlocks 块")
        }

        val protoLabel = if (v2Mode) "G3 V2.0 (${devId.ifEmpty { "A1" }})" else "G3 Legacy"
        progressCb?.invoke("init", 0, totalBytes, "已锁定 $protoLabel · $totalBytes 字节（共 $totalBlocks 块）")

        fun send(report: ByteArray, step: String) {
            checkActive(cancelCheck)
            try {
                tx.writeReport(report)
            } catch (e: TransportError) {
                throw G3ProtocolError("G3 $step 通信中断（${e.message}）", e)
            }
        }

        // 预同步 65B 全 0 报告 + 50ms 稳定延时
        send(ByteArray(REPORT_SIZE), "预同步")
        Thread.sleep(50)
        drainRx(tx, cancelCheck, devId)

        // cmd=0x00 准备/擦除（动态 45s~82s 超时，兼容 iT30Pro / iT32 / V100 / X3Pro 大容量 Flash 擦除）
        val eraseTimeoutMs = maxOf(45_000L, 25_000L + totalBlocks * 30L)
        progressCb?.invoke("erase", 0, totalBytes, "发送擦除指令 (cmd=0x00，最长等待 ${eraseTimeoutMs / 1000}s)...")
        send(buildFrame(CMD_PREPARE), "准备擦除")
        waitAck(
            stepName = "准备/擦除 (cmd=0x00)",
            expectedAck = ACK_PREPARE,
            deviceId = devId,
            timeoutMs = eraseTimeoutMs,
            pollMs = 500,
            cancelCheck = cancelCheck,
            heartbeatCb = { sec ->
                progressCb?.invoke("erase", 0, totalBytes, "设备正在擦除 Flash，请勿断开 OTG（已等待 ${sec}s）...")
            }
        )

        // cmd=0x02 开始写入
        progressCb?.invoke("erase", 0, totalBytes, "擦除完成，发送开始传输指令 (cmd=0x02)...")
        send(buildFrame(CMD_START), "启动传输")
        waitAck("启动传输 (cmd=0x02)", ACK_START, devId, timeoutMs = 12_000L, cancelCheck = cancelCheck)

        // 逐 1024B 块发送
        val pkt65 = ByteArray(REPORT_SIZE)
        var legacyBankEcho: Boolean? = null
        for (blkIdx in 0 until totalBlocks) {
            checkActive(cancelCheck)
            val startOff = blkIdx * BLOCK_SIZE
            val endOff = minOf(totalBytes, startOff + BLOCK_SIZE)
            val block1024 = padBlock(payload.copyOfRange(startOff, endOff))
            val hdr = buildBlockHeader(blkIdx, totalBlocks, block1024, v2Mode)

            send(hdr, "第 ${blkIdx + 1}/$totalBlocks 块头")
            for (sub in 0 until 16) {
                pkt65[0] = 0x00
                System.arraycopy(block1024, sub * 64, pkt65, 1, 64)
                send(pkt65, "第 ${blkIdx + 1}/$totalBlocks 块，第 ${sub + 1}/16 分片")
            }

            // Legacy block 256 is the first where 05 and (header | 1) differ.
            // Learn the convention once, never accept another bank's reply.
            val paired = (hdr[3].toInt() and 0xff) or 1
            val expected = when {
                v2Mode -> ACK_BLOCK_V2
                legacyBankEcho == true -> paired
                else -> ACK_BLOCK_LEGACY
            }
            val learnBank = !v2Mode && blkIdx == 256
            val ack = waitAck("第 ${blkIdx + 1}/$totalBlocks 块", expected, devId,
                cancelCheck = cancelCheck, alternateAck = if (learnBank) paired else null)
            if (learnBank) legacyBankEcho = ack == paired
            progressCb?.invoke(
                "write",
                endOff,
                totalBytes,
                "正在写入 $protoLabel (${blkIdx + 1}/$totalBlocks 块 · $endOff/$totalBytes 字节)"
            )
        }

        checkActive(cancelCheck)
        progressCb?.invoke("done", totalBytes, totalBytes, "$protoLabel 刷写完成（$totalBytes 字节）！")
    }
}
