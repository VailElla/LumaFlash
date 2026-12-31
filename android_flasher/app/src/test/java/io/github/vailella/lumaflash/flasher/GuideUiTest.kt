package io.github.vailella.lumaflash.flasher

import org.junit.Assert.*
import org.junit.Test
import java.net.URI

class GuideUiTest {
    private val raw = FirmwareProbe.inspect(makeValidArmBin(2048), "X2T-S.bin")
    private val g2 = FirmwareProbe.inspect(makeSampleDfu(0x08003000L, makeValidArmBin(2048)), "AD200.dfu")
    private val board = GodoxUsbDeviceInfo("test", 0x0483, 0xDF11, "G2", "test", null)

    private fun FlashSession.connect() {
        val ticket = requireNotNull(beginScan(listOf(board)))
        assertTrue(resolve(ticket, board, board.identity, true))
    }

    @Test fun guideTracksManualReviewAndNeverTransfersAConfirmation() {
        val session = FlashSession()
        assertEquals(FlashGuide.Step.SOURCE, session.guide(false, false).step)
        session.beginImport()
        assertFalse(session.guide(false, false).allowSource)
        session.finishImport(g2)
        val ready = session.guide(false, false)
        assertEquals(FlashGuide.Step.CONNECT, ready.step)
        assertTrue(ready.mayRehearse)
        assertTrue(ready.showReadback)
        assertFalse(ready.mayReview)
        session.connect()
        assertTrue(session.guide(true, false).showManual)
        assertFalse(session.guide(true, false).mayReview)
        session.confirm(true)
        assertTrue(session.guide(true, false).mayReview)
        assertEquals(FlashGuide.Step.WRITE, session.guide(true, false).step)
        assertFalse(session.guide(false, false).mayReview)
        assertFalse(session.guide(true, true).mayReview)
        session.beginImport()
        session.finishImport(null)
        assertFalse(session.guide(true, false).mayReview)
        assertFalse(session.guide(true, false).mayRehearse)
        assertFalse(session.confirmed)
    }

    @Test fun dryRunStartsWithoutUsbAndLocksBothRoutes() {
        val session = FlashSession()
        session.beginImport()
        session.finishImport(raw)
        assertFalse(session.guide(false, false).showReadback)
        val run = requireNotNull(session.beginFlash(true, null, false))
        assertNull(run.device)
        val busy = session.guide(false, false)
        assertTrue(busy.performing)
        assertTrue(busy.dryRun)
        assertFalse(busy.allowSource)
        assertFalse(busy.mayReview)
        assertFalse(busy.mayRehearse)
        run.stop()
        session.finish(run)
        assertTrue(session.guide(false, false).mayRehearse)
        assertFalse(session.guide(false, false).mayReview)
    }

    @Test fun restartingAfterInterruptionRequiresTheOriginalSelectionAgain() {
        val marker = InterruptedFlash(g2, board)
        val session = FlashSession(marker)
        assertTrue(session.guide(false, false).safety.message.contains(marker.sha256.take(16)))
        session.beginImport()
        session.finishImport(g2)
        session.connect()
        assertTrue(session.guide(true, false).showManual)
        assertFalse(session.guide(true, false).mayReview)
        session.confirm(true)
        assertTrue(session.guide(true, false).mayReview)
        session.beginScan(emptyList())
        assertFalse(session.guide(true, false).mayReview)
        assertFalse(session.confirmed)
    }

    private fun entry(id: String, family: String, mount: String, board: String) =
        OnlineFirmware.Entry(
            ReleaseTarget("unit", id, "$family-$mount", "V1.1", "G3", mount, true),
            "$id.bin", 128, "a".repeat(64), URI("https://example.invalid/$id.bin"), false,
            family = family, board = board
        ).pickerEntry()

