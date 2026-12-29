package io.github.vailella.lumaflash.flasher

internal data class FlashOutcome(
    val message: String, val rehearsal: Boolean, val complete: Boolean, val rehearsalResult: RehearsalResult? = null
)

internal enum class RehearsalResult(val title: String) {
    COMPLETED("模拟演练完成"),
    STOPPED("模拟演练已中止"),
    FAILED("模拟演练失败");

    fun message(failure: String?) = when (this) {
        COMPLETED -> "演练结束，未向硬件写入数据。"
        STOPPED -> "演练已中止。"
        FAILED -> "模拟演练失败，未向硬件写入数据。" + (failure?.takeIf { it.isNotBlank() }?.let { " 原因：$it" } ?: "")
    }

    companion object {
        fun from(completed: Boolean, stopped: Boolean) = when {
            completed -> COMPLETED
            stopped -> STOPPED
            else -> FAILED
        }
    }
}

/** View state only. FlashSession remains the authority at review and dispatch. */
internal data class FlashGuide(
    val step: Step,
    val safety: FlashSession.Safety,
    val mayRehearse: Boolean,
    val mayReview: Boolean,
    val allowSource: Boolean,
    val showReadback: Boolean,
    val showManual: Boolean,
    val performing: Boolean,
    val dryRun: Boolean
) {
    enum class Step { SOURCE, CONNECT, WRITE }
}

internal fun FlashSession.guide(permitted: Boolean, reportedMismatch: Boolean): FlashGuide {
    val attempt = active
    val idle = attempt == null && !importing
    val real = if (reportedMismatch) {
        FlashSession.Safety("设备上报的型号和所选发行版不一致。请重新核对本机型号、卡口和硬件版本。" + VERSION_EVIDENCE, conflict = true)
    } else {
        safety(dryRun = false, permitted)
    }
    val ready = safety(dryRun = true, permitted = false).allowed
    return FlashGuide(
        step = when {
            attempt != null -> FlashGuide.Step.WRITE
            !ready -> FlashGuide.Step.SOURCE
            device == null || !permitted || !real.allowed || scan != null -> FlashGuide.Step.CONNECT
            else -> FlashGuide.Step.WRITE
        },
        safety = real,
        mayRehearse = idle && ready,
        mayReview = idle && real.allowed && scan == null,
        allowSource = idle,
        showReadback = ready && firmware?.protocol in listOf("G1", "G2"),
        showManual = idle && real.manual,
        performing = attempt != null,
        dryRun = attempt?.dryRun == true
    )
}
