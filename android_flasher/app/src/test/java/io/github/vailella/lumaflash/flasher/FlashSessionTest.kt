package io.github.vailella.lumaflash.flasher

import org.junit.Assert.*
import org.junit.Test

class FlashSessionTest {
    private val session = FlashSession()
    private val g1 = GodoxUsbDeviceInfo("usb1", 0x03EB, 0x2FEA, "G1", "G1", null)
    private val g2 = GodoxUsbDeviceInfo("usb2", 0x0483, 0xDF11, "G2", "G2", null)
    private val g3 = GodoxUsbDeviceInfo("usb3", 0x0483, 0x572B, "G3", "G3", null, true, "iT32")
    private val legacy = g3.copy(g3V2 = false, g3DeviceId = "")
    private val fri = FirmwareProbe.inspect(makeSampleFri("AD600", 1, ByteArray(128)), "AD600.fri")
    private val dfu = FirmwareProbe.inspect(makeSampleDfu(0x08003000L, makeValidArmBin(2048)), "AD200.dfu")
    private val raw = FirmwareProbe.inspect(makeValidArmBin(2048), "iT32_V1.18.bin")
    private val v2 = FirmwareProbe.inspect(FirmwareProbe.packG3V2Container(raw.payload, raw.filename), raw.filename)

    private fun connect(dev: GodoxUsbDeviceInfo) {
        val ticket = requireNotNull(session.beginScan(listOf(dev)))
        assertTrue(session.resolve(ticket, dev, dev.identity, true))
    }

    private fun load(fw: FirmwareProbe.FirmwareInfo) {
        session.beginImport()
        session.finishImport(fw)
    }

    private fun start(dev: GodoxUsbDeviceInfo): FlashAttempt {
        session.confirm(true)
        return requireNotNull(session.beginFlash(false, dev.identity, true))
    }

    @Test fun anUnsuccessfulReplacementCannotReuseTheLastValidImageOrConfirmation() {
        connect(g1)
        load(fri)
        session.confirm(true)
        assertTrue(session.safety(false, true).allowed)
        session.beginImport()
        assertNull(session.firmware)
        assertFalse(session.confirmed)
        assertFalse(session.safety(true, true).allowed)
        session.finishImport(null)
        assertNull(session.beginFlash(false, g1.identity, true))
        load(FirmwareProbe.inspect(ByteArray(2048), "bad.bin"))
        assertFalse(session.safety(true, true).allowed)
        load(fri)
        assertFalse(session.safety(false, true).allowed)
    }

    @Test fun noDeviceMultipleDevicesAndDeniedPermissionNeverProduceAFlashTarget() {
        load(fri)
        assertNull(session.beginScan(emptyList()))
        assertNull(session.beginScan(listOf(g1, g2)))
        assertNull(session.device)
        val denied = requireNotNull(session.beginScan(listOf(g1)))
        assertFalse(session.resolve(denied, g1, g1.identity, false))
        assertFalse(session.resolve(denied, g1, g1.identity, true))
        assertNull(session.device)
        connect(g1)
        session.confirm(true)
        assertNull(session.beginFlash(false, g1.identity, false))
        assertNull(session.beginFlash(false, g2.identity, true))
        assertNull(session.device)
        assertFalse(session.confirmed)
    }

    @Test fun staleProbesAndPermissionGrantsCannotReviveDetachedOrReusedUsbPaths() {
        val first = requireNotNull(session.beginScan(listOf(g3)))
        assertTrue(session.detach(g3.identity))
        val newer = requireNotNull(session.beginScan(listOf(g3)))
        assertNotEquals(first.id, newer.id)
        assertTrue(first.obsolete)
        assertFalse(session.resolve(first, g3, g3.identity, true))
        assertSame(newer, session.scan)
        assertFalse(session.resolve(newer, g3, g2.identity, true))
        assertNull(session.device)
        val missingId = requireNotNull(session.beginScan(listOf(g3)))
        assertFalse(session.resolve(missingId, g3.copy(g3DeviceId = ""), g3.identity, true))
        assertNull(session.device)
    }