    @Test fun continuousFirmwareIsIndependentOfHistoricalPanelPackages() {
        val x2t = listOf("x2tc", "x2tc_v1", "x2tc_z01", "x2tf", "x2tn", "x2tn_z01",
            "x2to", "x2tp", "x2ts", "x2ts_v1")
        val xpro = listOf("xpro2c", "xpro2f", "xpro2l", "xpro2n", "xpro2o", "xpro2s")
        val touch = listOf("x3pro", "x3prof", "x3pron", "x3proo", "x3pros")
        for (id in x2t + xpro + touch) {
            val current = entry(id, "current", "", "").target.copy(version = FIRST_UNIFIED)
            assertFalse(current.panel)
            assertTrue(current.needsEdition())
            val build = requireNotNull(current.standard())
            assertTrue(build.continuous)
            assertTrue(build.help.contains(if (id in touch) "L1–L6" else "L1–L4"))
            if (id in touch) {
                assertTrue(build.help.contains("增减灯组"))
                assertTrue(build.help.contains("六路接收端"))
            }
            assertTrue(build.help.contains(when (id) {
                in x2t -> "C.Fn"
                in xpro -> "MENU → KEY"
                else -> "横滑"
            }))
            val old = current.copy(version = "2026.12.29.3")
            assertNull(old.standard())
            assertEquals(id == "x3pron", old.needsEdition())
        }
        val rx = entry("xr", "XR", "", "").target.copy(version = FIRST_UNIFIED)
        assertFalse(rx.needsEdition())
        assertTrue(requireNotNull(rx.standard()).help.contains("TTL 接收内置"))
    }

    @Test fun pickerShowsBoardNamesAndEvidenceWithoutChangingSearch() {
        val normal = entry("ad200", "AD200 Pro", "", "无 Version A")
        val versionA = entry("ad200a", "AD200 Pro", "", "有 Version A")
        val early = entry("x2ts_v1", "X2T", "S", "无 Z01")
        val marked = entry("x2ts", "X2T", "S", "Z01")
        val table = listOf(normal, versionA).associateBy { it.key }
        val list = firmwareChoices(table.keys.toList(), table, "AD200 Pro") {
            table.getValue(it).target.displayChoiceLabel()
        }
        assertEquals(listOf("ad200", "ad200a"), list.map { it.id })
        assertTrue(list[0].title.contains("候选 1"))
        assertTrue(list[1].title.contains("候选 2"))
        assertTrue(list.none { it.title.contains("贴纸") || it.hint.contains("Version A") })
        assertTrue(normal.target.matchesChoice(listOf("没有 Version A 贴纸"), normal.filename))
        assertTrue(versionA.target.matchesChoice(listOf("有 Version A 贴纸"), versionA.filename))
        assertFalse(normal.matchesSearch("AD200 Pro Version A"))
        assertTrue(versionA.matchesSearch("AD200 Pro Version A"))
        assertTrue(normal.matchesSearch("没有 Version A 贴纸"))
        assertFalse(versionA.matchesSearch("没有 Version A 贴纸"))
        assertTrue(early.target.displayChoiceLabel().contains("候选 1"))
        assertTrue(early.matchesSearch("X2T S 候选 1"))
        assertFalse(early.matchesSearch("X2T S 候选 2"))
        assertTrue(marked.matchesSearch("X2T S 候选 2"))
        assertFalse(marked.matchesSearch("X2T S 候选 1"))
        assertFalse(normal.matchesSearch("AD200 Pro 候选 2"))
        assertTrue(versionA.matchesSearch("AD200 Pro 候选2"))
        assertFalse(early.matchesSearch("X2T S Z01"))
        assertTrue(marked.matchesSearch("X2T S Z01"))
        for (family in listOf("AD200 Pro", "X2T")) {
            val guidance = pickerVersionGuidance(family, false)
            assertTrue(guidance.contains("原文件摘要"))
            assertTrue(guidance.contains("恢复原固件"))
            assertTrue(guidance.contains("同基版的另一候选"))
        }
        assertEquals("", pickerVersionGuidance("AD200 Pro II", false))
        assertEquals("", pickerVersionGuidance(null, false))
    }

