package io.github.shengmojiaogexing.openflashtrigger

import io.github.vailella.lumaflash.V100Image
import java.io.InputStream

/** Shared by OpenDocument, the review screen and the final write decision. */
internal fun loadFlashFile(filename: String, input: InputStream) =
    input.use { FirmwareProbe.inspect(it.readBytes(), filename) }

internal data class SafetyCheck(val canFlash: Boolean, val needManual: Boolean, val text: String, val colorHex: String)

internal fun reviewFlashFile(fw: FirmwareProbe.FirmwareInfo?, dev: GodoxUsbDeviceInfo?,
                             dry: Boolean, permitted: Boolean, confirmed: Boolean): SafetyCheck {
    if (fw == null) return SafetyCheck(false, false, "尚未载入待刷固件", CyberUi.SUBTEXT)
    if (!fw.valid) return SafetyCheck(false, false, "固件校验失败：${fw.errors.joinToString("；")}", CyberUi.RED)
    if (dry) return SafetyCheck(true, false, "模拟演练 · 不写入设备", CyberUi.CYAN)
    if (dev == null) return SafetyCheck(false, false, "等待接入 ${fw.protocol} USB-C OTG 设备", CyberUi.AMBER)
    if (!permitted) {
        return SafetyCheck(false, false, "请点击「重新扫描」授予 USB OTG 访问权限", CyberUi.AMBER)
    }
    if (dev.protocol != fw.protocol) return SafetyCheck(false, false, "跨代协议冲突（严禁刷写）：硬件 ${dev.protocol} ≠ 固件 ${fw.protocol}", CyberUi.RED)
    if (dev.protocol == "G1" && fw.expectedPid != null && dev.pid != fw.expectedPid) {
        return SafetyCheck(false, false, "G1 芯片架构不匹配，请重新选择固件。", CyberUi.RED)
    }
    if (dev.protocol == "G3") {
        if (fw.v100Single) {
            if (dev.g3V2 || fw.expectedVid != dev.vid || fw.expectedPid != dev.pid) {
                return SafetyCheck(false, false, "V100 单触点需要 G3 Legacy。", CyberUi.RED)
            }
            return SafetyCheck(confirmed, true, V100Image.NOTE, CyberUi.AMBER)
        }
        if (dev.g3V2) {
            if (dev.g3DeviceId.isNotEmpty() && FirmwareProbe.g3DeviceIdMatchesFirmware(dev.g3DeviceId, fw)) {
                return SafetyCheck(true, false, "✓ 设备已匹配 '${dev.g3DeviceId}' 精确匹配", CyberUi.GREEN)
            }
            return SafetyCheck(false, false, "型号冲突拦截：硬件 '${dev.g3DeviceId}' ≠ 固件 '${fw.g3ContainerName.ifEmpty { fw.filename }}'", CyberUi.RED)
        } else if (fw.g3IsV2Container) {
            return SafetyCheck(false, false, "降级拦截：固件为 G3 V2.0 容器，硬件表现为 Legacy", CyberUi.RED)
        }
    }
    val ok = confirmed
    return SafetyCheck(
        ok, true,
        if (ok) "✓ 已人工确认型号与卡口一致，可以开始刷入" else "${dev.protocol} 不上报机身型号，请核对后勾选下方确认框",
        if (ok) CyberUi.GREEN else CyberUi.AMBER
    )
}