    @Test fun unknownVidOrWrongReportedProtocolCannotBecomeARecognizedDevice() {
        for (invalid in listOf(g2.copy(vid = 1), g3.copy(pid = 2), g1.copy(protocol = "G2"))) {
            val ticket = requireNotNull(session.beginScan(listOf(invalid)))
            assertFalse(session.resolve(ticket, invalid, invalid.identity, true))
            assertNull(session.device)
        }
    }

    @Test fun crossGenerationWrongChipWrongModelAndV2DowngradesAreBlockedEvenAfterConfirmation() {
        for ((dev, fw) in listOf(
            g1 to dfu, g2 to raw, g3 to fri, g1.copy(pid = 0x2FED) to fri, g2 to dfu.copy(expectedVid = 1),
            legacy to v2, g3.copy(g3DeviceId = "iT32R") to v2
        )) {
            connect(dev)
            load(fw)
            session.confirm(true)
            assertFalse(session.safety(false, true).allowed)
            assertNull(session.beginFlash(false, dev.identity, true))
        }
    }

    @Test fun g1G2AndLegacyRequireNewConfirmationAfterEveryScan() {
        for ((dev, fw) in listOf(g1 to fri, g2 to dfu, legacy to raw)) {
            connect(dev)
            load(fw)
            assertTrue(session.safety(false, true).manual)
            assertNull(session.beginFlash(false, dev.identity, true))
            session.confirm(true)
            assertTrue(session.safety(false, true).allowed)
            connect(dev)
            assertFalse(session.confirmed)
            assertFalse(session.safety(false, true).allowed)
        }
    }

    @Test fun onlyTheActiveTargetDetachingCancelsAndNoQueuedConnectionAutoWrites() {
        for ((dev, fw) in listOf(g1 to fri, g2 to dfu, g3 to v2, legacy to raw)) {
            connect(dev)
            load(fw)
            val attempt = start(dev)
            assertFalse(session.detach(dev.identity.copy(name = "other")))
            assertFalse(attempt.stopped)
            assertNull(session.beginFlash(false, dev.identity, true))
            assertTrue(session.detach(dev.identity))
            assertTrue(attempt.detached)
            assertNull(session.device)
            assertThrows(TransportError::class.java) { attempt.onProgress("done") }
            val reattached = dev.copy(deviceName = "new-${dev.deviceName}")
            assertNull(session.beginScan(listOf(reattached)))
            assertTrue(session.finish(attempt))
            assertFalse(attempt.completed)
            assertNull(session.active)
            assertSame(fw, session.firmware)
            connect(reattached)
            assertFalse(session.confirmed)
            assertNull(session.beginFlash(false, reattached.identity, true))
            val retry = start(reattached)
            assertNotSame(attempt, retry)
            assertFalse(retry.stopped)
            retry.onProgress("done")
            assertFalse(session.finish(retry))
            assertNull(session.device)
        }
    }

    @Test fun replayingARawImageCannotDowngradeG3OrSwitchModelsAfterFailure() {
        connect(g3)
        load(raw)
        assertTrue(session.safety(false, true).allowed)
        val attempt = start(g3)
        session.finish(attempt) // transport error without a detach broadcast
        for (other in listOf(legacy, g3.copy(g3DeviceId = "iT32R"), g3.copy(vid = 0x10C4, pid = 0x82CD))) {
            connect(other)
            load(raw)
            session.confirm(true)
            assertNull(session.beginFlash(false, other.identity, true))
        }
        connect(g3)
        assertFalse(session.safety(false, true).allowed)
        assertTrue(session.safety(false, true).manual)
        session.confirm(true)
        assertTrue(session.safety(false, true).allowed)
    }

