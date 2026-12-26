package io.github.vailella.lumaflash.flasher

import org.json.JSONObject
import java.util.concurrent.atomic.AtomicReference

/** The app-private restart marker contains no document URI, file name, bytes or USB path. */
internal data class InterruptedFlash(
    val sha256: String, val protocol: String, val vid: Int, val pid: Int, val v2: Boolean, val model: String
) {
    constructor(firmware: FirmwareProbe.FirmwareInfo, device: GodoxUsbDeviceInfo) : this(
        firmware.sha256, device.protocol, device.vid, device.pid, device.g3V2, device.g3DeviceId
    )

    fun matchesTransport(device: GodoxUsbDeviceInfo) =
        protocol == device.protocol && vid == device.vid && pid == device.pid &&
            v2 == device.g3V2

    fun encode(): String = JSONObject().put("sha256", sha256).put("protocol", protocol)
        .put("vid", vid).put("pid", pid).put("v2", v2).put("model", model).toString()

    companion object {
        fun decode(record: String?): InterruptedFlash? {
            if (record == null || record.length > 1024) return null
            return try {
                val obj = JSONObject(record)
                InterruptedFlash(
                    obj.getString("sha256"), obj.getString("protocol"), obj.getInt("vid"),
                    obj.getInt("pid"), obj.getBoolean("v2"), obj.getString("model")
                ).takeIf {
                    it.sha256.matches(Regex("[0-9a-f]{64}")) && it.protocol in setOf("G1", "G2", "G3") &&
                        it.vid in 1..65535 && it.pid in 1..65535 &&
                        if (it.v2) it.protocol == "G3" && it.model.safeDisplayText() else it.model.isEmpty()
                }
            } catch (_: org.json.JSONException) {
                null
            }
        }
    }
}

/** Mutable only on the UI thread, except for the stop/reset boundary in [FlashAttempt]. */
internal class FlashSession(
    private var recovery: InterruptedFlash? = null,
    private val persistRecovery: (InterruptedFlash?) -> Boolean = { false }
) {
    class Scan(val id: Int, val candidate: GodoxUsbDeviceInfo) {
        @Volatile var obsolete = false
    }
    data class Safety(val message: String, val allowed: Boolean = false, val manual: Boolean = false)

    private var nextId = 0
    var scan: Scan? = null
        private set
    var device: GodoxUsbDeviceInfo? = null
        private set
    var firmware: FirmwareProbe.FirmwareInfo? = null
        private set
    var importing = false
        private set
    var confirmed = false
        private set
    var active: FlashAttempt? = null
        private set
    private var rescanPending = false

    fun beginImport() {
        check(active == null && !importing)
        firmware = null
        confirmed = false
        importing = true
    }

    fun finishImport(result: FirmwareProbe.FirmwareInfo?) {
        check(importing)
        firmware = result
        importing = false
        confirmed = false
    }

    fun confirm(checked: Boolean) {
        confirmed = checked && active == null && !importing && device != null && firmware?.valid == true
    }

    fun beginScan(devices: List<GodoxUsbDeviceInfo>): Scan? {
        if (active != null) {
            rescanPending = true
            return null
        }
        invalidate()
        val candidate = devices.singleOrNull() ?: return null
        return Scan(++nextId, candidate).also { scan = it }
    }

    private fun invalidate() {
        scan?.obsolete = true
        scan = null
        device = null
        confirmed = false
    }

    /** Permission and probe callbacks can arrive after a detach or a newer scan of the same path. */
    fun resolve(ticket: Scan, result: GodoxUsbDeviceInfo?, live: UsbIdentity?, permitted: Boolean): Boolean {
        if (scan !== ticket) return false
        invalidate()
        if (result == null || !permitted || result.identity != live || result.identity != ticket.candidate.identity ||
            result.protocol != ticket.candidate.protocol || GodoxUsbCatalog.protocol(result.vid, result.pid) != result.protocol ||
            result.g3V2 && result.g3DeviceId.isBlank()) return false
        device = result
        return true
    }

    fun detach(identity: UsbIdentity): Boolean {
        if ((device ?: scan?.candidate)?.identity != identity) return false
        active?.takeUnless { it.dryRun }?.stop(detached = true)
        invalidate()
        return true
    }

    fun safety(dryRun: Boolean, permitted: Boolean): Safety {
        if (importing) return Safety("正在读取固件，请等待校验完成。")
        val fw = firmware ?: return Safety(recovery?.let {
            "上次 ${it.protocol} 刷写未确认完成。请重新导入原固件（SHA-256 前 16 位 ${it.sha256.take(16)}），重连后从头刷写。"
        } ?: "请先选择 .bin、.dfu、.fri 或 .zip 固件文件。")
        if (!fw.valid) return Safety("固件校验未通过：${fw.errors.joinToString("；")}")
        if (fw.target != null && (!fw.checksumVerified || fw.target.generation != fw.protocol)) {
            return Safety("清单校验失败或固件协议不符，请重新导入。")
        }
        if (dryRun) return Safety("仅演示 ${fw.protocol} 刷写进度，不连接或写入硬件。", allowed = true)
        val dev = device ?: return Safety("等待 ${fw.protocol} 设备完成授权和识别。")
        if (!permitted) return Safety("USB 授权失效，请重新扫描。")
        if (fw.protocol != dev.protocol) return Safety("协议不匹配。设备为 ${dev.protocol}，固件为 ${fw.protocol}。")
        val retry = recovery?.takeIf { it.sha256 == fw.sha256 }
        if (retry != null && !retry.matchesTransport(dev)) {
            return Safety("重连设备与中断前的目标不符，请接回原设备并重新扫描。")
        }
        when (fw.protocol) {
            "G1", "G2" -> if (fw.expectedVid != dev.vid || fw.expectedPid != dev.pid) {
                return Safety("${fw.protocol} 目标芯片或 USB 标识与设备不匹配，请检查固件。")
            }
            "G3" -> {
                if (dev.g3V2) {
                    if (!FirmwareProbe.g3DeviceIdMatchesFirmware(dev.g3DeviceId, fw)) {
                        return Safety("设备上报「${dev.g3DeviceId}」，与所选版本不能自动匹配。可手动选版刷写。", confirmed, manual = true)
                    }
                    // A ZIP checksum alone cannot bind a bare ARM image to the selected model.
                    if (recovery == null && fw.target?.catalogMatched != false && ((!fw.fromZip && fw.target == null) || fw.g3IsV2Container)) {
                        return Safety("G3 V2.0 型号「${dev.g3DeviceId}」匹配。开刷前将再次握手。", true)
                    }
                } else if (!FirmwareProbe.isG3RawImage(fw)) {
                    return Safety("设备未响应 G3 V2.0 握手，无法写入 V2.0 容器。请重连并重新扫描。")
                }
            }
            else -> return Safety("协议不受支持。")
        }
        val prompt = when {
            retry != null -> "上次刷写中断。请再次核对原设备和固件，确认后从头完整刷写。"
            recovery != null -> "此次固件与上次中断时不同。请核对目标和文件，确认要开始新的完整刷写。"
            fw.target?.catalogMatched == false -> "历史清单未核实该目标的版本，请核对机身型号、版本和文件来源后确认。"
            confirmed -> "已手动选定版本。请在刷写期间保持 OTG 连接。"
            dev.g3V2 && fw.fromZip -> "包内裸镜像没有内嵌型号，请核对所选文件、机身型号、卡口及硬件版本。"
            else -> "设备无法上报准确型号，请核对「${fw.filename}」与机身型号、卡口及硬件版本。"
        }
        return Safety(prompt, allowed = confirmed, manual = true)
    }

    /** Re-read the actual USB list at the point of dispatch. Never trust a stale enabled button. */
    fun beginFlash(dryRun: Boolean, live: UsbIdentity?, permitted: Boolean): FlashAttempt? {
        if (active != null || !safety(dryRun, permitted).allowed) return null
        if (!dryRun && (live == null || live != device?.identity)) {
            invalidate()
            return null
        }
        if (scan != null) {
            invalidate()
            rescanPending = true
        }
        val manual = confirmed
        confirmed = false
        return FlashAttempt(requireNotNull(firmware), if (dryRun) null else requireNotNull(device),
            recovery, manual, persistRecovery).also { active = it }
    }

    /** Drop the old USB handle even on success. Only discovery can be queued, never another write. */
    fun finish(attempt: FlashAttempt): Boolean {
        check(active === attempt)
        active = null
        if (attempt.device != null) {
            // Opening, probing or preflight may have failed before this attempt owned the marker.
            recovery = attempt.recovery
            invalidate()
        }
        return rescanPending.also { rescanPending = false }
    }
}

