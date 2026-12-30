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
        private val models = setOf("v100c", "v100n", "v100s", "v100f", "v100o")
        private val hash = Regex("[0-9a-f]{64}")

        fun parse(doc: JSONObject): V100Edition? {
            if (!doc.has(FIELD)) return null
            val row = doc.getJSONObject(FIELD)
            val list = doc.getJSONArray("targets")
            val targets = (0 until list.length()).map(list::getJSONObject).associateBy { it.getString("id") }
            val outputs = row.getJSONObject("outputs")
            require(outputs.length() == models.size && V100Image.ID !in targets && targets.size == list.length())
            val seen = mutableSetOf<String>()
            for (id in models) {
                val source = targets.getValue(id)
                val sha = outputs.getString(id)
                require(sha.matches(hash) && seen.add(sha) && source.opt("sha256") == sha &&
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
                "size", "filename", "path", "url", "outputs", "reference", "delta", "delta_sha256", "sha256",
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
