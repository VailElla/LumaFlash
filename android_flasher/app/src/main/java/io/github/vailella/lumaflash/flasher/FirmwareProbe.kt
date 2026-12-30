package io.github.vailella.lumaflash.flasher

import io.github.vailella.lumaflash.V100Image

import java.io.ByteArrayInputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.MessageDigest
import java.util.Locale
import java.util.zip.CRC32

/**
 * Godox 固件格式、容器完整性与型号主干校验。
 *
 * 支持直接解析：
 * 1. `.zip` 压缩包（显式选择内部 `.fri` / `.dfu` / `.bin`）
 * 2. G1 `.fri`（ROL8(2,3,4,5) 解混淆 + 16B 头 + MD5 + Intel HEX）
 * 3. G2 `.dfu`（ST DfuSe v1.1a 容器 + 取反 IEEE CRC32）
 * 4. G3 V2.0 容器 `.bin`（payload + 16B MD5 + UTF-8 内嵌名 + u16le + AA55669977882233）
 * 5. G3 Legacy 裸 `.bin`（ARM Cortex-M 向量表镜像）
 */
object FirmwareProbe {

    val G3_CONTAINER_MAGIC = byteArrayOf(
        0xAA.toByte(), 0x55, 0x66, 0x99.toByte(),
        0x77, 0x88.toByte(), 0x22, 0x33
    )

    data class DfuElement(val address: Long, val data: ByteArray) {
        val size: Int get() = data.size
    }

    data class DfuTarget(
        val altSetting: Int,
        val name: String,
        val elements: List<DfuElement>
    )

    data class FirmwareInfo(
        val protocol: String,          // "G1" | "G2" | "G3"
        val formatId: String,          // "G1_FRI" | "G2_DFU" | "G3_CONTAINER" | "G3_RAW_BIN"
        val filename: String,
        val fileSize: Int,
        val payloadSize: Int,
        val sha256: String,
        val md5: String,
        val valid: Boolean,
        val warnings: List<String> = emptyList(),
        val errors: List<String> = emptyList(),
        val modelHint: String = "",
        val expectedVid: Int? = null,
        val expectedPid: Int? = null,
        val targetMcu: String = "",
        val baseAddr: Long? = null,
        val g3IsV2Container: Boolean = false,
        val g3ContainerName: String = "",
        val g1ArchFlag: Int? = null,
        val armVectorOk: Boolean? = null,
        val fromZip: Boolean = false,
        val zipMember: String = "",
        val target: ReleaseTarget? = null,
        val checksumVerified: Boolean = false,
        val rawBytes: ByteArray = ByteArray(0),
        val payload: ByteArray = ByteArray(0),
        val g2Targets: List<DfuTarget> = emptyList(),
        val v100Single: Boolean = false
    )

    internal const val G1_APPLICATION_END = 0x1E000
    private const val MAX_FRI_BYTES = 2 * 1024 * 1024
    private val FRI_ROTATIONS = intArrayOf(2, 3, 4, 5)
    private val NON_ALNUM_RE = Regex("[^a-z0-9]+")
    private val EXT_RE = Regex("\\.(bin|dfu|fri|zip)$", RegexOption.IGNORE_CASE)
    private val STEM_SPLIT_RE = Regex(
        "(?:[_\\-\\s]+(?:v\\d[\\d._]*|rf\\d+v\\d[\\d._]*|key[0-9a-f]{1,4}|app|container|mask|stock|patched|s[0-9a-f]{6,}|ar|wz|lumaflash)(?=$|[_\\-\\s])|[\\u4e00-\\u9fff])",
        RegexOption.IGNORE_CASE
    )
    private val X2T_BOARD_RE = Regex("(x2t[cnsfolp])z\\d+")

