package io.github.vailella.lumaflash.flasher

import io.github.vailella.lumaflash.V100Image
import org.json.JSONObject
import java.util.Base64

/** One finished image. The reference is only an LFP1 compression dictionary. */
internal class V100Edition private constructor(
    val target: ReleaseTarget,
    val path: String,
    val patch: LocalPatch,
    val plan: JSONObject,
    private val mask: ByteArray
) {
    fun apply(reference: ByteArray, key: String = Pairing.PUBLIC): FirmwareProbe.FirmwareInfo {
        val raw = patch.apply(mask, reference)
        require(V100Image.valid(raw)) { V100Image.DAMAGED }
        val fw = FirmwareProbe.inspect(raw, patch.resultName)
        require(fw.valid && fw.v100Single)
        return Pairing.apply(fw.copy(target = target, checksumVerified = true), plan, key)
    }

    companion object {
        const val FIELD = "v100_single"
        const val REFERENCE = "v100o"
        private val origins = mapOf(
            "v100c" to "a3a3107a7198eca7a5b642b299f27e99ccb7f002c29e19f21b48f1b22def75cd",
            "v100n" to "f0c033412ac92a062c59f664fb933203c93386da3c80f405988ff4d421ee7b00",
            "v100s" to "f11908d90e71f53fa5cf19329d27b330bffbe12ed5172376b5f82a1b977ecd02",
            "v100f" to "fe92fbacce29e2ec22784371900f73bbe3e5052c49cc7e66845c276ab5fc7787",
            "v100o" to "ed75d761ba9ddc52f9bbc8855480a75298de539f2f48582d0157390e85c3b732"
        )
        private val hash = Regex("[0-9a-f]{64}")

        fun parse(doc: JSONObject): V100Edition? {
            if (!doc.has(FIELD)) return null
            val row = doc.getJSONObject(FIELD)
            val list = doc.getJSONArray("targets")
            val targets = (0 until list.length()).map(list::getJSONObject).associateBy { it.getString("id") }
            val inputs = row.getJSONObject("inputs")
            require(inputs.length() == origins.size && V100Image.ID !in targets && targets.size == list.length())
            for ((id, sha) in origins) {
                val source = targets.getValue(id)
                require(inputs.opt(id) == sha && source.opt("input_sha256") == sha &&
                    source.opt("mount") == id.takeLast(1).uppercase() && source.opt("generation") == "G3" &&
                    (!source.has("container") || source.opt("container") == false))
            }
            val reference = targets.getValue(REFERENCE)
            val version = doc.getString("version")
            val name = "V100_SingleContact_LumaFlash_v100_$version.bin"
            val path = "机顶闪/V100/单触点 · G3 Legacy/$name"
            val digest = row.getString("sha256")
            val plan = row.getJSONObject("pairing_plan")
            require(row.keys().asSequence().toSet() == setOf(
                "id", "model", "family", "category", "generation", "container", "format", "board", "mount",
                "size", "filename", "path", "url", "inputs", "reference", "delta", "delta_sha256", "sha256",
                "pairing_plan"))
            require(unifiedAssetVersion(row.getString("url"), "LumaFlash-Firmware-$version.zip") == version)
            require(doc.opt("pairing") == Pairing.PUBLIC && row.opt("id") == V100Image.ID &&
                row.opt("model") == V100Image.TITLE && row.opt("family") == "V100" && row.opt("category") == "机顶闪" &&
                row.opt("generation") == "G3" && row.opt("container") == false && row.opt("format") == "G3_RAW_BIN" &&
                row.opt("board") == "" && row.opt("mount") == "" && row.opt("size") == V100Image.SIZE &&
                row.opt("filename") == name && row.opt("path") == path && row.opt("reference") == reference.opt("sha256") &&
                digest.matches(hash) && targets.values.none { it.opt("sha256") == digest || it.opt("input_sha256") == digest } &&
                plan.keys().asSequence().toSet() == setOf("source", "test_sha256", "sites") &&
                plan.opt("source") == digest && plan.getString("test_sha256").matches(hash) &&
                plan.getJSONArray("sites").length() in 1..32)
            val encoded = row.getString("delta")
            require(encoded.length <= 128 * 1024 * 4 / 3)
            val raw = Base64.getDecoder().decode(encoded)
            require(Base64.getEncoder().encodeToString(raw) == encoded)
            val spec = LocalPatch("v100.lfp", raw.size, row.getString("delta_sha256"),
                reference.getString("filename"), "library", reference.getInt("size"), reference.getString("sha256"),
                name, V100Image.SIZE, digest)
            spec.verify(raw)
            return V100Edition(ReleaseTarget(version, V100Image.ID, V100Image.TITLE, "M", "G3", "", true),
                path, spec, plan, raw)
        }
    }
}
