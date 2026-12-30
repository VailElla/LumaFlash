package io.github.vailella.lumaflash.flasher

import org.json.JSONObject
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.Base64

internal const val PATCH_DISTRIBUTION = "local-patches-v1"
private const val HEADER_SIZE = 76
private const val MAX_RUNS = 131072

internal data class X3ProSource(
    val mount: String, val model: String, val version: String,
    val filename: String, val size: Int, val digest: String
)

// This trust anchor ships with the app. Never derive it from a downloaded manifest.
internal val x3ProSources = mapOf(
    "x3pro" to X3ProSource("C", "X3 Pro-C", "V1.22", "X3pro_C_app.bin", 1941020,
        "2e2b8a3b5ff70e62c4acddc406b055ea2625e4833a213e81863f96c0da5a911b"),
    "x3pros" to X3ProSource("S", "X3 Pro S", "V1.11", "X3pro_S_app.bin", 1931868,
        "4b3465cab7975749dd3d109aa1b6f60ee065402869aa88d7b007325def90e103"),
    "x3pron" to X3ProSource("N", "X3 Pro-N", "V1.14", "X3pro_N_app.bin", 1939048,
        "3ecbd50941f218c28969904ad587616ad99e7d0386b7b2feeb0c138be29ba0e5"),
    "x3prof" to X3ProSource("F", "X3 Pro-F", "V1.08", "X3pro_F_app.bin", 1935892,
        "182ddff907ed7554492b477da10beb97616ec4d319b4ffe3d0b2de6a5d7cafa8"),
    "x3proo" to X3ProSource("O", "X3 Pro-O", "V1.08", "X3pro_O_app.bin", 1931404,
        "875206b6716e1c3f81b4d6306a3433c4efcea9834b78ca97dd48784e2da1606d"),
)

private val oldLabel = Regex("""X3pro_([A-Z])_(v[0-9]+\.[0-9]+)_app\.bin""")

private fun X3ProSource.matchesLabel(name: String): Boolean {
    if (name == filename) return true
    val (slot, revision) = oldLabel.matchEntire(name)?.destructured ?: return false
    return slot == mount && revision == version.lowercase()
}

private fun checkX3Pro(row: JSONObject, spec: LocalPatch, id: String, input: String) {
    val source = x3ProSources[id]
    val matches = if (source == null) {
        x3ProSources.values.none { spec.baseDigest == it.digest || input == it.digest } &&
            !Regex("^X3[ _-]*Pro", RegexOption.IGNORE_CASE).containsMatchIn(row.optString("model"))
    } else {
        row.opt("mount") == source.mount && row.opt("model") == source.model &&
            row.opt("generation") == "G3" && row.opt("input_version") == source.version &&
            row.opt("catalog_matched") == true && spec.baseKind == "device" &&
            row.opt("source") == spec.baseName && source.matchesLabel(spec.baseName) &&
            spec.baseSize == source.size && spec.resultSize == source.size &&
            spec.baseDigest == source.digest && input == source.digest
    }
    require(matches) { "更新包与登记的 X3 Pro 型号、卡口或设备文件不符，请重新获取更新包。" }
}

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
            checkX3Pro(row, spec, id, input)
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
        private val hash = Regex("[a-f0-9]{64}")

        fun parse(row: JSONObject, normal: LocalPatch?): PanelVariant? {
            if (!row.has("lumasync")) return null
            val id = row.getString("id")
            val option = row.getJSONObject("lumasync")
            val encoded = option.opt("data") as? String
            val result = option.getString("sha256")
            val digest = option.getString("patch_sha256")
            require(normal != null && normal.baseKind == "device" && id in x3ProSources &&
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
    val member: String? = null, val single: V100Edition? = null
) : IllegalStateException("请选择匹配的本地输入文件") {
    init { spec.verify(changes) }

    fun assemble(base: ByteArray): Pair<ByteArray, FirmwareProbe.FirmwareInfo> {
        val bytes = spec.apply(changes, base)
        if (single != null) {
            require(target == single.target)
            val info = single.apply(bytes)
            return info.rawBytes to info.copy(fromZip = member != null, zipMember = member.orEmpty())
        }
        val info = FirmwareProbe.inspect(bytes, spec.resultName)
        require(info.valid && info.protocol == target.generation && info.sha256 == spec.resultDigest) {
            "合成固件格式或协议不匹配"
        }
        return bytes to info.copy(target = target, checksumVerified = true,
            fromZip = member != null, zipMember = member.orEmpty())
    }
}