    @Test fun rehearsalSearchKeepsSeparateFamilyAndMountSelections() {
        val rows = listOf("C", "F", "N", "O", "S").map {
            entry("v1mid" + it.lowercase(), "V1mid", it, "")
        } + listOf(entry("ad100", "AD100 Pro", "", ""), entry("ad100proii", "AD100 Pro II", "", ""))
        val table = rows.associateBy { it.target.id }
        for (row in rows) {
            val ids = rows.filter { it.matchesSearch(row.target.id) }.map { it.target.id }
            val family = firmwareChoices(ids, table, null) { it }.single { it.title == row.family }
            assertTrue(family.group)
            val board = firmwareChoices(ids, table, family.family) { it }.single()
            assertFalse(board.group)
            assertEquals(row.target.id, board.id)
        }
    }

    @Test fun pickerSeparatesFamiliesBoardsAndUnknownArchives() {
        val rows = listOf(entry("x2ts_v1", "X2T", "S", "无 Z01"), entry("x2ts", "X2T", "S", "Z01"),
            entry("x2tc", "X2T", "C", "Z02"), entry("x3s", "X3", "S", ""))
        val table = rows.associateBy { it.target.id }
        val names = table.keys.toList()
        val families = firmwareChoices(names, table, null) { it }
        assertTrue(families.all { it.group })
        assertEquals(listOf("X2T", "X3"), families.map { it.title })
        val boards = firmwareChoices(names, table, "X2T") { it }
        assertEquals(3, boards.size)
        assertTrue(boards.none { it.group })
        assertEquals("x2ts", rows.single { it.matchesSearch("x2t s z01") }.target.id)
        assertEquals("x2tc", rows.single { it.matchesSearch("X2T C Z02") }.target.id)
        assertTrue(rows.none { it.matchesSearch("X2T C Z01") })
        val selected = rows.filter { it.matchesSearch("x3") }.map { it.target.id }
        assertTrue(firmwareChoices(selected, table, null) { it }.single().group)
        val members = listOf("set-a/test.bin", "set-b/test.bin")
        assertEquals(members, firmwareChoices(members, emptyMap(), null) { "test.bin" }.map { it.hint })
        assertTrue(entry("a","AD200","","").familyOrder() < entry("b","AD1200","","").familyOrder())
    }

    @Test fun archivedTargetsKeepTheirExactPathsAfterFamilyFiltering() {
        val rows = listOf(
            PickerEntry("patches/x2ts.lfp", ReleaseTarget("unit", "x2ts", "X2T-S Z01", "V1", "G3", "S", true), "x2ts.lfp", board = "Z01"),
            PickerEntry("patches/x2ts_v1.lfp", ReleaseTarget("unit", "x2ts_v1", "X2T-S", "V1", "G3", "S", true), "x2ts_v1.lfp", board = "无 Z01")
        ).associateBy { it.key }
        val names = rows.keys.toList()
        assertEquals("X2T", firmwareChoices(names, rows, null) { it }.single().title)
        assertEquals(names, firmwareChoices(names, rows, "X2T") { it }.map { it.id })
        assertEquals("patches/x2ts.lfp", rows.values.single { it.matchesSearch("X2T S Z01") }.key)
    }

    @Test fun onlyReceiversOnTheCurrentGroupAndChannelRespond() {
        val rig = PracticeRig()
        repeat(6) { rig.add() }
        assertEquals(4, rig.lamps.size)
        assertFalse(rig.canAdd)
        rig.configure(1, 9, 'A')
        rig.configure(2, 1, 'C')
        assertEquals(2, rig.matches)
        assertTrue(rig.fire().contains("2 / 4"))
        assertEquals(listOf("FLASH", "CHANNEL", "GROUP", "FLASH"), rig.lamps.map { it.response.name })
        rig.choose('C')
        assertTrue(rig.lamps.all { it.response == PracticeRig.Response.WAITING })
        assertTrue(rig.fire().contains("1 / 4"))
        assertEquals(PracticeRig.Response.FLASH, rig.lamps[2].response)
        rig.channel(true, 7)
        rig.fire()
        assertEquals(3, rig.flashes)
        rig.align()
        assertTrue(rig.fire().contains("4 / 4"))
        assertEquals(7, rig.flashes)
        assertEquals(4, rig.attempts)
        repeat(4) { rig.remove(0) }
        assertEquals(1, rig.lamps.size)
        assertTrue(rig.canAdd)
    }

