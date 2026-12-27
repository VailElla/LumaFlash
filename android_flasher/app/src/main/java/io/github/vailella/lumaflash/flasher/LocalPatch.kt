package io.github.vailella.lumaflash.flasher

import org.json.JSONObject
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.Base64

internal const val PATCH_DISTRIBUTION = "local-patches-v1"
private const val HEADER_SIZE = 76
private const val MAX_RUNS = 131072

/** A data-only change file. The base and the complete result are both hash pinned. */
internal data class LocalPatch(
    val filename: String, val size: Int, val digest: String,
    val baseName: String, val baseKind: String, val baseSize: Int, val baseDigest: String,
    val resultName: String, val resultSize: Int, val resultDigest: String
) {
    companion object {
        private val hash = Regex("[a-f0-9]{64}")
        private val baseFile = Regex("[A-Za-z0-9][A-Za-z0-9 _.()+-]{0,246}\\.(bin|dfu|fri)", RegexOption.IGNORE_CASE)
        private val filenamePattern = Regex("[A-Za-z0-9][A-Za-z0-9_.-]{0,250}\\.(bin|dfu|fri)")

        fun parse(row: JSONObject): LocalPatch {
            val item = row.getJSONObject("patch")
            val spec = LocalPatch(
                item.getString("filename"), item.getInt("size"), item.getString("sha256"),
                item.getString("base_name"), item.getString("base_kind"), item.getInt("base_size"),
                item.getString("base_sha256"), row.getString("filename"), row.getInt("size"), row.getString("sha256")
            )
            val input = row.getString("input_sha256")
            val id = row.getString("id")
            require(item.opt("format") == "LFP1" && row.isNull("url") &&
                id.matches(Regex("[a-z][a-z0-9_]{0,63}")) && spec.filename == "$id.lfp" &&
                spec.baseName.matches(baseFile) && spec.resultName.matches(filenamePattern) &&
                spec.baseKind in setOf("device", "baseline") &&
                spec.baseSize in 1..MAX_FIRMWARE_BYTES && item.opt("base_size") == spec.baseSize &&
                spec.resultSize in 1..MAX_FIRMWARE_BYTES && row.opt("size") == spec.resultSize &&
                spec.size in (HEADER_SIZE + 9) until spec.resultSize && item.opt("size") == spec.size &&
                listOf(input, spec.digest, spec.baseDigest, spec.resultDigest).all { hash.matches(it) } &&
                spec.baseDigest != spec.resultDigest && (spec.baseKind == "device") == (input == spec.baseDigest)
            ) { "变更包输入、长度或摘要无效" }
            return spec
        }
    }

    fun verify(data: ByteArray) {
        require(data.size == size && FirmwareProbe.sha256Hex(data) == digest) { "变更文件长度或 SHA-256 不符" }
        val buffer = ByteBuffer.wrap(data).order(ByteOrder.LITTLE_ENDIAN)
        fun readHash() = ByteArray(32).also { buffer.get(it) }.joinToString("") { "%02x".format(it) }
        require(buffer.int == 0x3150464C && buffer.int == baseSize && buffer.int == resultSize &&
            readHash() == baseDigest && readHash() == resultDigest) { "变更文件与目标不匹配" }
    }

    fun apply(data: ByteArray, base: ByteArray): ByteArray {
        verify(data)
        require(base.size == baseSize && FirmwareProbe.sha256Hex(base) == baseDigest) {
            "所选输入的长度或 SHA-256 不符，请核对文件版本"
        }
        val result = base.copyOf(resultSize)
        if (resultSize > baseSize) result.fill(0xff.toByte(), baseSize)
        val buffer = ByteBuffer.wrap(data).order(ByteOrder.LITTLE_ENDIAN)
        buffer.position(HEADER_SIZE)
        var previousEnd = -1
        var count = 0
        while (buffer.hasRemaining()) {
            require(buffer.remaining() >= 8 && ++count <= MAX_RUNS) { "变更段不完整或过多" }
            val offset = buffer.int
            val length = buffer.int
            require(offset > previousEnd && offset < resultSize && length > 0 &&
                length <= resultSize - offset && length <= buffer.remaining()) { "变更段越界或重叠" }
            previousEnd = offset + length
            for (i in offset until previousEnd) {
                val value = buffer.get().toInt()
                require(value != 0) { "变更段包含未修改的字节" }
                result[i] = (result[i].toInt() xor value).toByte()
            }
        }
        require(count > 0 && FirmwareProbe.sha256Hex(result) == resultDigest) { "合成固件 SHA-256 不符" }
        return result
    }
}

/** One opt-in result attached to an existing X3 Pro target, never an additional device. */
internal class PanelVariant private constructor(val patch: LocalPatch, val changes: ByteArray) {
    companion object {
        private val mounts = mapOf("x3pro" to "C", "x3pros" to "S", "x3pron" to "N",
            "x3prof" to "F", "x3proo" to "O")
        private val hash = Regex("[a-f0-9]{64}")

        fun parse(row: JSONObject, normal: LocalPatch?): PanelVariant? {
            if (!row.has("lumasync")) return null
            val id = row.getString("id")
            val option = row.getJSONObject("lumasync")
            val encoded = option.opt("data") as? String
            val result = option.getString("sha256")
            val digest = option.getString("patch_sha256")
            require(normal != null && normal.baseKind == "device" && id in mounts &&
                row.opt("mount") == mounts[id] && row.opt("generation") == "G3" &&
                option.length() == 4 && option.opt("format") == "LFP1" &&
                encoded != null && encoded.length <= 128 * 1024 &&
                hash.matches(result) && hash.matches(digest) &&
                result != normal.resultDigest && result != normal.baseDigest) {
                "联动版与所选设备不符，已停止。"
            }
            val raw = Base64.getDecoder().decode(encoded)
            require(raw.size in (HEADER_SIZE + 9) until normal.resultSize &&
                Base64.getEncoder().encodeToString(raw) == encoded) { "联动版更新内容无效。" }
            val spec = normal.copy(size = raw.size, digest = digest,
                resultName = id + "_LumaSync.bin", resultDigest = result)
            spec.verify(raw)
            return PanelVariant(spec, raw)
        }
    }
}

internal class LocalInputRequired(
    val spec: LocalPatch, val target: ReleaseTarget, val changes: ByteArray,
    val member: String? = null
) : IllegalStateException("请选择匹配的本地输入文件") {
    init { spec.verify(changes) }

    fun assemble(base: ByteArray): Pair<ByteArray, FirmwareProbe.FirmwareInfo> {
        val bytes = spec.apply(changes, base)
        val info = FirmwareProbe.inspect(bytes, spec.resultName)
        require(info.valid && info.protocol == target.generation && info.sha256 == spec.resultDigest) {
            "合成固件格式或协议不匹配"
        }
        return bytes to info.copy(target = target, checksumVerified = true,
            fromZip = member != null, zipMember = member.orEmpty())
    }
}