    @Test fun cancellationIsTerminalAndNeverTurnsIntoSuccess() {
        connect(g1)
        load(fri)
        val attempt = start(g1)
        attempt.onProgress("boot")
        assertTrue(attempt.bootStarted)
        assertTrue(attempt.stop())
        assertThrows(TransportError::class.java) { attempt.onProgress("reset") }
        assertThrows(TransportError::class.java) { attempt.onProgress("done") }
        assertFalse(attempt.completed)
        session.finish(attempt)
        assertNull(session.device)
    }

    @Test fun resetAfterAcceptedBootCommandCanDetachNormally() {
        connect(g2)
        load(dfu)
        val attempt = start(g2)
        attempt.onProgress("reset")
        assertTrue(session.detach(g2.identity))
        assertFalse(attempt.stopped)
        assertFalse(attempt.stop())
        attempt.onProgress("done")
        assertTrue(attempt.completed)
        session.finish(attempt)
        assertNull(session.device)
    }

    @Test fun restartMarkerRestoresChecksButNeverFilesUsbPathsOrConsent() {
        for ((original, image) in listOf(g1 to fri, g2 to dfu, g3 to raw, legacy to raw)) {
            val record = InterruptedFlash(image, original)
            val encoded = record.encode()
            assertFalse(encoded.contains(image.filename))
            assertFalse(encoded.contains(original.deviceName))
            assertEquals(record, InterruptedFlash.decode(encoded))
            val restored = FlashSession(InterruptedFlash.decode(encoded))
            assertNull(restored.firmware)
            assertNull(restored.device)
            assertFalse(restored.confirmed)
            assertTrue(restored.safety(false, false).message.contains(image.sha256.take(16)))
            restored.beginImport()
            restored.finishImport(image)
            val connected = original.copy(deviceName = "reenumerated")
            val ticket = requireNotNull(restored.beginScan(listOf(connected)))
            assertTrue(restored.resolve(ticket, connected, connected.identity, true))
            assertNull(restored.beginFlash(false, connected.identity, true))
            restored.confirm(true)
            assertNotNull(restored.beginFlash(false, connected.identity, true))
        }
        assertNull(InterruptedFlash.decode("{"))
        assertNull(InterruptedFlash.decode("{}"))
        assertNull(InterruptedFlash.decode(InterruptedFlash(raw, g3).copy(sha256 = "").encode()))
    }

    @Test fun restartingWithADifferentImageNeedsExplicitConsentAndDowngradesStayBlocked() {
        val restored = FlashSession(InterruptedFlash(raw, g3))
        restored.beginImport()
        restored.finishImport(raw)
        val oldTicket = requireNotNull(restored.beginScan(listOf(legacy)))
        assertTrue(restored.resolve(oldTicket, legacy, legacy.identity, true))
        restored.confirm(true)
        assertNull(restored.beginFlash(false, legacy.identity, true))
        restored.beginImport()
        restored.finishImport(v2)
        val newTicket = requireNotNull(restored.beginScan(listOf(g3)))
        assertTrue(restored.resolve(newTicket, g3, g3.identity, true))
        assertTrue(restored.safety(false, true).manual)
        assertFalse(restored.safety(false, true).allowed)
        restored.confirm(true)
        assertNotNull(restored.beginFlash(false, g3.identity, true))
    }

    @Test fun simulationNeverOwnsAUsbDeviceOrClearsRecovery() {
        connect(g3)
        load(raw)
        session.finish(start(g3))
        connect(g3)
        val demo = requireNotNull(session.beginFlash(true, null, false))
        assertTrue(demo.dryRun)
        assertNull(demo.device)
        assertTrue(session.detach(g3.identity))
        assertFalse(demo.stopped)
        demo.onProgress("done")
        session.finish(demo)
        connect(g3)
        assertTrue(session.safety(false, true).manual)
        assertFalse(session.safety(false, true).allowed)
    }
}
