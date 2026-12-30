package io.github.vailella.lumaflash.flasher

import io.github.vailella.lumaflash.V100Image

import java.nio.ByteBuffer
import java.nio.ByteOrder.LITTLE_ENDIAN
import java.security.MessageDigest
import java.util.Locale
import java.util.zip.CRC32
import org.json.JSONObject

/** Keep the verified public download immutable. Only typed, prechecked fields can be rewritten. */
internal object Pairing {
    const val PUBLIC = "D789"
    const val PREVIOUS = "D798" // Source of the pinned historical library only.
    private const val PROBE = "2867"
    private val reserved = (0..99).map { 50024 / (it + 1) }.toSet() + setOf(0, 65535, 0xaaaa, 0x5555, 0x8000)

    fun validate(value: String): String {
        require(value.matches(Regex("[0-9a-fA-F]{4}"))) { "请输入 4 位十六进制配对 KEY。" }
        val key = value.toInt(16)
        require((0..99).none { key xor it in reserved }) { "配对 KEY 与保留值冲突，请换一个。" }
        return value.uppercase(Locale.ROOT)
    }

    private fun fields(text: String): Map<String, ByteArray> {
        fun hash(prefix: String) = MessageDigest.getInstance("SHA-256").digest((prefix + text).toByteArray())
        val key = text.toInt(16)
        val step = (hash("GODOX-FREQ:")[0].toInt() and 255) % 12 - 6
        val delta = (if (step < 0) step else step + 1) * 504
        fun word(n: Int) = byteArrayOf(n.toByte(), (n shr 8).toByte())
        fun mov(reg: Int, value: Int) =
            word(0xf240 or ((value ushr 12) and 15) or ((value and 0x800) shr 1)) +
                word((reg shl 8) or (value and 255) or ((value and 0x700) shl 4))
        fun avr(code: Int, n: Int) = word(code or (n and 15) or ((n and 240) shl 4))
        val link = hash("LumaFlash-mode-link-v1:").copyOf(16)
        // The AVR binding is loaded by sixteen LDI r19 / ST X+, r19 pairs.
        val avrLink = link.fold(byteArrayOf()) { out, octet ->
            out + avr(0xe030, octet.toInt()) + word(0x933d)
        }
        return mapOf(
            "link" to link, "avr_link" to avrLink,
            "sync" to word(key), "x5" to word(key xor 128), "display" to text.toByteArray(),
            "master" to hash("GODOX-AR-V9.1.2:").copyOf(16),
            "delta" to (word(delta) + word(delta shr 16)),
            "x3" to (mov(1, kotlin.math.abs(delta)) + word(if (delta < 0) 0x1a46 else 0x1846)),
            "pro" to (mov(7, delta) + word(0xf2c0) + word(if (delta < 0) 0x7ff else 0x700)),
            "avr" to (avr(0xe060, key) + word(0x2761) + avr(0xe070, key shr 8)),
            "shift" to (avr(0x50c0, -delta) + avr(0x4000, -delta shr 8) + avr(0x4010, -delta shr 16)),
            "r0" to mov(0, key), "r1" to mov(1, key), "r4" to mov(4, key), "r7" to mov(7, key)
        )
    }

    private fun fri(fw: FirmwareProbe.FirmwareInfo, body: ByteArray): ByteArray {
        val plain = FirmwareProbe.decodeFriBytes(fw.rawBytes)
        var pos = 32
        var base = 0
        while (pos < plain.size) {
            if (plain[pos].toInt() in listOf(10, 13)) {
                pos++
                continue
            }
            require(plain[pos++].toInt() == 58)
            fun read(i: Int) = String(plain, pos + i * 2, 2, Charsets.US_ASCII).toInt(16)
            fun write(i: Int, value: Int) {
                val digits = "0123456789ABCDEF"
                plain[pos + i * 2] = digits[(value ushr 4) and 15].code.toByte()
                plain[pos + i * 2 + 1] = digits[value and 15].code.toByte()
            }
            val count = read(0)
            val addr = read(1) * 256 + read(2)
            when (read(3)) {
                0 -> {
                    var sum = count + read(1) + read(2)
                    repeat(count) {
                        val value = body[base + addr + it].toInt() and 255
                        write(4 + it, value)
                        sum += value
                    }
                    write(4 + count, -sum)
                }
                2 -> base = (read(4) * 256 + read(5)) shl 4
                4 -> base = (read(4) * 256 + read(5)) shl 16
            }
            pos += (count + 5) * 2
        }
        FirmwareProbe.md5Bytes(plain.copyOfRange(32, plain.size)).copyInto(plain, 16)
        return FirmwareProbe.encodeFriBytes(plain)
    }

