package io.github.vailella.lumaflash.flasher

import org.junit.Assert.*
import org.junit.Test

class PracticeTest {
    @Test fun searchDistinguishesMountsEvenWhenTheFilenameContainsEverySearchWord() {
        val rows = "CSNFO".map { mount ->
            ReleaseTarget("demo", "x3pro${mount.lowercaseChar()}", "X3 Pro-$mount", "V1.11", "G3", "$mount", true)
        }
        val filename = "X3pro_app_LumaFlash.bin"
        for (row in rows) {
            val words = listOf("X3", "Pro", row.mount.lowercase())
            assertEquals(listOf(row), rows.filter { it.matchesChoice(words, filename) })
            assertTrue(row.matchesChoice(listOf("X3Pro" + row.mount, "V1.11", "G3"), filename))
        }
        val multi = rows.first().copy(id = "it32r", model = "iT32R", mount = "C/N/S/F/O/L")
        assertTrue(multi.matchesChoice(listOf("IT32R", "S"), "iT32R.bin"))
        assertFalse(multi.matchesChoice(listOf("IT32R", "P"), "iT32R.bin"))
    }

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

    @Test fun searchIdentifiesBoardRevisionsAfterPunctuationIsNormalized() {
        val old = ReleaseTarget("demo", "v860iin", "V860IIN", "V1.9", "G2", "N", true)
        val newer = old.copy(id = "v860iin_g3", model = "V860II-N (G3)", inputVersion = "V2.0", generation = "G3")
        val words = listOf("V860II-N", "新板")
        assertFalse(old.matchesChoice(words, "V860N2.bin"))
        assertTrue(newer.matchesChoice(words, "V860N2.bin"))
        assertTrue(old.choiceLabel().contains("旧板"))
        assertFalse(newer.choiceLabel().contains("G3"))
        assertTrue(old.copy(id = "ad600m", model = "AD600M/AD600BM").choiceLabel().contains("旧板共用"))
        assertTrue(newer.copy(id = "ad600bm_g3", model = "AD600BM (G3)").choiceLabel().contains("新板"))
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