    fun sha256Hex(data: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(data).toHexLower()

    fun md5Bytes(data: ByteArray): ByteArray =
        MessageDigest.getInstance("MD5").digest(data)

    fun md5Hex(data: ByteArray): String = md5Bytes(data).toHexLower()

    fun calcDfuCrc32(data: ByteArray, length: Int = data.size): Long {
        val crc = CRC32()
        crc.update(data, 0, length)
        return (crc.value.inv()) and 0xFFFFFFFFL
    }

    fun decodeFriBytes(encoded: ByteArray): ByteArray {
        val out = ByteArray(encoded.size)
        for (i in encoded.indices) {
            val b = encoded[i].toInt() and 0xFF
            val r = FRI_ROTATIONS[i and 3]
            out[i] = (((b shl r) or (b ushr (8 - r))) and 0xFF).toByte()
        }
        return out
    }

    fun encodeFriBytes(plain: ByteArray): ByteArray {
        val out = ByteArray(plain.size)
        for (i in plain.indices) {
            val b = plain[i].toInt() and 0xFF
            val r = FRI_ROTATIONS[i and 3]
            out[i] = (((b ushr r) or (b shl (8 - r))) and 0xFF).toByte()
        }
        return out
    }

    fun packG3V2Container(payload: ByteArray, name: String): ByteArray {
        val nameBytes = name.toByteArray(Charsets.UTF_8)
        require(nameBytes.size in 1..0xFFFF) { "容器文件名长度非法: ${nameBytes.size}" }
        val md5 = md5Bytes(payload)
        val out = ByteArray(payload.size + 16 + nameBytes.size + 2 + 8)
        System.arraycopy(payload, 0, out, 0, payload.size)
        System.arraycopy(md5, 0, out, payload.size, 16)
        System.arraycopy(nameBytes, 0, out, payload.size + 16, nameBytes.size)
        val lenOff = payload.size + 16 + nameBytes.size
        out[lenOff] = (nameBytes.size and 0xFF).toByte()
        out[lenOff + 1] = ((nameBytes.size ushr 8) and 0xFF).toByte()
        System.arraycopy(G3_CONTAINER_MAGIC, 0, out, lenOff + 2, 8)
        return out
    }

    private fun firstG3Magic(raw: ByteArray): Int {
        val magic = G3_CONTAINER_MAGIC
        for (base in 0..raw.size - magic.size) {
            if (raw[base] == magic[0] && magic.indices.all { raw[base + it] == magic[it] }) return base
        }
        return -1
    }

    private fun hasG3FooterRemnant(raw: ByteArray): Boolean {
        if (raw.size < 1024) return false
        val magic = G3_CONTAINER_MAGIC
        if (magic.indices.count { raw[raw.size - 8 + it] == magic[it] } >= 7 ||
            (4..7).any { n -> (0 until n).all { raw[raw.size - n + it] == magic[it] } }) return true

        // A surviving name and its little-endian length identify a damaged footer
        // even when the payload digest and some or all magic bytes are also bad.
        val maxNameBytes = 512 * 3 // safeDisplayText limits UTF-16 code units
        for (end in raw.size - 10..raw.size - 2) {
            val len = (raw[end].toInt() and 255) or ((raw[end + 1].toInt() and 255) shl 8)
            if (len !in 5..maxNameBytes || end - len < 16) continue
            val name = raw.decodeToString(end - len, end)
            if (name.endsWith(".bin", ignoreCase = true) && name.safeDisplayText()) return true
        }

        // Truncation can also remove the length and part of the name. Check for
        // MD5(payload) at every plausible boundary, hashing the large prefix once.
        var start = raw.size - 10
        while (start > maxOf(16 + 16, raw.size - 10 - maxNameBytes) &&
            (raw[start - 1].toInt() and 255) in 0x20..0xF4) start--
        val first = start - 16
        val prefix = MessageDigest.getInstance("MD5")
        prefix.update(raw, 0, first)
        for (end in first..raw.size - 8) {
            val digest = try {
                (prefix.clone() as MessageDigest).digest()
            } catch (_: CloneNotSupportedException) {
                // Do not repeatedly hash a potentially 16 MiB image on an unknown provider.
                throw IllegalArgumentException("当前系统无法校验 G3 容器残留，已禁止写入")
            }
            if ((0 until minOf(16, raw.size - end)).all { raw[end + it] == digest[it] }) return true
            prefix.update(raw[end])
        }
        return false
    }

    internal fun isG3RawImage(fw: FirmwareInfo) = fw.valid && fw.protocol == "G3" && fw.formatId == "G3_RAW_BIN" &&
        !fw.g3IsV2Container && fw.g3ContainerName.isEmpty() && fw.fileSize == fw.payloadSize &&
        fw.fileSize >= 1024 && fw.payload.size == fw.fileSize && fw.rawBytes.contentEquals(fw.payload) &&
        fw.armVectorOk == true

    private fun checkArmCortexMVectors(payload: ByteArray): Triple<Boolean, Long?, Long?> {
        if (payload.size < 16) return Triple(false, null, null)
        val bb = ByteBuffer.wrap(payload, 0, 8).order(ByteOrder.LITTLE_ENDIAN)
        val sp = bb.int.toLong() and 0xFFFFFFFFL
        val reset = bb.int.toLong() and 0xFFFFFFFFL
        // All five X3 Pro variants use 0x20270000 as initial SP.
        val spOk = (sp in 0x20000000L..0x20200000L || sp == 0x20270000L ||
            sp in 0x10000000L..0x10040000L) && (sp and 3L) == 0L
        val resetOk = (reset in 0x08000000L..0x08400000L) && (reset and 1L) == 1L
        return Triple(spOk && resetOk, sp, reset)
    }

    private fun guessModelFromFilename(filename: String): String {
        val base = filename.substringAfterLast('/').substringAfterLast('\\')
        val stem = EXT_RE.replace(base, "")
        val cleaned = STEM_SPLIT_RE.split(stem, 2).first().trim('_', '-', ' ')
        return if (cleaned.equals("iT30ProSiT30SV480S", true)) "iT30ProS" else cleaned.ifEmpty { stem }
    }

    private fun isDfuSeHeader(raw: ByteArray): Boolean =
        raw.size >= 5 && raw[0] == 'D'.code.toByte() && raw[1] == 'f'.code.toByte() &&
            raw[2] == 'u'.code.toByte() && raw[3] == 'S'.code.toByte() && raw[4] == 'e'.code.toByte()

    private fun parseDfuSe(raw: ByteArray, fname: String): FirmwareInfo {
        val sha = sha256Hex(raw)
        val md5 = md5Hex(raw)
        fun fail(msg: String) = FirmwareInfo(
            protocol = "G2",
            formatId = "G2_DFU",
            filename = fname,
            fileSize = raw.size,
            payloadSize = 0,
            sha256 = sha,
            md5 = md5,
            valid = false,
            errors = listOf("G2 DfuSe 容器校验失败: $msg"),
            modelHint = guessModelFromFilename(fname),
            expectedVid = 0x0483,
            expectedPid = 0xDF11,
            rawBytes = raw
        )

        if (raw.size < 27) return fail("文件过短 (${raw.size}B)")
        if (!isDfuSeHeader(raw)) return fail("缺少 DfuSe 前缀签名")

        val bb = ByteBuffer.wrap(raw).order(ByteOrder.LITTLE_ENDIAN)
        val ver = raw[5].toInt() and 0xFF
        val imgSize = bb.getInt(6).toLong() and 0xFFFFFFFFL
        val bTargets = raw[10].toInt() and 0xFF
        if (ver != 1) return fail("不支持的版本 $ver")
        if (imgSize != (raw.size - 16).toLong()) return fail("DFUImageSize 不符 (声明 $imgSize, 实际 ${raw.size - 16})")
        if (bTargets < 1) return fail("bTargets 为 0")

        val suffixOff = raw.size - 16
        val idProd = bb.getShort(suffixOff + 2).toInt() and 0xFFFF
        val idVend = bb.getShort(suffixOff + 4).toInt() and 0xFFFF
        val ufdOk = raw[suffixOff + 8] == 'U'.code.toByte() &&
            raw[suffixOff + 9] == 'F'.code.toByte() &&
            raw[suffixOff + 10] == 'D'.code.toByte()
        val dfuVersion = bb.getShort(suffixOff + 6).toInt() and 0xFFFF
        if (dfuVersion != 0x011A) return fail("不支持的 DfuSe 版本")
        if (idVend !in setOf(0, 0xFFFF, 0x0483) || idProd !in setOf(0, 0xFFFF, 0xDF11)) {
            return fail("USB VID/PID 与 G2 设备不匹配")
        }
        val bLen = raw[suffixOff + 11].toInt() and 0xFF
        val dwCrc = bb.getInt(suffixOff + 12).toLong() and 0xFFFFFFFFL
        if (!ufdOk || bLen != 16) return fail("DFU Suffix 签名或长度非法")
        val wantCrc = calcDfuCrc32(raw, raw.size - 4)
        if (dwCrc != wantCrc) {
            return fail("CRC32 校验失败 (文件 0x${dwCrc.toString(16)}, 计算 0x${wantCrc.toString(16)})")
        }

        var pos = 11
        var elementsRemaining = 4096
        val targets = mutableListOf<DfuTarget>()
        for (tIdx in 0 until bTargets) {
            if (pos + 274 > suffixOff) return fail("Target #$tIdx 前缀越界")
            val sig = String(raw, pos, 6, Charsets.US_ASCII)
            if (sig != "Target") return fail("Target #$tIdx 签名不符: $sig")
            val alt = raw[pos + 6].toInt() and 0xFF
            if (alt != 0) return fail("不支持非内部 Flash 的备用接口 $alt")
            val named = bb.getInt(pos + 7)
            val nameBytes = raw.copyOfRange(pos + 11, pos + 266)
            val nulIdx = nameBytes.indexOf(0.toByte()).let { if (it >= 0) it else nameBytes.size }
            val tName = if (named != 0) String(nameBytes, 0, nulIdx, Charsets.UTF_8).trim() else ""
            val tSize = bb.getInt(pos + 266).toLong() and 0xFFFFFFFFL
            val nbElems = bb.getInt(pos + 270)
            pos += 274
            if (tSize > suffixOff - pos || nbElems !in 1..elementsRemaining || nbElems > tSize / 9) {
                return fail("Target #$tIdx 的长度或 Element 数量无效")
            }
            elementsRemaining -= nbElems
            val targetEnd = pos + tSize.toInt()
            val elems = mutableListOf<DfuElement>()
            for (eIdx in 0 until nbElems) {
                if (targetEnd - pos < 8) return fail("Target #$tIdx Element #$eIdx 头越界")
                val eAddr = bb.getInt(pos).toLong() and 0xFFFFFFFFL
                val eSize = bb.getInt(pos + 4)
                pos += 8
                if (eSize <= 0 || eSize > targetEnd - pos) return fail("Target #$tIdx Element #$eIdx 数据越界")
                if (eAddr < 0x08000000L || eAddr + eSize > 0x09000000L) {
                    return fail("Element #$eIdx 不在 STM32 内部 Flash 区间")
                }
                elems.add(DfuElement(eAddr, raw.copyOfRange(pos, pos + eSize)))
                pos += eSize
            }
            if (pos != targetEnd) return fail("Target #$tIdx 长度不符")
            targets.add(DfuTarget(alt, tName, elems))
        }
        if (pos != suffixOff) return fail("Target 结束位置 ($pos) 与 Suffix ($suffixOff) 不一致")

        val ranges = targets.flatMap { it.elements }.sortedBy { it.address }
        for (i in 1 until ranges.size) {
            val previous = ranges[i - 1]
            if (previous.address + previous.size > ranges[i].address) return fail("Element 地址重叠")
        }
        val totalPayload = ranges.sumOf { it.size }
        val firstElem = targets.firstOrNull()?.elements?.firstOrNull()
        val vid = if (idVend != 0 && idVend != 0xFFFF) idVend else 0x0483
        val pid = if (idProd != 0 && idProd != 0xFFFF) idProd else 0xDF11
        return FirmwareInfo(
            protocol = "G2",
            formatId = "G2_DFU",
            filename = fname,
            fileSize = raw.size,
            payloadSize = totalPayload,
            sha256 = sha,
            md5 = md5,
            valid = true,
            modelHint = guessModelFromFilename(fname).ifEmpty { targets.firstOrNull()?.name ?: "" },
            expectedVid = vid,
            expectedPid = pid,
            targetMcu = "STM32 (ST DfuSe)",
            baseAddr = firstElem?.address,
            rawBytes = raw,
            payload = firstElem?.data ?: ByteArray(0),
            g2Targets = targets
        )
    }

    /** G1 erases the entire chip. Accept a complete application, never a partial HEX patch. */
    private fun hasG1ResetEntry(image: ByteArray, archFlag: Int): Boolean {
        if (image.size !in 512..G1_APPLICATION_END || image.size % 2 != 0) return false
        // avr-libc iox128b1.h / iox128a1u.h: the reset program must follow the vector table.
        val vectorBytes = when (archFlag) {
            1 -> 81 * 4
            0 -> 127 * 4
            else -> return false
        }
        fun word(offset: Int) = (image[offset].toInt() and 255) or
            ((image[offset + 1].toInt() and 255) shl 8)

        // AVR addresses are in words. G1's application fits in 16 address bits, so a
        // long JMP with any high address bit set or a backwards RJMP cannot be valid.
        val entry = when (val opcode = word(0)) {
            0x940C -> word(2) * 2
            in 0xC000..0xC7FF -> ((opcode and 0xFFF) + 1) * 2
            else -> return false
        }
        if (entry !in vectorBytes..image.size - 4) return false
        val first = word(entry)
        return first != 0 && first != 0xFFFF && first != 0xCFFF // no erased word or RJMP to self
    }

    /** Reparse before chip erase. FirmwareInfo's byte arrays may have changed since import. */
    internal fun g1ApplicationForFlash(fw: FirmwareInfo): ByteArray? {
        if (!fw.valid || fw.protocol != "G1" || fw.formatId != "G1_FRI" || fw.baseAddr != 0L ||
            fw.rawBytes.size !in 48..MAX_FRI_BYTES || fw.payloadSize != fw.payload.size) return null
        val fresh = parseFri(fw.rawBytes, fw.filename)
        if (!fresh.valid || fresh.sha256 != fw.sha256 || fresh.modelHint != fw.modelHint ||
            fresh.g1ArchFlag != fw.g1ArchFlag || fresh.expectedPid != fw.expectedPid ||
            !fresh.payload.contentEquals(fw.payload)) return null
        return fresh.payload
    }

    private fun parseFri(raw: ByteArray, fname: String): FirmwareInfo {
        val sha = sha256Hex(raw)
        val rawMd5 = md5Hex(raw)
        fun fail(msg: String) = FirmwareInfo(
            protocol = "G1",
            formatId = "G1_FRI",
            filename = fname,
            fileSize = raw.size,
            payloadSize = 0,
            sha256 = sha,
            md5 = rawMd5,
            valid = false,
            errors = listOf("G1 .fri 容器校验失败: $msg"),
            modelHint = guessModelFromFilename(fname),
            expectedVid = 0x03EB,
            rawBytes = raw
        )

        if (raw.size > MAX_FRI_BYTES) return fail("FRI 文件异常过大")
        if (raw.size < 48) return fail("文件过短 (${raw.size}B)")
        val plain = decodeFriBytes(raw)
        val modelBuf = plain.copyOfRange(0, 15)
        val nulIdx = modelBuf.indexOf(0.toByte())
        if (nulIdx <= 0) return fail("头部缺少有效 ASCII 型号标识")
        val model = String(modelBuf, 0, nulIdx, Charsets.US_ASCII).trim()
        if (model.isBlank() || (0 until nulIdx).any { modelBuf[it].toInt() !in 0x20..0x7E }) {
            return fail("头部型号不是可打印的 ASCII 标识")
        }
        val archFlag = plain[15].toInt() and 0xFF
        if (archFlag !in 0..1) return fail("未知的 G1 芯片架构标志 $archFlag")
        val storedMd5 = plain.copyOfRange(16, 32)
        val ihexBytes = plain.copyOfRange(32, plain.size)
        val actualMd5 = md5Bytes(ihexBytes)
        if (!storedMd5.contentEquals(actualMd5)) {
            return fail("MD5 校验不符 (期望 ${storedMd5.toHexLower()}, 实际 ${actualMd5.toHexLower()})")
        }

        // 解析 Intel HEX
        val text = String(ihexBytes, Charsets.US_ASCII)
        var extAddr = 0L
        val image = ByteArray(G1_APPLICATION_END) { 0xFF.toByte() }
        val used = BooleanArray(image.size)
        var dataBytes = 0
        var maxAddr = 0
        var sawEof = false
        var lineNo = 0
        for (rawLine in text.lineSequence()) {
            val line = rawLine.trim()
            if (line.isEmpty()) continue
            lineNo++
            if (sawEof) return fail("第 $lineNo 行在 EOF 之后仍有数据")
            if (!line.startsWith(":") || line.length !in 11..521 || (line.length - 1) % 2 != 0) {
                return fail("第 $lineNo 行不是合法 Intel HEX 记录")
            }
            val rec = hexToBytes(line.substring(1)) ?: return fail("第 $lineNo 行十六进制解析失败")
            val cnt = rec[0].toInt() and 0xFF
            if (rec.size != cnt + 5) return fail("第 $lineNo 行字节计数不符")
            var sum = 0
            for (b in rec) sum += (b.toInt() and 0xFF)
            if ((sum and 0xFF) != 0) return fail("第 $lineNo 行校验和错误")

            val addr = ((rec[1].toInt() and 0xFF) shl 8) or (rec[2].toInt() and 0xFF)
            val rtype = rec[3].toInt() and 0xFF
            if (rtype != 0 && addr != 0) return fail("第 $lineNo 行非数据记录地址无效")
            when (rtype) {
                0x00 -> {
                    val full = extAddr + addr
                    if (cnt == 0 || full + cnt > image.size) return fail("第 $lineNo 行超出 G1 应用区或数据为空")
                    val start = full.toInt()
                    val end = start + cnt
                    for (i in start until end) {
                        if (used[i]) return fail("第 $lineNo 行与已有地址重叠")
                        used[i] = true
                    }
                    rec.copyInto(image, start, 4, 4 + cnt)
                    dataBytes += cnt
                    maxAddr = maxOf(maxAddr, end)
                }
                0x01 -> {
                    if (cnt != 0) return fail("第 $lineNo 行 EOF 长度非法")
                    sawEof = true
                }
                0x02, 0x04 -> {
                    if (cnt != 2) return fail("第 $lineNo 行扩展地址长度非法")
                    val hi = ((rec[4].toLong() and 255) shl 8) or (rec[5].toLong() and 255)
                    extAddr = hi shl if (rtype == 2) 4 else 16
                }
                0x03, 0x05 -> if (cnt != 4) return fail("第 $lineNo 行入口地址长度非法")
                else -> return fail("第 $lineNo 行记录类型无效")
            }
        }
        if (!sawEof || dataBytes == 0) return fail("Intel HEX 缺少有效数据或 EOF 记录")
        // Overlaps were rejected above, so this also proves coverage starts at address zero.
        if (dataBytes != maxAddr) return fail("Intel HEX 必须从地址 0 连续覆盖整个应用，禁止刷入局部补丁")
        val flat = image.copyOf(maxAddr)
        if (!hasG1ResetEntry(flat, archFlag)) return fail("G1 应用不完整或复位向量未指向有效程序")

        val isB1 = archFlag == 1
        val expectedPid = if (isB1) 0x2FEA else 0x2FED
        val mcu = if (isB1) "atxmega128b1" else "atxmega128a1u"
        return FirmwareInfo(
            protocol = "G1",
            formatId = "G1_FRI",
            filename = fname,
            fileSize = raw.size,
            payloadSize = flat.size,
            sha256 = sha,
            md5 = storedMd5.toHexLower(),
            valid = true,
            modelHint = model,
            expectedVid = 0x03EB,
            expectedPid = expectedPid,
            targetMcu = mcu,
            baseAddr = 0L,
            g1ArchFlag = archFlag,
            rawBytes = raw,
            payload = flat
        )
    }

    fun inspect(sourceBytes: ByteArray, filename: String): FirmwareInfo {
        val fname = filename.substringAfterLast('/').substringAfterLast('\\')
        require(fname.safeDisplayText()) { "文件名无效，请选择带扩展名的固件" }
        val extension = fname.substringAfterLast('.', "").lowercase(Locale.ROOT)
        if (extension == "zip") {
            return FirmwareArchive.open(ByteArrayInputStream(sourceBytes)).use { it.inspect() }
        }
        val raw = sourceBytes
        require(raw.size <= MAX_FIRMWARE_BYTES) { "固件超过 16 MiB" }
        when (extension) {
            "dfu" -> return parseDfuSe(raw, fname)
            "fri" -> return parseFri(raw, fname)
            "bin" -> Unit
            else -> throw IllegalArgumentException("不支持的文件，请选择 .bin、.dfu、.fri 或 .zip")
        }

        val sha = sha256Hex(raw)
        val md5 = md5Hex(raw)

        val magicAt = firstG3Magic(raw)
        val remnant = magicAt < 0 && hasG3FooterRemnant(raw)
        val container = magicAt >= 0 || remnant
        fun fail(message: String) = FirmwareInfo(
            protocol = "G3",
            formatId = if (container) "G3_CONTAINER" else "G3_RAW_BIN",
            filename = fname, fileSize = raw.size, payloadSize = 0, sha256 = sha, md5 = md5,
            valid = false, errors = listOf(message), g3IsV2Container = container, rawBytes = raw
        )

        val single = V100Image.detected(raw)
        if (single && !V100Image.valid(raw)) return fail(V100Image.DAMAGED)
        if (remnant) return fail("G3 V2.0 容器尾部损坏或被截断")
        val payload: ByteArray
        val embeddedName: String
        if (container) {
            if (raw.size < 26 || magicAt != raw.size - 8) return fail("G3 V2.0 容器尾标位置异常或存在附加数据")
            val length = (raw[raw.size - 10].toInt() and 255) or ((raw[raw.size - 9].toInt() and 255) shl 8)
            val end = raw.size - length - 26
            if (length == 0 || end <= 0) return fail("G3 V2.0 容器尾部长度非法")
            payload = raw.copyOf(end)
            if (!md5Bytes(payload).contentEquals(raw.copyOfRange(end, end + 16))) {
                return fail("G3 V2.0 容器 MD5 校验失败")
            }
            embeddedName = try {
                raw.decodeToString(end + 16, end + 16 + length, throwOnInvalidSequence = true)
            } catch (_: java.nio.charset.CharacterCodingException) {
                return fail("G3 内嵌文件名不是合法 UTF-8")
            }
            if (!embeddedName.safeDisplayText() || '/' in embeddedName || '\\' in embeddedName ||
                extractModelStem(embeddedName).length < 2) return fail("G3 内嵌型号缺失或文件名非法")
        } else {
            payload = raw
            embeddedName = ""
        }
        if (payload.size < 1024) return fail("G3 镜像过短（${payload.size} 字节）")
        val (vecOk, _, reset) = checkArmCortexMVectors(payload)
        if (!vecOk) return fail("G3 镜像的 ARM 栈指针或复位向量无效")
        return FirmwareInfo(
            protocol = "G3",
            formatId = if (container) "G3_CONTAINER" else "G3_RAW_BIN",
            filename = fname, fileSize = raw.size, payloadSize = payload.size, sha256 = sha,
            md5 = if (container) md5Hex(payload) else md5, valid = true,
            modelHint = if (single) V100Image.TITLE else guessModelFromFilename(embeddedName.ifEmpty { fname }),
            v100Single = single,
            expectedVid = 0x0483, expectedPid = 0x572B,
            targetMcu = "STM32 / AT32 (G3 HID)",
            baseAddr = reset?.and(0xFFFFFC00L), g3IsV2Container = container,
            g3ContainerName = embeddedName, armVectorOk = true, rawBytes = raw, payload = payload
        )
    }

    private fun normModelToken(text: String): String =
        NON_ALNUM_RE.replace(text.lowercase(Locale.US), "")

    fun extractModelStem(name: String): String {
        val base = name.trim().substringAfterLast('/').substringAfterLast('\\')
        val noExt = EXT_RE.replace(base, "")
        val cut = STEM_SPLIT_RE.split(noExt, 2).firstOrNull().orEmpty().trim(' ', '_', '-')
        val token = normModelToken(cut)
        return if (token == "it30prosit30sv480s") "it30pros" else token
    }

    fun g3DeviceIdMatchesText(hwDeviceId: String, targetText: String): Boolean {
        val rawHw = hwDeviceId.trim()
        val rawTgt = targetText.trim().substringAfterLast('/').substringAfterLast('\\')
        val hwNorm = normModelToken(rawHw)
        if (hwNorm.length < 2 || !rawHw.safeDisplayText() || rawTgt.isEmpty()) return false

        val tgtStem = extractModelStem(rawTgt)
        return hwNorm == tgtStem || X2T_BOARD_RE.matchEntire(tgtStem)?.groupValues?.get(1) == hwNorm
    }

    fun g3DeviceIdMatchesFirmware(hwDeviceId: String, fw: FirmwareInfo): Boolean {
        if (!fw.valid || fw.protocol != "G3" || fw.target?.matchesContent(fw) == false ||
            !g3DeviceIdMatchesText(hwDeviceId, fw.filename)) return false
        if (!fw.g3IsV2Container) return isG3RawImage(fw)
        return fw.formatId == "G3_CONTAINER" && g3DeviceIdMatchesText(hwDeviceId, fw.g3ContainerName) &&
            extractModelStem(fw.filename) == extractModelStem(fw.g3ContainerName)
    }

    private fun hexToBytes(hex: String): ByteArray? {
        if (hex.length % 2 != 0) return null
        val out = ByteArray(hex.length / 2)
        for (i in out.indices) {
            val hi = Character.digit(hex[i * 2], 16)
            val lo = Character.digit(hex[i * 2 + 1], 16)
            if (hi < 0 || lo < 0) return null
            out[i] = ((hi shl 4) or lo).toByte()
        }
        return out
    }
}

fun ByteArray.toHexLower(): String {
    val sb = StringBuilder(size * 2)
    for (b in this) {
        sb.append(String.format(Locale.US, "%02x", b.toInt() and 0xFF))
    }
    return sb.toString()
}

fun ByteArray.toHexSpaced(limit: Int = size): String {
    val n = minOf(size, limit)
    val sb = StringBuilder(n * 3)
    for (i in 0 until n) {
        if (i > 0) sb.append(' ')
        sb.append(String.format(Locale.US, "%02X", this[i].toInt() and 0xFF))
    }
    return sb.toString()
}
