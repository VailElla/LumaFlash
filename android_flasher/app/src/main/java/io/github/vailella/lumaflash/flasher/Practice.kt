package io.github.vailella.lumaflash.flasher

internal const val PRACTICE_GROUPS = "ABCDEF0123456789"

internal enum class PracticeMode { OFF, KEY, AR }

/** Local teaching model. No transport, USB permission, radio or firmware state. */
internal data class Practice(
    val group: Char = 'A',
    val power: Int = 3,
    val sender: Int = 1,
    val receiver: Int = 1,
    val radioId: Int = 0,
    val radioMode: PracticeMode = PracticeMode.OFF
) {
    init {
        require(group in PRACTICE_GROUPS && power in 0..7)
        require(sender in 1..32 && receiver in 1..32 && radioId in 0..99)
    }

    val level get() = "1/${1 shl (7 - power)}"
    val aligned get() = sender == receiver
    fun align() = copy(receiver = sender)
    fun result() = if (aligned) {
        "$group 组已模拟闪光 · 功率 $level · 频道 $sender"
    } else {
        "灯没有闪。请把闪光灯调到频道 $sender，再试一次。"
    }
}

// Retain legacy search text, but use neutral board names on selection and review screens.
internal fun ReleaseTarget.choiceLabel(): String = formatChoiceLabel(display = false)
internal fun ReleaseTarget.displayChoiceLabel(): String = formatChoiceLabel(display = true)

internal fun ReleaseTarget.candidateName(): String? = when (id) {
    "ad200", "x2tc_v1", "x2ts_v1" -> "候选 1"
    "ad200a", "x2tc_z01", "x2ts" -> "候选 2"
    "x2tc" -> "G3 V2.0"
    "x2tn", "x2tn_z01" -> ""
    else -> null
}

private fun ReleaseTarget.formatChoiceLabel(display: Boolean): String {
    val board = (if (display) candidateName() else null) ?: when (id) {
        "ad200" -> if (display) "普通版" else "没有 Version A 贴纸"
        "ad200a" -> if (display) "Version A 版" else "有 Version A 贴纸"
        "ad200_v1" -> "初代"
        "ad600m" -> "M 和 BM 旧板共用"
        "ad600bm_g3", "v860iin_g3" -> "新板"
        "v860iin" -> "旧板"
        "x2ts_v1", "x2tn" -> if (display) "标准版" else "无 Z01"
        "x2tc_v1" -> if (display) "标准版" else "无 Z01 或 Z02"
        "x1rc_g1", "x1rn_g1", "x1rs_g1" -> "旧版"
        "x1rc", "x1rn", "x1rs" -> "新版"
        else -> ""
    }
    val modelName = model.removeSuffix(" ($generation)").removeSuffix(" (VerA)").removeSuffix(" Z01").removeSuffix(" Z02")
        .replace("AD100Pro II", "AD100 Pro II")
    return listOf(modelName, mount.takeIf { it.isNotBlank() }?.let { "$it 卡口" },
        board, inputVersion ?: "请核对版本", "LumaSync 联动".takeIf { panel })
        .filterNot { it.isNullOrBlank() }.joinToString(" · ")
}

private val choiceSeparators = Regex("""[\s._()/·-]+""")

internal fun ReleaseTarget.matchesChoice(words: List<String>, filename: String): Boolean {
    // A separate mount letter must match the actual mount, even when every
    // archive filename contains the same letter in the product name.
    val searchable = choiceLabel() + " " + displayChoiceLabel() + " " + label() + " " + id + " " + filename
    val compact = searchable.replace(choiceSeparators, "")
    return words.all { word ->
        if (word.length == 1 && word[0].uppercaseChar() in "CNSFOLP") {
            mount.split('/').any { it.equals(word, ignoreCase = true) }
        } else {
            searchable.contains(word, ignoreCase = true) ||
                compact.contains(word.replace(choiceSeparators, ""), ignoreCase = true)
        }
    }
}

internal fun friendlyProgress(stage: String, dryRun: Boolean): String {
    val action = when (stage) {
        "erase" -> "清除旧固件"
        "write" -> "写入固件"
        "verify" -> "核对写入内容"
        "boot", "reset" -> "重启设备"
        "done" -> "完成"
        else -> "准备刷写"
    }
    return if (dryRun) "模拟 · $action" else action
}