    @Test fun powerAndPilotAreIndependentForMasterAndEachLamp() {
        val rig = PracticeRig()
        rig.add()
        rig.configure(1, 7, 'E')
        rig.switchLamp(1)
        assertFalse(rig.testLamp(1))
        rig.align()
        assertTrue(rig.fire().contains("1 / 2"))
        assertEquals(PracticeRig.Response.OFF, rig.lamps[1].response)
        rig.switchMaster()
        assertTrue(rig.fire().contains("关机"))
        assertEquals(1, rig.attempts)
        rig.switchLamp(1)
        assertEquals(7, rig.lamps[1].channel)
        assertEquals('E', rig.lamps[1].group)
        assertTrue(rig.testLamp(1))
        assertEquals(PracticeRig.Response.WAITING, rig.lamps[0].response)
        assertEquals(PracticeRig.Response.FLASH, rig.lamps[1].response)
        rig.switchMaster()
        rig.align()
        assertTrue(rig.fire().contains("2 / 2"))
    }

    @Test fun slowDialHasDetentsAndTinyReversalsDoNotChatter() {
        val drag = DialDrag(100f, 3f, 0f, 0f, 0)
        assertTrue(drag.press)
        assertEquals(0, drag.move(2f, 0f, 20, false))
        assertTrue(drag.press)
        assertEquals(0, drag.move(13f, 0f, 160, false))
        assertFalse(drag.press)
        assertTrue(drag.marker < .2f)
        assertEquals(1, drag.move(16f, 0f, 260, false))
        assertEquals(0, drag.move(13f, 0f, 390, false))
        assertEquals(0, drag.move(17f, 0f, 450, false))
        assertEquals(-1, drag.move(4f, 0f, 650, false))
    }

    @Test fun fastDialFollowsDistanceThenRecoversFineControl() {
        val drag = DialDrag(100f, 3f, 0f, 0f, 0)
        var steps = 0
        for (i in 1..9) steps += drag.move(6f * i, 0f, i * 5L, false)
        assertEquals(3, steps)
        assertEquals(2.7f, steps + drag.marker, .001f)
        assertEquals(0, drag.move(55f, 0f, 300, false))
        assertTrue(kotlin.math.abs(drag.marker) < .04f)
        assertEquals(0, drag.move(30f, 0f, 310, true))
        assertEquals(-1, drag.move(0f, 0f, 330, true))
    }

    @Test fun dragBeyondRimRetainsDirectionAndNeverPressesOk() {
        val drag = DialDrag(100f, 3f, 0f, -38f, 0)
        assertFalse(drag.press)
        for (i in 1..12) drag.move(10f * i, -38f, 100L * i, false)
        assertEquals(1, drag.move(140f, -38f, 1300, false))
        assertEquals(1, drag.move(160f, -38f, 1400, false))
        assertEquals(-2, drag.move(120f, -38f, 1600, false))
        assertFalse(drag.press)
    }

    @Test fun dialWrapsAndManualLevelsStayInRange() {
        assertEquals(1.0, dialStep(Math.toRadians(165.0), Math.toRadians(-165.0)), 1e-8)
        assertEquals(-1.0, dialStep(Math.toRadians(-165.0), Math.toRadians(165.0)), 1e-8)
        val rig = PracticeRig()
        rig.power(-4)
        assertEquals("1/128", rig.state.level)
        rig.power(70)
        assertEquals("1/1", rig.state.level)
    }

    @Test fun independentGroupLevelsAndChannelAlignmentDoNotChangeFirmware() {
        val practice = PracticeRig()
        practice.power(7)
        practice.choose('B')
        assertEquals("1/16", practice.state.level)
        practice.channel(false, 9)
        practice.power(0)
        practice.fire()
        assertEquals(1, practice.attempts)
        assertEquals(0, practice.flashes)
        practice.align()
        practice.fire()
        assertEquals(1, practice.flashes)
        assertEquals(2, practice.attempts)
        practice.choose('A')
        assertEquals("1/1", practice.state.level)
        practice.choose('B')
        assertEquals("1/128", practice.state.level)
        assertTrue(practice.state.aligned)
    }
}