    private fun rewrite(fw: FirmwareProbe.FirmwareInfo, plan: JSONObject, key: String, source: String): FirmwareProbe.FirmwareInfo {
        val before = fields(source)
        val after = fields(key)
        val body = fw.payload.copyOf()
        val sites = plan.getJSONArray("sites")
        require(sites.length() in 1..32)
        val crc = if (plan.has("crc")) plan.getJSONArray("crc") else null
        val limit = crc?.getInt(0) ?: body.size
        val prefix = crc?.getInt(1) ?: body.size
        require(crc == null || (crc.length() == 2 && prefix in 1..limit && limit <= body.size - 4))
        val panel = mutableListOf<Pair<Int, ByteArray>>()
        var end = 0
        repeat(sites.length()) {
            val site = sites.getJSONArray(it)
            val pos = site.getInt(0)
            val kind = site.getString(1)
            val old = requireNotNull(before[kind]) { "未知配对字段，请更新应用。" }
            require(pos in end..limit - old.size && old.indices.all { body[pos + it] == old[it] })
            end = pos + old.size
            val data = after.getValue(kind)
            if (kind == "link" || kind == "avr_link") {
                panel.add(pos to data)
            } else {
                require(end <= prefix)
                data.copyInto(body, pos)
            }
        }
        // The panel CRC is captured before the control profile is installed.
        if (crc != null) {
            fun checksum(bytes: ByteArray) = CRC32().apply { update(bytes, 0, prefix) }.value.toInt()
            val buf = ByteBuffer.wrap(body).order(LITTLE_ENDIAN)
            buf.putInt(limit, buf.getInt(limit) xor checksum(fw.payload) xor checksum(body))
        }
        for ((pos, data) in panel) data.copyInto(body, pos)
        if (fw.v100Single) {
            require(V100Image.valid(fw.payload) && FirmwareProbe.sha256Hex(fw.payload) == fw.sha256)
            V100Image.reseal(body)
        }
        val raw = when (fw.formatId) {
            "G1_FRI" -> fri(fw, body)
            "G2_DFU" -> fw.rawBytes.copyOf().also { out ->
                // The public G2 registry has one DFU target and one element.
                require(fw.g2Targets.single().elements.single().data.contentEquals(fw.payload))
                val start = 11 + 274 + 8
                require(out.size == start + body.size + 16)
                body.copyInto(out, start)
                ByteBuffer.wrap(out).order(LITTLE_ENDIAN).putInt(out.size - 4,
                    FirmwareProbe.calcDfuCrc32(out, out.size - 4).toInt())
            }
            "G3_CONTAINER" -> FirmwareProbe.packG3V2Container(body, fw.g3ContainerName)
            "G3_RAW_BIN" -> body
            else -> error("未知固件格式")
        }
        val result = FirmwareProbe.inspect(raw, fw.filename)
        require(result.valid && result.formatId == fw.formatId && result.fileSize == fw.fileSize &&
            result.payload.contentEquals(body)) { "配对后的固件校验失败。" }
        return result.copy(target = fw.target, checksumVerified = fw.checksumVerified)
    }

    fun apply(fw: FirmwareProbe.FirmwareInfo, plan: JSONObject?, text: String, source: String = PUBLIC): FirmwareProbe.FirmwareInfo {
        val key = validate(text)
        if (key == validate(source)) return fw
        require(plan != null && plan.getString("source") == fw.sha256 &&
            rewrite(fw, plan, PROBE, source).sha256 == plan.getString("test_sha256")) { "配对记录与固件不符。" }
        return rewrite(fw, plan, key, source)
    }
}
