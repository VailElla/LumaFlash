package io.github.vailella.lumaflash.flasher

import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.Locale

class G2ProtocolError(message: String, cause: Throwable? = null) : RuntimeException(message, cause)

data class FlashSector(
    val start: Long,
    val size: Long,
    val readable: Boolean = true,
    val erasable: Boolean = true,
    val writable: Boolean = true
) {
    val end: Long get() = start + size
}

/**
 * Godox G2 (STM32 ST DfuSe v1.1a) 刷写状态机。擦除前核对设备报告的全部目标区间。
 */
class G2Flasher(
    private val tx: DfuControlTransport,
    private val iface: Int = tx.interfaceId,
    transferSize: Int? = null
) {
    enum class BootResult { MANIFEST_CONFIRMED, DISCONNECTED_BEFORE_CONFIRMATION }

    companion object {
        const val DFU_DNLOAD = 0x01
        const val DFU_UPLOAD = 0x02
        const val DFU_GETSTATUS = 0x03
        const val DFU_CLRSTATUS = 0x04
        const val DFU_ABORT = 0x06

        const val DFUSE_CMD_SET_ADDRESS = 0x21
        const val DFUSE_CMD_ERASE = 0x41

        const val STATE_DFU_IDLE = 2
        const val STATE_DFU_DNLOAD_SYNC = 3
        const val STATE_DFU_DNBUSY = 4
        const val STATE_DFU_DNLOAD_IDLE = 5
        const val STATE_DFU_MANIFEST = 7
        const val STATE_DFU_ERROR = 10

        private val SEG_RE = Regex("^\\s*(\\d+)\\*(\\d+)\\s*([BKMbkm]?)\\s*([a-gA-G])\\s*$")

        fun parseMemoryLayout(desc: String): List<FlashSector> {
            val parts = desc.split('/')
            if (parts.size < 3 || parts.size % 2 == 0 ||
                !parts.first().trim().equals("@Internal Flash", ignoreCase = true)) return emptyList()

            val sectors = mutableListOf<FlashSector>()
            var idx = 1
            while (idx + 1 < parts.size) {
                val addrStr = parts[idx].trim().removePrefix("0x").removePrefix("0X")
                val segsStr = parts[idx + 1].trim()
                idx += 2
                var addr = addrStr.toLongOrNull(16) ?: return emptyList()
                if (addr !in 0x08000000L until 0x09000000L || addr < (sectors.lastOrNull()?.end ?: 0L)) {
                    return emptyList()
                }
                for (seg in segsStr.split(',')) {
                    val m = SEG_RE.matchEntire(seg) ?: return emptyList()
                    val count = m.groupValues[1].toIntOrNull() ?: return emptyList()
                    val szNum = m.groupValues[2].toLongOrNull() ?: return emptyList()
                    if (count !in 1..(16384 - sectors.size) || szNum !in 1L..0x1000000L) return emptyList()
                    val mult = when (m.groupValues[3].uppercase(Locale.US)) {
                        "B", "" -> 1L
                        "K" -> 1024L
                        "M" -> 1024L * 1024L
                        else -> 1L
                    }
                    val permVal = m.groupValues[4].lowercase(Locale.US)[0] - 'a' + 1
                    val r = (permVal and 1) != 0
                    val e = (permVal and 2) != 0
                    val w = (permVal and 4) != 0
                    val secSize = szNum * mult
                    if (secSize * count > 0x09000000L - addr) return emptyList()
                    repeat(count) {
                        sectors.add(FlashSector(addr, secSize, r, e, w))
                        addr += secSize
                    }
                }
            }
            return sectors
        }

        fun validateRangeAgainstSectors(
            sectors: List<FlashSector>, start: Long, size: Int, verify: Boolean = false
        ): List<Long> {
            if (sectors.isEmpty()) throw G2ProtocolError("无法确认 Flash 物理布局，禁止擦除")
            if (size <= 0 || start !in 0x08000000L until 0x09000000L || start + size > 0x09000000L) {
                throw G2ProtocolError("G2 目标区间无效")
            }
            val end = start + size.toLong()
            val minAddr = sectors.minOf { it.start }
            val maxAddr = sectors.maxOf { it.end }
            if (start < minAddr || end > maxAddr) {
                throw G2ProtocolError(
                    "固件目标区间 0x${start.toString(16)}..0x${end.toString(16)}（${size}B）" +
                        "超出设备 Flash 物理边界 0x${minAddr.toString(16)}..0x${maxAddr.toString(16)}，已禁止擦除防变砖！"
                )
            }
            val overlapping = sectors.filter { it.start < end && it.end > start }.sortedBy { it.start }
            if (overlapping.isEmpty()) {
                throw G2ProtocolError("目标地址未命中任何有效 Flash 扇区，已拒绝擦除")
            }
            val protected = overlapping.firstOrNull { !(it.erasable && it.writable) }
            if (protected != null) {
                throw G2ProtocolError(
                    "目标地址触及只读/受保护 Bootloader 分区 (0x${protected.start.toString(16)}..0x${protected.end.toString(16)})，已禁止擦除防变砖！"
                )
            }
            if (verify && overlapping.any { !it.readable }) {
                throw G2ProtocolError("目标扇区不支持所选的回读校验，已禁止擦除")
            }
            var covered = start
            for (s in overlapping) {
                if (s.start > covered) {
                    throw G2ProtocolError("目标地址在 0x${covered.toString(16)} 处存在未映射 Flash 空洞，已拒绝擦除")
                }
                covered = maxOf(covered, minOf(end, s.end))
            }
            if (covered < end) {
                throw G2ProtocolError("目标地址尾部超出可写 Flash 边界，已拒绝擦除")
            }
            return overlapping.map { it.start }
        }
    }

    private val xferSize: Int = (transferSize ?: tx.getDfuTransferSize()).also {
        if (it !in 64..4096) throw G2ProtocolError("DFU 传输尺寸非法")
    }

    private fun packAddrCmd(cmd: Int, addr: Long): ByteArray =
        ByteBuffer.allocate(5).order(ByteOrder.LITTLE_ENDIAN).put(cmd.toByte()).putInt(addr.toInt()).array()

    private fun readFlashLayout(): Pair<String, List<FlashSector>> {
        // A plausible string elsewhere in the descriptor table may belong to a different alt.
        val index = tx.getDfuInterfaceStringIndex(0)?.takeIf { it in 1..255 }
            ?: throw G2ProtocolError("当前 G2 接口 alt 0 缺少 iInterface，无法确认 Flash 布局，禁止擦除")
        val text = tx.getStringDescriptor(index).trim()
        val sectors = parseMemoryLayout(text)
        if (sectors.isEmpty()) throw G2ProtocolError("G2 内部 Flash 描述符无效，禁止擦除")
        return text to sectors
    }

    fun flash(
        fw: FirmwareProbe.FirmwareInfo,
        verify: Boolean = true,
        progressCb: ((stage: String, done: Int, total: Int, msg: String) -> Unit)? = null,
        cancelCheck: (() -> Boolean)? = null
    ): BootResult {
        if (iface != tx.interfaceId) throw G2ProtocolError("G2 操作接口与当前 DFU 接口不符，禁止擦除")
        if (!fw.valid || fw.protocol != "G2" || fw.formatId != "G2_DFU" || fw.g2Targets.isEmpty() ||
            fw.g2Targets.any { it.altSetting != 0 || it.elements.isEmpty() }) {
            throw G2ProtocolError("G2 固件无效或非内部 Flash 目标")
        }
        val allElems = fw.g2Targets.flatMap { it.elements }
        val totalBytes = allElems.sumOf { it.size }
        if (totalBytes <= 0) throw G2ProtocolError("G2 固件所有 Element 均为空")

        progressCb?.invoke("init", 0, totalBytes, "正在初始化 STM32 ST DfuSe 并读取 Flash 扇区布局...")
        val dfu = DfuSession(tx, iface, "G2", cancelCheck)
        fun setAddressPointer(address: Long) {
            dfu.dnload(0, packAddrCmd(DFUSE_CMD_SET_ADDRESS, address))
            dfu.waitReady("设置地址指针 0x${address.toString(16)}")
        }
        dfu.makeIdle()
        val (layoutStr, sectors) = readFlashLayout()
        progressCb?.invoke("init", 0, totalBytes, "Flash 映射: $layoutStr (xfer=${xferSize}B)")

        // Validate every range before the first erase. A missing map cannot protect the bootloader.
        val eraseAddrs = LinkedHashSet<Long>()
        for (el in allElems) {
            if (el.size > 65534L * xferSize) throw G2ProtocolError("G2 块号超出范围")
            eraseAddrs.addAll(validateRangeAgainstSectors(sectors, el.address, el.size, verify))
        }

        // 擦除扇区
        var erased = 0
        for (addr in eraseAddrs) {
            progressCb?.invoke("erase", erased, eraseAddrs.size, "正在擦除 G2 扇区 0x${addr.toString(16)}")
            dfu.dnload(0, packAddrCmd(DFUSE_CMD_ERASE, addr))
            dfu.waitReady("擦除扇区 0x${addr.toString(16)}", erase = true)
            erased++
        }

        // 写入数据
        var written = 0
        for (el in allElems) {
            setAddressPointer(el.address)
            var blockNum = 0
            var pos = 0
            while (pos < el.size) {
                val len = minOf(xferSize, el.size - pos)
                val chunk = el.data.copyOfRange(pos, pos + len)
                dfu.dnload(2 + blockNum, chunk)
                dfu.waitReady("写入块 #$blockNum @ 0x${(el.address + pos).toString(16)}")
                pos += len
                written += len
                blockNum++
                progressCb?.invoke("write", written, totalBytes, "正在写入 G2 STM32 ($written/$totalBytes 字节)")
            }
        }

        // 可选回读校验
        if (verify) {
            var verified = 0
            for (el in allElems) {
                setAddressPointer(el.address)
                dfu.abort()
                var blockNum = 0
                var pos = 0
                while (pos < el.size) {
                    val len = minOf(xferSize, el.size - pos)
                    val readBack = dfu.upload(2 + blockNum, len)
                    val expected = el.data.copyOfRange(pos, pos + len)
                    if (!readBack.contentEquals(expected)) {
                        throw G2ProtocolError("G2 回读校验失败！地址 0x${(el.address + pos).toString(16)} 处字节不一致")
                    }
                    pos += len
                    verified += len
                    blockNum++
                    progressCb?.invoke("verify", verified, totalBytes, "正在回读校验 G2 ($verified/$totalBytes 字节)")
                }
                dfu.abort()
            }
        }

        val entryAddr = allElems.first().address
        progressCb?.invoke("boot", totalBytes, totalBytes, "正在退出 DFU 并启动固件 (0x${entryAddr.toString(16)})...")
        setAddressPointer(entryAddr)
        dfu.dnload(0, ByteArray(0))
        try {
            dfu.finishManifest()
        } catch (_: UsbDisconnected) {
            // This can be a fast reset, but without state 7 the host cannot confirm it.
            progressCb?.invoke("boot", totalBytes, totalBytes, "G2 已断开，未收到启动确认，请重启并核对版本")
            return BootResult.DISCONNECTED_BEFORE_CONFIRMATION
        }
        progressCb?.invoke("reset", totalBytes, totalBytes, "G2 已确认进入 dfuMANIFEST，正在复位…")
        progressCb?.invoke("done", totalBytes, totalBytes, "G2 STM32 DfuSe 刷写完成（$totalBytes 字节）")
        return BootResult.MANIFEST_CONFIRMED
    }
}
