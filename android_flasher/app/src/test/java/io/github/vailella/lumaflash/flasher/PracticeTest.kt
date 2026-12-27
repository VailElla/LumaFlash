package io.github.vailella.lumaflash.flasher

import org.junit.Assert.*
import org.junit.Test

class PracticeTest {
    @Test fun groupsPowerAndMismatchedChannels() {
        val powers = listOf("1/128", "1/64", "1/32", "1/16", "1/8", "1/4", "1/2", "1/1")
        for (group in 'A'..'E') for ((i, level) in powers.withIndex()) {
            val scene = Practice(group, i, 32, 1)
            assertFalse(scene.aligned)
            assertTrue(scene.result().contains("灯没有闪"))
            assertTrue(scene.align().aligned)
            assertEquals(level, scene.align().level)
            assertEquals("$group 组已模拟闪光 · 功率 $level · 频道 32", scene.align().result())
        }
    }

    @Test fun rejectsImpossibleSettings() {
        for (arg in listOf(0, 33)) {
            assertThrows(IllegalArgumentException::class.java) { Practice(sender = arg) }
            assertThrows(IllegalArgumentException::class.java) { Practice(receiver = arg) }
        }
        assertThrows(IllegalArgumentException::class.java) { Practice(group = 'F') }
        assertThrows(IllegalArgumentException::class.java) { Practice(power = 8) }
        assertThrows(IllegalArgumentException::class.java) { Practice(power = -1) }
    }

    @Test fun labelsDistinguishSimilarVersionsWithoutTechnicalNames() {
        val basic = ReleaseTarget("demo", "ad200", "AD200 Pro", "V1.60", "G3", "", true)
        assertTrue(basic.choiceLabel().contains("没有 Version A"))
        assertTrue(basic.copy(id="ad200a").choiceLabel().contains("有 Version A"))
        assertNotEquals(basic.choiceLabel(), basic.copy(id="ad200a").choiceLabel())
        assertFalse(basic.choiceLabel().contains("G3"))
        assertTrue(basic.copy(id="x2ts_v1", model="X2T-S").choiceLabel().contains("无 Z01"))
        assertTrue(basic.copy(id="x1rc_g1", model="X1R-C (G1)").choiceLabel().contains("旧版"))
        assertTrue(friendlyProgress("write", true).startsWith("模拟"))
        assertFalse(friendlyProgress("write", false).contains("模拟"))
    }
}
