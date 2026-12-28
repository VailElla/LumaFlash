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
        )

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
