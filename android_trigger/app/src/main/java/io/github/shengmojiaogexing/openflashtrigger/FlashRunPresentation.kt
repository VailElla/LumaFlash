package io.github.shengmojiaogexing.openflashtrigger

/** Feedback for the mode selected when a flash operation started. */
internal enum class FlashRunPresentation(
    val working: String,
    val preparing: String,
    val completion: String,
    val failure: String
) {
    REHEARSAL("正在模拟刷写…", "准备模拟刷写…", "模拟刷写完成，未写入设备。", "模拟刷写失败"),
    WRITE("正在刷写，请勿拔线...", "准备刷写...", "固件刷写成功！", "刷写失败");

    companion object {
        fun fromDryRun(dryRun: Boolean) = if (dryRun) REHEARSAL else WRITE
    }
}
