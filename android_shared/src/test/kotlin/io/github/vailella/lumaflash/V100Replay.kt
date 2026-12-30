package io.github.vailella.lumaflash

import java.io.ByteArrayOutputStream
import java.io.File
import java.nio.ByteBuffer
import java.util.zip.ZipFile

/** Local inputs stay outside the test APK. Both clients exercise the same byte vectors. */
internal object V100Replay {
    val models = listOf("v100c", "v100n", "v100s", "v100f", "v100o")

    fun candidate(): File? {
        System.getenv("LUMAFLASH_V100_IMAGE")?.let { return File(it) }
        val tree = System.getenv("LUMAFLASH_FULL_TREE") ?: return null
        return File(tree).walk().singleOrNull { it.name.startsWith("V100_SingleContact_") && it.extension == "bin" }
    }

    fun previous(id: String): ByteArray? {
        val file = System.getenv("LUMAFLASH_V100_PREVIOUS") ?: return null
        return ZipFile(file).use { zip ->
            val member = zip.entries().asSequence().single {
                it.name.endsWith(".bin") && it.name.contains("_LumaFlash_${id}_")
            }
            zip.getInputStream(member).use { it.readBytes() }
        }
    }

    fun stock(id: String): ByteArray? {
        require(id in models)
        val files = models.associateWith { System.getenv("LUMAFLASH_V100_RESTORE_" + it.last().uppercase()) }
        if (files.values.all { it == null }) return null
        require(files.values.all { !it.isNullOrBlank() }) { "Supply all five restore fixtures together" }
        return File(requireNotNull(files[id])).readBytes()
    }
}

/** Validate the actual Legacy writer from A0 through block 991 and final acknowledgement. */
internal class V100Wire(
    private val parse: (ByteArray) -> Pair<Int, ByteArray>?,
    private val reply: (Int, ByteArray) -> ByteArray,
    private val reportV2: Boolean = false,
    private val badAckAfter: Int = -1
) {
    private val inbox = ArrayDeque<ByteArray>()
    private val received = ByteArrayOutputStream()
    private var pending = 0
    private var checksum = 0
    var block = 0
        private set
    private var synced = false
    private var started = false
    var prepared = false
        private set

    fun write(raw: ByteArray) {
        check(raw.size == 65 && raw[0].toInt() == 0)
        if (pending > 0) {
            received.write(raw, 1, 64)
            for (i in 1..64) checksum -= raw[i].toInt() and 255
            if (--pending == 0) {
                check(checksum == 0)
                block++
                inbox.add(reply(if (block == badAckAfter) 0x55 else 5, byteArrayOf()))
            }
            return
        }
        if (raw.all { it.toInt() == 0 }) {
            synced = true
            return
        }
        val (cmd, data) = requireNotNull(parse(raw))
        when (cmd) {
            0xa0 -> if (reportV2) inbox.add(reply(0xa1, "V100".encodeToByteArray()))
            0 -> {
                check(synced && !prepared)
                prepared = true
                inbox.add(reply(1, byteArrayOf()))
            }
            2 -> {
                check(prepared && !started)
                started = true
                inbox.add(reply(3, byteArrayOf()))
            }
            else -> {
                check(started && cmd and 15 == 4)
                check(((cmd and 240) shl 4) + (data[0].toInt() and 255) == block)
                checksum = ByteBuffer.wrap(data, 1, 4).int
                pending = 16
            }
        }
    }

    fun read(timeout: Int): ByteArray {
        if (inbox.isNotEmpty()) return inbox.removeFirst()
        if (timeout > 10) Thread.sleep(5)
        return byteArrayOf()
    }

    fun verify(raw: ByteArray) {
        check(prepared && started && pending == 0)
        check(block == (raw.size + 1023) / 1024 && received.size() == block * 1024)
        val actual = received.toByteArray()
        check(actual.copyOf(raw.size).contentEquals(raw))
        check((raw.size until actual.size).all { actual[it].toInt() == -1 })
    }
}
