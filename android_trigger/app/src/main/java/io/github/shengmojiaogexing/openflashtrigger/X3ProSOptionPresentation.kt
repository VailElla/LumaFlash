package io.github.shengmojiaogexing.openflashtrigger

internal data class BuildOptionNotice(val editable: Boolean, val text: String)

/** Display the applicability of the two mode-specific preferences without editing the build draft. */
internal fun x3ProSOptionNotice(
    deviceId: String,
    versionMatched: Boolean,
    mode: String?,
    optionId: String
): BuildOptionNotice? {
    if (deviceId != "x3pros" || !versionMatched || (mode != "keybtn" && mode != "id99")) return null
    val legacy = mode == "id99"
    return when (optionId) {
        "mode" -> BuildOptionNotice(true,
            "两种构建均保留独立 KEY 和抗重放。仅兼容构建关闭 KEY 且无线 ID=99 时双发。")
        "id99_ttl" -> when {
            legacy -> BuildOptionNotice(true,
                "与「TTL 发射」同时开启时可在设置或简洁界面 STEP 页切换线性发射，初始使用原版 TTL。")
            else -> BuildOptionNotice(false,
                "仅 ID=99 兼容构建使用此项，切回后保留原选择。")
        }
        else -> null
    }
}
