package io.github.vailella.lumaflash.flasher

import io.github.vailella.lumaflash.V100Image

import org.json.JSONObject
import java.util.concurrent.atomic.AtomicReference

/** The app-private restart marker contains no document URI, file name, bytes or USB path. */
internal data class InterruptedFlash(
    val sha256: String, val protocol: String, val vid: Int, val pid: Int, val v2: Boolean, val model: String
) {
    constructor(firmware: FirmwareProbe.FirmwareInfo, device: GodoxUsbDeviceInfo) : this(
        firmware.sha256, device.protocol, device.vid, device.pid, device.g3V2,
        if (device.g3V2) device.g3DeviceId else ""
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
    enum class PairingSource(val label: String) {
        FILE_AS_IS("保留文件的配对配置"),
        FULL_DEFAULT("完整固件默认配对配置"),
        CUSTOM("自定义配对配置"),
        DOWNLOADED_AS_IS("保留下载来源的配对配置"),
        RELEASE_PACK("沿用更新包发布时的配对配置")
    }

    enum class PackInput { CONFIRM_IMPORTED_ARCHIVE, CONFIRMED, UNAVAILABLE }

    class Scan(val id: Int, val candidate: GodoxUsbDeviceInfo) {
        @Volatile var obsolete = false
    }
    data class Safety(
        val message: String, val allowed: Boolean = false, val manual: Boolean = false,
        val conflict: Boolean = false
    )

    data class WriteReview(
        val title: String, val message: String, val action: String,
        val conflict: Boolean, private val revision: Long
    )

    private var nextId = 0
    private var reviewRevision = 0L
    var scan: Scan? = null
        private set
    var device: GodoxUsbDeviceInfo? = null
        private set
    var firmware: FirmwareProbe.FirmwareInfo? = null
        private set
    private var pendingPairing: PairingSource? = null
    var firmwarePairing: PairingSource? = null
        private set
    var importing = false
        private set
    var confirmed = false
        private set
    var active: FlashAttempt? = null
        private set
    private var rescanPending = false

    val hasAlternate: Boolean
        get() {
            val target = firmware?.target ?: return false
            return recovery == null && target.catalogMatched && target.generation == "G3" &&
                device?.g3V2 == false && when (target.id) {
                    "ad200", "ad200a", "x2ts", "x2ts_v1", "x2tc_v1", "x2tc_z01", "x2tn", "x2tn_z01" -> true
                    else -> false
                }
        }

    fun beginImport(source: PairingSource = PairingSource.FILE_AS_IS) {
        require(source != PairingSource.RELEASE_PACK)
        startImport(source)
    }

    fun beginReleasePackImport(accepted: Boolean): Boolean {
        if (!accepted || active != null || importing) return false
        startImport(PairingSource.RELEASE_PACK)
        return true
    }

    /** A verified local archive is sometimes discovered to be a delta only when a member is opened. */
    fun packInput(): PackInput = if (!importing || active != null) {
        PackInput.UNAVAILABLE
    } else when (pendingPairing) {
        PairingSource.FILE_AS_IS -> PackInput.CONFIRM_IMPORTED_ARCHIVE
        PairingSource.RELEASE_PACK -> PackInput.CONFIRMED
        else -> PackInput.UNAVAILABLE
    }

    fun confirmImportedReleasePack(accepted: Boolean): Boolean {
        if (!accepted || packInput() != PackInput.CONFIRM_IMPORTED_ARCHIVE) return false
        pendingPairing = PairingSource.RELEASE_PACK
        return true
    }

    private fun startImport(source: PairingSource) {
        check(active == null && !importing)
        reviewRevision++
        firmware = null
        firmwarePairing = null
        pendingPairing = source
        confirmed = false
        importing = true
    }

    fun finishImport(result: FirmwareProbe.FirmwareInfo?) {
        check(importing)
        firmware = result
        firmwarePairing = pendingPairing.takeIf { result?.valid == true }
        pendingPairing = null
        importing = false
        confirmed = false
    }

    fun confirm(checked: Boolean) {
        val next = checked && active == null && !importing && device != null && firmware?.valid == true
        if (next != confirmed) reviewRevision++
        confirmed = next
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
        reviewRevision++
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
            result.g3V2 && !result.g3DeviceId.safeDisplayText()) return false
        device = result
        return true
    }

    fun detach(identity: UsbIdentity): Boolean {
        if ((device ?: scan?.candidate)?.identity != identity) return false
        active?.takeUnless { it.dryRun }?.stop(detached = true)
        invalidate()
        return true
    }

    /** Keep the device report separate from the selected target and the actual file. */
    private fun modelComparison(dev: GodoxUsbDeviceInfo, fw: FirmwareProbe.FirmwareInfo) = buildString {
        val reported = dev.g3DeviceId.takeIf { dev.g3V2 && it.safeDisplayText() }
        val embedded = fw.g3ContainerName.takeIf { fw.g3IsV2Container && it.safeDisplayText() }
        val selected = fw.target?.displayChoiceLabel() ?: when {
            fw.v100Single -> V100Image.TITLE + "（文件内标注）"
            embedded != null -> embedded + "（文件内标注）"
            fw.modelHint.safeDisplayText() -> fw.modelHint + "（根据文件名推测）"
            else -> "无法识别，请核对文件来源"
        }
        append("设备型号　").append(reported ?: if (fw.v100Single) "G3 Legacy 未报告" else "设备未报告，请查看机身")
        append("\n固件型号　").append(selected)
        if (fw.target != null && embedded != null) append("\n文件内标注　").append(embedded)
        append("\n所选文件　").append(fw.filename)
    }

    fun reviewWrite(permitted: Boolean): WriteReview? {
        val dev = device ?: return null
        val fw = firmware ?: return null
        val check = safety(false, permitted)
        if (!check.allowed || active != null || scan != null) return null
        val warning = when {
            fw.v100Single -> V100Image.NOTE + " 请先准备恢复文件。"
            check.conflict -> "型号不匹配，请核对卡口和硬件版本，或返回重选固件。" + VERSION_EVIDENCE
            check.manual && hasAlternate -> "请核对型号、卡口和升级协议，确认写入所选版本。" + TRIAL_HINT
            check.manual -> "请再次核对本机型号、卡口及硬件版本。" + VERSION_EVIDENCE
            else -> "写入会更换设备中的固件。"
        }
        return WriteReview(
            if (check.conflict) "型号不一致，请再次核对" else "确认写入真机？",
            modelComparison(dev, fw) + "\n配对配置　" + requireNotNull(firmwarePairing).label +
                "\n\n" + warning + "\n\n写入期间请保持供电，不要拔线。",
            if (check.conflict) "仍要写入真机" else "确认写入真机",
            check.conflict, reviewRevision
        )
    }

    fun safety(dryRun: Boolean, permitted: Boolean): Safety {
        if (importing) return Safety("正在读取固件，请等待校验完成。")
        val fw = firmware ?: return Safety(recovery?.let {
            "上次写入未确认完成。请重新导入相同固件（文件指纹以 ${it.sha256.take(16)} 开头），重连后从头刷写。"
        } ?: "请先选择设备和固件。可用「模拟引闪」测试分组和灯具设置。")
        if (!fw.valid) return Safety("固件校验未通过：${fw.errors.joinToString("；")}")
        if (fw.target != null && (!fw.checksumVerified || fw.target.generation != fw.protocol)) {
            return Safety("清单校验失败或固件协议不符，请重新导入。")
        }
        if (dryRun) return Safety("模拟刷写，不连接设备。", allowed = true)
        val dev = device ?: return Safety("准备写入时请先连接设备，允许手机读取设备信息。")
        if (!permitted) return Safety("设备访问权限已失效，请重新检查连接。")
        if (fw.protocol != dev.protocol) return Safety("固件与设备的升级方式不一致。请核对型号和版本。")
        val retry = recovery?.takeIf { it.sha256 == fw.sha256 }
        if (retry != null && !retry.matchesTransport(dev)) {
            return Safety("重连设备与中断前的目标不符，请接回原设备并重新扫描。")
        }
        when (fw.protocol) {
            "G1", "G2" -> if (fw.expectedVid != dev.vid || fw.expectedPid != dev.pid) {
                return Safety("设备和固件不匹配。请检查型号和硬件版本。")
            }
            "G3" -> {
                if (fw.v100Single) {
                    if (dev.g3V2 || fw.expectedVid != dev.vid || fw.expectedPid != dev.pid ||
                        !FirmwareProbe.isG3RawImage(fw)) return Safety("V100 单触点需要 G3 Legacy。")
                    return Safety((if (recovery != null) "曾有写入中断，将从头完整刷写。" else "") +
                        V100Image.NOTE + " 设备信息仅供参考。", allowed = true)
                }
                if (dev.g3V2) {
                    if (!FirmwareProbe.g3DeviceIdMatchesFirmware(dev.g3DeviceId, fw)) {
                        return Safety(
                            "型号无法自动匹配\n" + modelComparison(dev, fw) +
                                "\n请核对型号、卡口和硬件版本。" + VERSION_EVIDENCE,
                            allowed = confirmed, manual = true, conflict = true
                        )
                    }
                    // A ZIP checksum alone cannot bind a bare ARM image to the selected model.
                    if (recovery == null && fw.target?.catalogMatched != false && ((!fw.fromZip && fw.target == null) || fw.g3IsV2Container)) {
                        return Safety("型号「${dev.g3DeviceId}」匹配。写入前将再次检查连接。", true)
                    }
                } else if (!FirmwareProbe.isG3RawImage(fw)) {
                    return Safety("设备未报告此固件需要的硬件版本。请重新连接并检查。")
                }
            }
            else -> return Safety("协议不受支持。")
        }
        val prompt = when {
            retry != null -> "上次刷写中断。请再次核对原设备和固件，确认后从头完整刷写。"
            recovery != null -> "此次固件与上次中断时不同。请核对目标和文件，确认要开始新的完整刷写。"
            fw.target?.catalogMatched == false -> "历史清单未核实该目标的版本，请核对机身型号、版本和文件来源后确认。"
            confirmed -> "已手动选定版本。写入时请保持供电，不要拔线。"
            hasAlternate -> "请核对型号、卡口和升级协议。" + TRIAL_HINT
            dev.g3V2 && fw.fromZip -> "文件没有内嵌型号，请核对机身型号、卡口及硬件版本。"
            else -> "设备未报告完整型号，请核对「${fw.filename}」与本机型号、卡口及硬件版本。" + VERSION_EVIDENCE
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
        reviewRevision++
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
