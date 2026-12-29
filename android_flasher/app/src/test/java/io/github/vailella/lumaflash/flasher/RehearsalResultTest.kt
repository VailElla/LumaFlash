package io.github.vailella.lumaflash.flasher

import org.junit.Assert.assertEquals
import org.junit.Test

class RehearsalResultTest {
    @Test fun stoppedAndFailedAreDistinct() {
        val stopped = RehearsalResult.from(completed = false, stopped = true)
        val failed = RehearsalResult.from(completed = false, stopped = false)
        assertEquals("模拟演练已中止", stopped.title)
        assertEquals("演练已中止。", stopped.message("内部停止事件"))
        assertEquals("模拟演练失败", failed.title)
        assertEquals("模拟演练失败，未向硬件写入数据。 原因：示例", failed.message("示例"))
        assertEquals("模拟演练失败，未向硬件写入数据。", failed.message(null))
    }

    @Test fun completedKeepsTheExistingMessage() {
        val complete = RehearsalResult.from(completed = true, stopped = false)
        assertEquals("模拟演练完成", complete.title)
        assertEquals("演练结束，未向硬件写入数据。", complete.message(null))
    }
}
