package io.github.shengmojiaogexing.openflashtrigger

internal data class BuildOptionNotice(val editable: Boolean, val text: String)

/** Display the applicability of shared TTL and radio settings without editing the build draft. */
internal fun x3ProSOptionNotice(
    deviceId: String,
    versionMatched: Boolean,
    mode: String?,
    optionId: String
): BuildOptionNotice? {
    if (deviceId != "x3pros" || !versionMatched || (mode != "keybtn" && mode != "id99")) return null
    return when (optionId) {
        "mode" -> BuildOptionNotice(true,
            "两种构建均保留独立 KEY 和抗重放。仅兼容构建关闭 KEY 且无线 ID=99 时双发。")
        "native_ttl" -> BuildOptionNotice(true,
            "两种模式共用此选择。开启后初始使用原版 TTL，可在设置或简洁界面 STEP 页切换。关闭时保留原版热靴。")
        else -> null
    }
}
