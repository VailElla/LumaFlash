package io.github.vailella.lumaflash.flasher

import java.io.InputStream
import java.security.MessageDigest

internal class FirmwareReferenceError(message: String) : IllegalArgumentException(message)

/** A match is a catalog clue for the picked file, independent of any flash session. */
internal fun firmwareReferenceHints(input: InputStream, entries: List<OnlineFirmware.Entry>): List<String> {
    val sha = MessageDigest.getInstance("SHA-256")
    val buffer = ByteArray(64 * 1024)
    var bytes = 0
    while (true) {
        val count = input.read(buffer, 0, minOf(buffer.size, MAX_FIRMWARE_BYTES - bytes + 1))
        if (count < 0) break
        if (count == 0) throw FirmwareReferenceError("无法读取所选文件，请重试。")
        if (bytes + count > MAX_FIRMWARE_BYTES) throw FirmwareReferenceError("请选择大小不超过 16 MiB 的固件文件。")
        sha.update(buffer, 0, count)
        bytes += count
    }
    if (bytes == 0) throw FirmwareReferenceError("固件文件为空。")
    val digest = sha.digest().joinToString("") { "%02x".format(it) }
    return entries.filter { it.target.catalogMatched && it.inputDigest == digest }.map { entry ->
        val choice = entry.target.displayChoiceLabel()
        val board = entry.board.takeIf { it.safeDisplayText() && !choice.contains(it) }
        listOfNotNull(choice, board, "(${entry.target.id})").joinToString(" · ")
    }
}

internal fun firmwareReferenceMessage(hints: List<String>): String {
    if (hints.isEmpty()) return "该文件未匹配 LumaFlash 固件目录。" + VERSION_EVIDENCE
    val heading = if (hints.size == 1) "匹配本机 LumaFlash 目录登记项：" else "同一文件匹配多个 LumaFlash 目录登记项："
    return heading + "\n\n" + hints.joinToString("\n") +
        "\n\n这只是文件线索，设备型号和版本仍需另行核对。"
}
