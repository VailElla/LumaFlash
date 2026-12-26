package io.github.vailella.lumaflash.flasher

import android.hardware.usb.UsbConstants
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbDeviceConnection
import android.hardware.usb.UsbEndpoint
import android.hardware.usb.UsbInterface
import android.hardware.usb.UsbManager
import java.io.Closeable

open class TransportError(message: String, cause: Throwable? = null) : RuntimeException(message, cause)

class UsbDisconnected : TransportError("USB 设备已断开或失去授权，请重连并重新扫描")

internal data class UsbIdentity(val name: String, val vid: Int, val pid: Int)
internal val UsbDevice.identity get() = UsbIdentity(deviceName, vendorId, productId)
internal val GodoxUsbDeviceInfo.identity get() = UsbIdentity(deviceName, vid, pid)

private fun UsbManager.ensureConnected(device: UsbDevice) {
    val live = deviceList[device.deviceName]
    if (live == null || live.identity != device.identity || !hasPermission(live)) throw UsbDisconnected()
}

private fun UsbManager.openClaimed(device: UsbDevice, iface: UsbInterface): UsbDeviceConnection {
    ensureConnected(device)
    val connection = openDevice(device) ?: throw TransportError("无法打开 USB 设备，请重新授权")
    try {
        if (!connection.claimInterface(iface, true)) throw TransportError("USB 接口被占用，请关闭其他刷写应用并重连")
        return connection
    } catch (e: Throwable) {
        connection.close()
        throw e
    }
}

internal fun checkHidWrite(count: Int) {
    if (count != 64) throw TransportError("USB HID 写入不完整（$count/64 字节），请检查 OTG 连接")
}

interface HidTransport : Closeable {
    /**
     * 发送 65 字节逻辑 G3 HID 报告（第 0 字节为 ReportID=0x00，后 64 字节为 HID 载荷）。
     * Android USB Host 底层自动剥离前导 ReportID=0x00 后发送 64 字节 USB Interrupt/Control 报文。
     */
    fun writeReport(report65: ByteArray)

    /** 读取一包 HID 输入报告（返回 64B 或 65B，超时返回空数组）。 */
    fun readReport(timeoutMs: Int = 500): ByteArray
}

interface DfuControlTransport : Closeable {
    val interfaceId: Int get() = 0
    fun controlOut(bmRequestType: Int, bRequest: Int, wValue: Int, wIndex: Int, data: ByteArray, timeoutMs: Int = 5000): Int
    fun controlIn(bmRequestType: Int, bRequest: Int, wValue: Int, wIndex: Int, length: Int, timeoutMs: Int = 5000): ByteArray
    fun getStringDescriptor(index: Int): String
    fun getDfuTransferSize(): Int
    fun getDfuInterfaceStringIndex(altSetting: Int = 0): Int?
}

data class GodoxUsbDeviceInfo(
    val deviceName: String,
    val vid: Int,
    val pid: Int,
    val protocol: String,      // "G1" | "G2" | "G3"
    val description: String,
    val usbDevice: UsbDevice?,
    val g3V2: Boolean = false,
    val g3DeviceId: String = ""
) {
    val vidPidHex: String
        get() = String.format("0x%04X:0x%04X", vid, pid)

    fun displayTitle(): String = when {
        protocol == "G3" && g3V2 && g3DeviceId.isNotEmpty() -> "G3 V2.0 · $g3DeviceId ($vidPidHex)"
        protocol == "G3" && g3V2 -> "G3 V2.0 设备 ($vidPidHex)"
        protocol == "G3" -> "G3 Legacy 设备 ($vidPidHex)"
        protocol == "G2" -> "G2 STM32 DFU ($vidPidHex)"
        protocol == "G1" -> "G1 Atmel XMEGA DFU ($vidPidHex)"
        else -> "$description ($vidPidHex)"
    }
}

