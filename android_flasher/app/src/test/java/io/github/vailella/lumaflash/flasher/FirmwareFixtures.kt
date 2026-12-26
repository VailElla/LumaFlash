package io.github.vailella.lumaflash.flasher

import java.nio.ByteBuffer
import java.nio.ByteOrder

internal fun makeValidArmBin(size: Int): ByteArray {
    val buf = ByteArray(size) { (it and 0xFF).toByte() }
    val bb = ByteBuffer.wrap(buf).order(ByteOrder.LITTLE_ENDIAN)
    bb.putInt(0, 0x20010000) // valid SRAM SP
    bb.putInt(4, 0x08003001) // valid Thumb Reset_Handler
    return buf
}

internal fun makeSampleDfu(addr: Long, payload: ByteArray): ByteArray =
    makeDfuElements(addr to payload)

internal fun makeDfuElements(vararg elements: Pair<Long, ByteArray>): ByteArray {
    val targetElem = ByteBuffer.allocate(elements.sumOf { 8 + it.second.size }).order(ByteOrder.LITTLE_ENDIAN)
        .apply {
            for ((address, data) in elements) putInt(address.toInt()).putInt(data.size).put(data)
        }.array()

    val targetHdr = ByteBuffer.allocate(274).order(ByteOrder.LITTLE_ENDIAN)
        .put("Target".toByteArray(Charsets.US_ASCII))
        .put(0.toByte()) // alt 0
        .putInt(1)       // named
        .put("ST...".toByteArray(Charsets.US_ASCII))
        .apply { position(11 + 255) }
        .putInt(targetElem.size)
        .putInt(elements.size)
        .array()

    val imageSize = 11 + targetHdr.size + targetElem.size
    val prefix = ByteBuffer.allocate(11).order(ByteOrder.LITTLE_ENDIAN)
        .put("DfuSe".toByteArray(Charsets.US_ASCII))
        .put(1.toByte())
        .putInt(imageSize)
        .put(1.toByte())
        .array()

    val bodyNoCrc = ByteBuffer.allocate(imageSize + 12).order(ByteOrder.LITTLE_ENDIAN)
        .put(prefix)
        .put(targetHdr)
        .put(targetElem)
        .putShort(0x0000)
        .putShort(0xDF11.toShort())
        .putShort(0x0483)
        .putShort(0x011A)
        .put("UFD".toByteArray(Charsets.US_ASCII))
        .put(16.toByte())
        .array()

    val crc = FirmwareProbe.calcDfuCrc32(bodyNoCrc)
    return ByteBuffer.allocate(bodyNoCrc.size + 4).order(ByteOrder.LITTLE_ENDIAN)
        .put(bodyNoCrc)
        .putInt(crc.toInt())
        .array()
}

/** Reset vector at byte 0. The 128B1 vector table ends at byte 0x144, the 128A1U at 0x1FC. */
internal fun makeXmegaApp(size: Int = 1500, relative: Boolean = false, entry: Int = 0x144): ByteArray =
    ByteArray(size) { (it * 7).toByte() }.apply {
        val words = ByteBuffer.wrap(this).order(ByteOrder.LITTLE_ENDIAN)
        if (relative) words.putShort((0xC000 + entry / 2 - 1).toShort()).putShort(0)
        else words.putShort(0x940C.toShort()).putShort((entry / 2).toShort())
        byteArrayOf(0x11, 0x24, 0x1F, 0xBE.toByte()).copyInto(this, entry)
    }

internal fun makeSampleFri(model: String, archFlag: Int, payload: ByteArray): ByteArray {
    val ihex = StringBuilder()
    var off = 0
    while (off < payload.size) {
        val n = minOf(16, payload.size - off)
        var csum = n + ((off ushr 8) and 0xFF) + (off and 0xFF) + 0x00
        ihex.append(String.format(":%02X%04X00", n, off))
        for (i in 0 until n) {
            val b = payload[off + i].toInt() and 0xFF
            csum += b
            ihex.append(String.format("%02X", b))
        }
        ihex.append(String.format("%02X\r\n", (-csum) and 0xFF))
        off += n
    }
    ihex.append(":00000001FF\r\n")
    val ihexBytes = ihex.toString().toByteArray(Charsets.US_ASCII)
    val md5 = FirmwareProbe.md5Bytes(ihexBytes)
    val plain = ByteArray(32 + ihexBytes.size) { 0xFF.toByte() }
    val mBytes = model.toByteArray(Charsets.US_ASCII)
    System.arraycopy(mBytes, 0, plain, 0, mBytes.size)
    plain[mBytes.size] = 0
    plain[15] = archFlag.toByte()
    System.arraycopy(md5, 0, plain, 16, 16)
    System.arraycopy(ihexBytes, 0, plain, 32, ihexBytes.size)
    return FirmwareProbe.encodeFriBytes(plain)
}