internal class FlashAttempt(
    val firmware: FirmwareProbe.FirmwareInfo,
    val device: GodoxUsbDeviceInfo?,
    previousRecovery: InterruptedFlash?,
    val manual: Boolean = false,
    private val persistRecovery: (InterruptedFlash?) -> Boolean
) {
    private enum class State { RUNNING, CANCELLED, DETACHED, RESETTING, COMPLETED }
    private val state = AtomicReference(State.RUNNING)
    @Volatile var bootStarted = false
        private set
    @Volatile var recovery = previousRecovery
        private set
    private var erasePrepared = false
    val dryRun get() = device == null
    val detached get() = state.get() == State.DETACHED
    val stopped get() = state.get().let { it == State.DETACHED || it == State.CANCELLED }
    val canStop get() = state.get() == State.RUNNING
    val completed get() = state.get() == State.COMPLETED

    fun stop(detached: Boolean = false) =
        state.compareAndSet(State.RUNNING, if (detached) State.DETACHED else State.CANCELLED)

    private fun replaceRecovery(next: InterruptedFlash?): Boolean {
        fun commit(value: InterruptedFlash?) = try {
            persistRecovery(value)
        } catch (_: RuntimeException) {
            false
        }
        if (!commit(next)) {
            // SharedPreferences updates its process cache before reporting a disk failure.
            commit(recovery)
            return false
        }
        recovery = next
        return true
    }

    /** Called synchronously by the flasher before the first destructive transfer. */
    fun onProgress(stage: String, checkLiveDevice: () -> Unit = {}) {
        if (stopped) throw TransportError(if (detached) "USB 连接中断" else "操作已中止")
        if (stage == "erase" && device != null && !erasePrepared) {
            checkLiveDevice()
            if (stopped) throw TransportError("设备已断开或操作已中止")
            if (!replaceRecovery(InterruptedFlash(firmware, device))) {
                throw TransportError("无法保存恢复记录，已在擦除前停止")
            }
            erasePrepared = true
        }
        if (stage == "boot" || stage == "reset") bootStarted = true
        if (stage == "reset") state.compareAndSet(State.RUNNING, State.RESETTING)
        if (stage == "done") {
            if (!dryRun && !erasePrepared) throw TransportError("未记录本次刷写，不能确认完成")
            val expected = if (dryRun || firmware.protocol == "G3") State.RUNNING else State.RESETTING
            if (!state.compareAndSet(expected, State.COMPLETED)) {
                throw TransportError("刷写中断或启动未确认")
            }
            if (!dryRun) replaceRecovery(null)
        }
        if (stopped) throw TransportError(if (detached) "USB 连接中断" else "操作已中止")
    }
}
