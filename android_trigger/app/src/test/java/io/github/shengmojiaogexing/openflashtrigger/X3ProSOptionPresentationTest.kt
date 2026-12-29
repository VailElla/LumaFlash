package io.github.shengmojiaogexing.openflashtrigger

import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class X3ProSOptionPresentationTest {
    @Test fun modeApplicabilityIsExplicitWithoutLockingTheSharedTtlControl() {
        fun notice(mode: String, id: String) = x3ProSOptionNotice("x3pros", true, mode, id)
        assertTrue(notice("keybtn", "mode")!!.text.contains("保留独立 KEY 和抗重放"))
        assertNull(notice("keybtn", "touch_ui"))
        assertNull(notice("id99", "touch_ui"))
        for (mode in listOf("keybtn", "id99")) {
            assertNull(notice(mode, "id99_ttl"))
            assertTrue(notice(mode, "native_ttl")!!.editable)
            assertTrue(notice(mode, "native_ttl")!!.text.contains("初始使用原版 TTL"))
        }
    }

    @Test fun onlyTheRegisteredSonyBuildGetsTheseNotices() {
        for (id in listOf("mode", "id99_ttl", "touch_ui", "native_ttl")) {
            assertNull(x3ProSOptionNotice("x3pros", false, "id99", id))
            assertNull(x3ProSOptionNotice("x3pros", true, "unknown", id))
            assertNull(x3ProSOptionNotice("x3pron", true, "id99", id))
        }
    }
}