object GodoxUsbCatalog {
    const val VID_STM = 0x0483
    const val PID_G3_HID = 0x572B
    const val PID_G2_DFU = 0xDF11

    const val VID_SILABS = 0x10C4
    const val PID_G3_SILABS = 0x82CD

    const val VID_ATMEL = 0x03EB
    const val PID_G1_B1 = 0x2FEA
    const val PID_G1_A1U = 0x2FED

    internal fun protocol(vid: Int, pid: Int): String? = when {
        vid == VID_STM && pid == PID_G3_HID -> "G3"
        vid == VID_SILABS && pid == PID_G3_SILABS -> "G3"
        vid == VID_STM && pid == PID_G2_DFU -> "G2"
        vid == VID_ATMEL && (pid == PID_G1_B1 || pid == PID_G1_A1U) -> "G1"
        else -> null
    }

    fun classify(dev: UsbDevice): GodoxUsbDeviceInfo? {
        val protocol = protocol(dev.vendorId, dev.productId) ?: return null
        return GodoxUsbDeviceInfo(
            deviceName = dev.deviceName,
            vid = dev.vendorId,
            pid = dev.productId,
            protocol = protocol,
            description = dev.productName.orEmpty(),
            usbDevice = dev
        )
    }
}

/**
 * Android USB Host 原生 G3 HID 传输层（基于 UsbDeviceConnection.bulkTransfer on Interrupt EP / Control SET_REPORT）。
 *
 * 关键细节：Windows HidD/WriteFile 要求前导 1 字节 ReportID=0x00（总长 65B），而 Linux/Android
 * USB Host 直接操作 USB Interrupt 端点时，无 ReportID 的 HID 报告恰好为 64 字节！
 */
class AndroidHidTransport(
    private val usbManager: UsbManager,
    private val device: UsbDevice
) : HidTransport {

    private var connection: UsbDeviceConnection? = null
    private var usbInterface: UsbInterface? = null
    private var epOut: UsbEndpoint? = null
    private var epIn: UsbEndpoint? = null

    init {
        open()
    }

    private fun open() {
        var chosenIf: UsbInterface? = null
        var chosenOut: UsbEndpoint? = null
        var chosenIn: UsbEndpoint? = null

        for (i in 0 until device.interfaceCount) {
            val iface = device.getInterface(i)
            var curOut: UsbEndpoint? = null
            var curIn: UsbEndpoint? = null
            for (e in 0 until iface.endpointCount) {
                val ep = iface.getEndpoint(e)
                if (ep.type == UsbConstants.USB_ENDPOINT_XFER_INT || ep.type == UsbConstants.USB_ENDPOINT_XFER_BULK) {
                    if (ep.direction == UsbConstants.USB_DIR_OUT && curOut == null) curOut = ep
                    if (ep.direction == UsbConstants.USB_DIR_IN && curIn == null) curIn = ep
                }
            }
            if (curIn != null) {
                chosenIf = iface
                chosenOut = curOut
                chosenIn = curIn
                if (iface.interfaceClass == UsbConstants.USB_CLASS_HID) break
            }
        }
        val iface = chosenIf ?: throw TransportError("未找到带输入端点的 USB HID 接口")
        connection = usbManager.openClaimed(device, iface)
        usbInterface = iface
        epOut = chosenOut
        epIn = chosenIn
    }

    override fun writeReport(report65: ByteArray) {
        val conn = connection ?: throw TransportError("USB HID 连接已关闭")
        val iface = usbInterface ?: throw TransportError("USB HID 接口未打开")
        // 剥离 Windows 兼容的前导 0x00 ReportID，取 64 字节载荷
        require(report65.size == 65 && report65[0] == 0.toByte()) { "G3 HID 报告应为 65 字节，报告 ID 为 0" }
        val payload64 = report65.copyOfRange(1, 65)

        val outEp = epOut
        if (outEp != null) {
            val sent = conn.bulkTransfer(outEp, payload64, payload64.size, 3000)
            checkHidWrite(sent)
        } else {
            // 无 Interrupt OUT 端点时退回标准 HID SET_REPORT (Output Report, ID=0)
            val rc = conn.controlTransfer(
                0x21,       // Host-to-Device | Class | Interface
                0x09,       // HID SET_REPORT
                0x0200,     // Report Type=Output(2), Report ID=0
                iface.id,
                payload64,
                payload64.size,
                3000
            )
            checkHidWrite(rc)
        }
    }

    override fun readReport(timeoutMs: Int): ByteArray {
        val conn = connection ?: throw TransportError("USB HID 连接已关闭")
        val inEp = epIn ?: throw TransportError("USB HID 输入端点不可用")
        val buf = ByteArray(maxOf(64, inEp.maxPacketSize))
        val n = conn.bulkTransfer(inEp, buf, buf.size, maxOf(10, timeoutMs))
        if (n <= 0) {
            // Android uses the same return code for a timeout and an unplug.
            usbManager.ensureConnected(device)
            return ByteArray(0)
        }
        return buf.copyOf(n)
    }

    override fun close() {
        val conn = connection
        val iface = usbInterface
        connection = null
        usbInterface = null
        epOut = null
        epIn = null
        try {
            if (conn != null && iface != null) conn.releaseInterface(iface)
        } catch (_: Throwable) {
        }
        try {
            conn?.close()
        } catch (_: Throwable) {
        }
    }
}

