package io.github.vailella.lumaflash.flasher

import org.junit.Assert.*
import org.junit.Test

class PracticeTest {
    @Test fun modeRequestsIgnoreGroupsButKeepExactWirelessAddresses() {
        for (channel in listOf(1, 32)) for (id in listOf(0, 1, 99)) {
            for (target in PracticeMode.entries) {
                val rig = PracticeRig()
                assertFalse(rig.modeLink)
                rig.channel(true, channel)
                rig.id(id)
                repeat(3) { rig.add() }
                for ((i, initial) in PracticeMode.entries.withIndex()) {
                    rig.configure(i, channel, 'A' + i, id, initial)
                }
                rig.configure(3, channel, 'A', (id + 1) % 100, PracticeMode.KEY)
                val before = rig.lamps.toList()
                rig.select(target)
                assertEquals(before, rig.lamps)
                rig.link(true)
                for (i in 0..2) assertEquals(before[i].copy(mode = target), rig.lamps[i])
                assertEquals(before[3], rig.lamps[3])
                assertEquals(0, rig.flashes)
                assertEquals(0, rig.attempts)
                assertTrue(rig.fire().contains("1 / 4"))
                assertEquals(PracticeRig.Response.ID, rig.lamps[3].response)
            }
        }
    }

    @Test fun allGroupsFollowWithoutChangingLevelsOrTheSelectedGroup() {
        val rig = PracticeRig()
        for ((index, group) in PRACTICE_GROUPS.withIndex()) {
            rig.choose(group)
            rig.power(index % 8)
        }
        rig.choose('F')
        rig.link(true)
        for (group in "ABCDEF0123456789") {
            rig.configure(0, 1, group, 0, PracticeMode.OFF)
            rig.select(PracticeMode.AR)
            assertEquals(PracticeMode.AR, rig.lamps.single().mode)
            assertEquals(group, rig.lamps.single().group)
            assertEquals('F', rig.state.group)
            assertEquals(if (group == 'F') 1 else 0, rig.matches)
        }
        assertEquals(0, rig.attempts)
        for ((index, group) in PRACTICE_GROUPS.withIndex()) {
            rig.choose(group)
            assertEquals(index % 8, rig.state.power)
        }
        assertThrows(IllegalArgumentException::class.java) { rig.choose('G') }
        assertThrows(IllegalArgumentException::class.java) { rig.configure(0, 1, 'X') }
    }

    @Test fun wakingOrMovingToAFrequencyDoesNotReissueAMissedRequest() {
        val rig = PracticeRig()
        rig.add()
        rig.configure(1, 18, 'E', 5)
        rig.switchLamp(0)
        rig.link(true)
        rig.select(PracticeMode.AR)
        rig.switchMaster()
        rig.switchLamp(0)
        rig.switchMaster()
        assertTrue(rig.modeLink)
        assertEquals(PracticeMode.AR, rig.state.radioMode)
        assertTrue(rig.lamps.all { it.mode == PracticeMode.OFF })
        rig.fire()
        assertEquals(PracticeRig.Response.MODE, rig.lamps[0].response)
        rig.channel(true, 18)
        rig.id(5)
        rig.link(true)
        assertTrue(rig.lamps.all { it.mode == PracticeMode.OFF })
        rig.select(PracticeMode.AR)
        assertEquals(PracticeMode.AR, rig.lamps[1].mode)
        assertEquals(PracticeMode.OFF, rig.lamps[0].mode)
        rig.link(false)
        rig.select(PracticeMode.KEY)
        assertEquals(PracticeMode.AR, rig.lamps[1].mode)
        rig.link(true)
        assertEquals(PracticeMode.KEY, rig.lamps[1].mode)
        assertEquals(1, rig.attempts)
        assertEquals(0, rig.flashes)
    }

    @Test fun alignOnlySetsChannelAndGroup() {
        val rig = PracticeRig()
        rig.link(true)
        rig.configure(0, 7, 'E', 23, PracticeMode.KEY)
        val before = rig.lamps.single()
        rig.align()
        assertEquals(before.copy(channel = 1, group = 'A'), rig.lamps.single())
        rig.select(PracticeMode.AR)
        assertEquals(0, rig.matches)
        assertThrows(IllegalArgumentException::class.java) { rig.id(100) }
        assertThrows(IllegalArgumentException::class.java) { rig.configure(0, 1, 'A', -1) }
        assertSame(before, before.receive(PracticeRig.Request(7, 23, PracticeMode.OFF, PracticeMode.AR)))
        assertSame(before, before.receive(PracticeRig.Request(8, 23, PracticeMode.KEY, PracticeMode.AR)))
        assertSame(before, before.receive(PracticeRig.Request(7, 23, PracticeMode.KEY, PracticeMode.KEY)))
    }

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
        for (group in PRACTICE_GROUPS) for ((i, level) in powers.withIndex()) {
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
        assertThrows(IllegalArgumentException::class.java) { Practice(group = 'G') }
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
