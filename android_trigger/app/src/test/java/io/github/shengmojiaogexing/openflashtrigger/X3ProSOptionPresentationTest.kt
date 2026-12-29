package io.github.shengmojiaogexing.openflashtrigger

import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class X3ProSOptionPresentationTest {
    @Test fun modeApplicabilityIsExplicitWithoutLockingTheSharedTtlControl() {
        fun notice(mode: String, id: String) = x3ProSOptionNotice("x3pros", true, mode, id)
        assertTrue(notice("keybtn", "mode")!!.text.contains("抗重放使用独立 KEY 构建"))
        assertNull(notice("keybtn", "touch_ui"))
        assertFalse(notice("id99", "touch_ui")!!.editable)
        assertFalse(notice("keybtn", "id99_ttl")!!.editable)
        assertTrue(notice("id99", "id99_ttl")!!.editable)
        assertTrue(notice("id99", "id99_ttl")!!.text.contains("初始使用原版 TTL"))
        for (mode in listOf("keybtn", "id99")) assertNull(notice(mode, "native_ttl"))
    }

    @Test fun onlyTheRegisteredSonyBuildGetsTheseNotices() {
        for (id in listOf("mode", "id99_ttl", "touch_ui", "native_ttl")) {
            assertNull(x3ProSOptionNotice("x3pros", false, "id99", id))
            assertNull(x3ProSOptionNotice("x3pros", true, "unknown", id))
            assertNull(x3ProSOptionNotice("x3pron", true, "id99", id))
        }
    }
}
