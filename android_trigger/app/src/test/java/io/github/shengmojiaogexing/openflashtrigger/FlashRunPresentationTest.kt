package io.github.shengmojiaogexing.openflashtrigger

import org.junit.Assert.assertEquals
import org.junit.Test

class FlashRunPresentationTest {
    @Test
    fun rehearsalKeepsProgressAndCompletionDistinctFromWriting() {
        val messages = FlashRunPresentation.fromDryRun(true)
        assertEquals("正在模拟刷写…", messages.working)
        assertEquals("准备模拟刷写…", messages.preparing)
        assertEquals("模拟刷写完成，未写入设备。", messages.completion)
        assertEquals("模拟刷写失败", messages.failure)
    }

    @Test
    fun realWriteKeepsTheExistingWarningAndResult() {
        val messages = FlashRunPresentation.fromDryRun(false)
        assertEquals("正在刷写，请勿拔线...", messages.working)
        assertEquals("准备刷写...", messages.preparing)
        assertEquals("固件刷写成功！", messages.completion)
        assertEquals("刷写失败", messages.failure)
    }
}
