package io.github.vailella.lumaflash.flasher

internal data class FlashOutcome(val message: String, val rehearsal: Boolean, val complete: Boolean)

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