/**
 * Android USB Host 原生 DFU Control 传输层（覆盖 G1 Atmel XMEGA DFU 与 G2 STM32 ST DfuSe）。
 */
class AndroidDfuTransport(
    private val usbManager: UsbManager,
    private val device: UsbDevice,
    private val altSetting: Int = 0
) : DfuControlTransport {

    private var connection: UsbDeviceConnection? = null
    private var usbInterface: UsbInterface? = null
    private var rawDescriptors: ByteArray = ByteArray(0)

    init {
        open()
    }

    private fun open() {
        var chosen: UsbInterface? = null
        for (i in 0 until device.interfaceCount) {
            val iface = device.getInterface(i)
            if (iface.alternateSetting == altSetting && iface.interfaceClass == 0xFE && iface.interfaceSubclass == 1) {
                chosen = iface
                break
            }
        }
        val iface = chosen ?: throw TransportError("没有找到指定的 DFU 接口（alt=$altSetting）")
        val conn = usbManager.openClaimed(device, iface)
        try {
            val hasAlternates = (0 until device.interfaceCount).any { i ->
                val other = device.getInterface(i)
                other.id == iface.id && other.alternateSetting != altSetting
            }
            if ((altSetting != 0 || hasAlternates) && !conn.setInterface(iface)) {
                throw TransportError("切换 DFU 接口失败")
            }
            rawDescriptors = conn.rawDescriptors ?: ByteArray(0)
            connection = conn
            usbInterface = iface
        } catch (e: Throwable) {
            conn.close()
            throw e
        }
    }

    override val interfaceId: Int get() = usbInterface?.id ?: throw TransportError("DFU 接口已关闭")

    override fun controlOut(
        bmRequestType: Int,
        bRequest: Int,
        wValue: Int,
        wIndex: Int,
        data: ByteArray,
        timeoutMs: Int
    ): Int {
        val conn = connection ?: throw TransportError("DFU USB 连接已关闭")
        val rc = conn.controlTransfer(
            bmRequestType,
            bRequest,
            wValue,
            wIndex,
            if (data.isEmpty()) null else data,
            data.size,
            timeoutMs
        )
        if (rc < 0) {
            usbManager.ensureConnected(device)
            throw TransportError("DFU controlOut 失败 (req=0x${bRequest.toString(16)}, wVal=$wValue, rc=$rc)")
        }
        return rc
    }

    override fun controlIn(
        bmRequestType: Int,
        bRequest: Int,
        wValue: Int,
        wIndex: Int,
        length: Int,
        timeoutMs: Int
    ): ByteArray {
        val conn = connection ?: throw TransportError("DFU USB 连接已关闭")
        val buf = ByteArray(length)
        val rc = conn.controlTransfer(
            bmRequestType,
            bRequest,
            wValue,
            wIndex,
            buf,
            length,
            timeoutMs
        )
        if (rc < 0) {
            usbManager.ensureConnected(device)
            throw TransportError("DFU controlIn 失败 (req=0x${bRequest.toString(16)}, wVal=$wValue, rc=$rc)")
        }
        return buf.copyOf(rc)
    }

    override fun getStringDescriptor(index: Int): String {
        if (index <= 0) return ""
        if (index == getDfuInterfaceStringIndex(altSetting)) {
            usbInterface?.name?.takeIf { it.isNotBlank() }?.let { return it }
        }
        val conn = connection ?: throw TransportError("DFU USB 连接已关闭")
        val buf = ByteArray(256)
        val rc = conn.controlTransfer(
            0x80,                   // Device-to-Host | Standard | Device
            0x06,                   // GET_DESCRIPTOR
            (0x03 shl 8) or (index and 0xFF),
            0x0409,                 // English (US)
            buf,
            buf.size,
            1500
        )
        if (rc < 0) usbManager.ensureConnected(device)
        if (rc < 4 || buf[1] != 0x03.toByte()) return ""
        val byteLen = buf[0].toInt() and 0xFF
        if (byteLen > rc || byteLen <= 2 || byteLen % 2 != 0) throw TransportError("USB 字符串描述符长度异常")
        return String(buf, 2, byteLen - 2, Charsets.UTF_16LE).trimEnd('\u0000')
    }

    override fun getDfuTransferSize(): Int {
        // 解析原始 USB 配置描述符中的 DFU Functional Descriptor (bDescriptorType = 0x21, len >= 9)
        var pos = 0
        while (pos + 2 <= rawDescriptors.size) {
            val len = rawDescriptors[pos].toInt() and 0xFF
            if (len < 2 || pos + len > rawDescriptors.size) break
            val dtype = rawDescriptors[pos + 1].toInt() and 0xFF
            if (dtype == 0x21 && len >= 7) {
                val wTransferSize = (rawDescriptors[pos + 5].toInt() and 0xFF) or
                    ((rawDescriptors[pos + 6].toInt() and 0xFF) shl 8)
                if (wTransferSize in 64..4096) return wTransferSize
            }
            pos += len
        }
        return 2048
    }

    override fun getDfuInterfaceStringIndex(altSetting: Int): Int? {
        // 从原始配置描述符查找 Interface Descriptor (bDescriptorType = 0x04, bAlternateSetting == altSetting)
        var pos = 0
        while (pos + 9 <= rawDescriptors.size) {
            val len = rawDescriptors[pos].toInt() and 0xFF
            if (len < 2 || pos + len > rawDescriptors.size) break
            val dtype = rawDescriptors[pos + 1].toInt() and 0xFF
            if (dtype == 0x04 && len >= 9) {
                val bAlt = rawDescriptors[pos + 3].toInt() and 0xFF
                val bClass = rawDescriptors[pos + 5].toInt() and 0xFF
                val iInterface = rawDescriptors[pos + 8].toInt() and 0xFF
                val id = rawDescriptors[pos + 2].toInt() and 0xFF
                if (id == interfaceId && bAlt == altSetting && bClass == 0xFE && iInterface > 0) {
                    return iInterface
                }
            }
            pos += len
        }
        return null
    }

    override fun close() {
        val conn = connection
        val iface = usbInterface
        connection = null
        usbInterface = null
        try {
            if (conn != null && iface != null) conn.releaseInterface(iface)
        } catch (_: Throwable) {
        }
        try {
            conn?.close()
        } catch (_: Throwable) {
        }
    }
}
