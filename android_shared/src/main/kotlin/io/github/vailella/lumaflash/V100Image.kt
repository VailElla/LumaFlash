package io.github.vailella.lumaflash

import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.MessageDigest

/** Byte contract in keypatch/v100_image.py. An integrity check, not a signature. */
internal object V100Image {
    const val ID = "v100"
    const val TITLE = "V100 单触点"
    const val SIZE = 0xf8000
    const val NOTE = "五款 V100 共用，普通同步、手动功率，无相机 TTL 或高速同步。需可用的中心触点和地，仅通过离线回放。"
    const val DAMAGED = "V100 单触点文件损坏或结构不受支持，请重新获取完整文件。"
    private const val OFFSET = 0xe1400
    private const val DIGEST = OFFSET + 44
    private const val CALL = 0x3b67e
    private val magic = "LumaFlash:V100M1".encodeToByteArray()
    private val end = "V100M1:End".encodeToByteArray()
    private val header = ByteBuffer.allocate(44).order(ByteOrder.LITTLE_ENDIAN)
        .put(magic).putInt(0x08008000).putInt(SIZE)
        .putInt(0x55101a01).putInt(0x55101a02).putInt(0x55101a03)
        .putInt(0x55101a05).putInt(0x55101a04).array()
    private val vectors = ByteBuffer.allocate(16).order(ByteOrder.LITTLE_ENDIAN)
        .putInt(0x200ad6b8).putInt(0x0800829d).putInt(0x08012e31).putInt(0x0800f133).array()
    private val link = byteArrayOf(0xa4.toByte(), 0xf0.toByte(), 0xbf.toByte(), 0xfe.toByte())

    private fun ByteArray.has(offset: Int, value: ByteArray) =
        size >= offset + value.size && value.indices.all { this[offset + it] == value[it] }

    fun detected(data: ByteArray) = data.has(OFFSET, magic) || data.has(DIGEST + 32, end) ||
        (data.has(0, vectors) && (data.size < CALL + link.size || data.has(CALL, link)))

    private fun checksum(data: ByteArray) = MessageDigest.getInstance("SHA-256").run {
        update(data, 0, DIGEST)
        update(ByteArray(32) { -1 })
        update(data, DIGEST + 32, data.size - DIGEST - 32)
        digest()
    }

    fun valid(data: ByteArray) = data.size == SIZE && data.has(0, vectors) && data.has(CALL, link) &&
        data.has(OFFSET, header) && data.has(DIGEST + 32, end) &&
        (0xf0000 until SIZE).all { data[it] == (-1).toByte() } && data.has(DIGEST, checksum(data))

    fun reseal(data: ByteArray) {
        require(data.size == SIZE)
        checksum(data).copyInto(data, DIGEST)
        require(valid(data)) { DAMAGED }
    }
}
