package io.github.shengmojiaogexing.openflashtrigger

import java.util.concurrent.CancellationException

/** One operation. Once handed to USB, a command cannot be recalled. */
internal class FlashGuard(private val cancelled: (() -> Boolean)?) {
    private var eraseRequested = false

    fun check() {
        if (Thread.currentThread().isInterrupted || cancelled?.invoke() == true) {
            val state = if (eraseRequested) "设备可能已擦除，请重新完整刷入" else "尚未发送擦除指令"
            throw CancellationException("用户中止了刷写（$state）")
        }
    }

    fun beforeErase() {
        check()
        eraseRequested = true
    }

    fun pause(ms: Long) {
        check()
        try {
            Thread.sleep(ms)
        } catch (e: InterruptedException) {
            Thread.currentThread().interrupt()
        }
        check()
    }
}

/** Only a confirmed removal during the final reset can have reset semantics. */
internal class FlashDisconnected(message: String) : RuntimeException(message)
