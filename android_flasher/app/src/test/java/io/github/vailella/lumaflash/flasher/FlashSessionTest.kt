package io.github.vailella.lumaflash.flasher

import org.junit.Assert.*
import org.junit.Test

class FlashSessionTest {
    private val persisted = mutableListOf<InterruptedFlash?>()
    private val session = FlashSession { persisted.add(it) }
    private val g1 = GodoxUsbDeviceInfo("usb1", 0x03EB, 0x2FEA, "G1", "G1", null)
    private val g2 = GodoxUsbDeviceInfo("usb2", 0x0483, 0xDF11, "G2", "G2", null)
    private val g3 = GodoxUsbDeviceInfo("usb3", 0x0483, 0x572B, "G3", "G3", null, true, "iT32")
    private val legacy = g3.copy(g3V2 = false, g3DeviceId = "")
    private val fri = FirmwareProbe.inspect(makeSampleFri("AD600", 1, makeXmegaApp(512)), "AD600.fri")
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

    @Test fun releasePackPairingNeedsExplicitAcceptanceAndInvalidatesThePreviousReview() {
        connect(g1)
        session.beginImport(FlashSession.PairingSource.CUSTOM)
        session.finishImport(fri)
        session.confirm(true)
        val previous = requireNotNull(session.reviewWrite(true))
        assertTrue(previous.message.contains(FlashSession.PairingSource.CUSTOM.label))
        assertFalse(session.beginReleasePackImport(accepted = false))
        assertSame(fri, session.firmware)
        assertEquals(previous, session.reviewWrite(true))
        assertTrue(runCatching { session.beginImport(FlashSession.PairingSource.RELEASE_PACK) }.isFailure)
        assertTrue(session.beginReleasePackImport(accepted = true))
        assertFalse(session.beginReleasePackImport(accepted = true))
        assertNull(session.firmwarePairing)
        assertNull(session.reviewWrite(true))
        session.finishImport(fri)
        assertEquals(FlashSession.PairingSource.RELEASE_PACK, session.firmwarePairing)
        assertNull(session.reviewWrite(true))
        assertTrue(session.safety(true, true).allowed)
        session.confirm(true)
        val current = requireNotNull(session.reviewWrite(true))
        assertNotEquals(previous, current)
        assertTrue(current.message.contains(FlashSession.PairingSource.RELEASE_PACK.label))
        assertFalse(current.message.contains(FlashSession.PairingSource.CUSTOM.label))
    }

    @Test fun anImportedDeltaNeedsItsOwnSourceConfirmationBeforeChoosingTheBase() {
        connect(g1)
        session.beginImport()
        assertEquals(FlashSession.PackInput.CONFIRM_IMPORTED_ARCHIVE, session.packInput())
        assertFalse(session.confirmImportedReleasePack(accepted = false))
        assertEquals(FlashSession.PackInput.CONFIRM_IMPORTED_ARCHIVE, session.packInput())
        assertNull(session.firmware)
        assertNull(session.reviewWrite(true))
        assertNull(session.beginFlash(false, g1.identity, true))
        session.finishImport(null)
        assertEquals(FlashSession.PackInput.UNAVAILABLE, session.packInput())
        assertFalse(session.confirmImportedReleasePack(accepted = true))
        assertNull(session.firmwarePairing)

        session.beginImport()
        assertTrue(session.confirmImportedReleasePack(accepted = true))
        assertEquals(FlashSession.PackInput.CONFIRMED, session.packInput())
        assertFalse(session.confirmImportedReleasePack(accepted = true))
        assertNull(session.reviewWrite(true))
        session.finishImport(fri)
        assertEquals(FlashSession.PairingSource.RELEASE_PACK, session.firmwarePairing)
        assertNull(session.reviewWrite(true))
        session.confirm(true)
        assertTrue(requireNotNull(session.reviewWrite(true)).message.contains(FlashSession.PairingSource.RELEASE_PACK.label))

        for (source in listOf(FlashSession.PairingSource.FULL_DEFAULT, FlashSession.PairingSource.CUSTOM,
            FlashSession.PairingSource.DOWNLOADED_AS_IS)) {
            session.beginImport(source)
            assertEquals(FlashSession.PackInput.UNAVAILABLE, session.packInput())
            assertFalse(session.confirmImportedReleasePack(accepted = true))
            session.finishImport(null)
        }
        assertTrue(session.beginReleasePackImport(accepted = true))
        assertEquals(FlashSession.PackInput.CONFIRMED, session.packInput())
    }

    @Test fun pairingSourceBelongsOnlyToTheCompletedImage() {
        for (source in listOf(FlashSession.PairingSource.FILE_AS_IS, FlashSession.PairingSource.FULL_DEFAULT,
            FlashSession.PairingSource.CUSTOM, FlashSession.PairingSource.DOWNLOADED_AS_IS)) {
            session.beginImport(source)
            assertNull(session.firmwarePairing)
            session.finishImport(fri)
            assertSame(fri, session.firmware)
            assertEquals(source, session.firmwarePairing)
        }
        session.beginImport()
        session.finishImport(null)
        assertNull(session.firmwarePairing)
        assertNull(session.firmware)
        assertFalse(session.safety(true, true).allowed)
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

    @Test fun crossGenerationWrongChipAndV2DowngradesAreBlockedEvenAfterConfirmation() {
        for ((dev, fw) in listOf(
            g1 to dfu, g2 to raw, g3 to fri, g1.copy(pid = 0x2FED) to fri, g2 to dfu.copy(expectedVid = 1),
            legacy to v2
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

    @Test fun legacyConfirmationCannotAcceptContainerDebrisOrInconsistentFlags() {
        connect(legacy)
        for (bad in listOf(
            FirmwareProbe.inspect(v2.rawBytes + 0.toByte(), "iT32.bin"),
            FirmwareProbe.inspect(v2.rawBytes.copyOf(v2.fileSize - 8), "iT32.bin"),
            v2.copy(g3IsV2Container = false)
        )) {
            load(bad)
            session.confirm(true)
            assertNull(session.beginFlash(false, legacy.identity, true))
        }
    }

    @Test fun onlyTheActiveTargetDetachingCancelsAndNoQueuedConnectionAutoWrites() {
        for ((dev, fw) in listOf(g1 to fri, g2 to dfu, g3 to v2, legacy to raw)) {
            connect(dev)
            load(fw)
            val attempt = start(dev)
            attempt.onProgress("erase")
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
            retry.onProgress("erase")
            if (fw.protocol != "G3") retry.onProgress("reset")
            retry.onProgress("done")
            assertFalse(session.finish(retry))
            assertNull(session.device)
        }
    }

    @Test fun replayingARawImageRequiresTheSameTransportAndAllowsManualModelSelection() {
        connect(g3)
        load(raw)
        assertTrue(session.safety(false, true).allowed)
        val attempt = start(g3)
        attempt.onProgress("erase")
        session.finish(attempt) // transport error without a detach broadcast
        for (other in listOf(legacy, g3.copy(vid = 0x10C4, pid = 0x82CD))) {
            connect(other)
            load(raw)
            session.confirm(true)
            assertNull(session.beginFlash(false, other.identity, true))
        }
        connect(g3.copy(g3DeviceId = "iT32R"))
        assertFalse(session.safety(false, true).allowed)
        session.confirm(true)
        assertTrue(session.safety(false, true).allowed)
        connect(g3)
        assertFalse(session.safety(false, true).allowed)
        assertTrue(session.safety(false, true).manual)
        session.confirm(true)
        assertTrue(session.safety(false, true).allowed)
    }

    @Test fun modelConflictKeepsBothNamesVisibleEvenAfterManualConfirmation() {
        val other = g3.copy(g3DeviceId = "iT32R")
        for (fw in listOf(raw, v2)) {
            connect(other)
            load(fw)
            val blocked = session.safety(false, true)
            assertTrue(blocked.conflict && blocked.manual && !blocked.allowed)
            assertNull(session.reviewWrite(true))
            assertNull(session.beginFlash(false, other.identity, true))
            session.confirm(true)
            val checked = session.safety(false, true)
            assertTrue(checked.allowed && checked.conflict && checked.manual)
            val review = requireNotNull(session.reviewWrite(true))
            assertTrue(review.conflict)
            assertTrue(review.title.contains("核对"))
            assertTrue(review.action.contains("仍要"))
            for (text in listOf(blocked.message, checked.message, review.message)) {
                assertTrue(text.contains("设备型号　iT32R\n"))
                assertTrue(text.contains("固件型号　iT32"))
                assertTrue(text.contains(raw.filename))
            }
            assertTrue(review.message.contains(if (fw.g3IsV2Container) "文件内标注" else "根据文件名推测"))
            assertNull(session.reviewWrite(false))
            val attempt = requireNotNull(session.beginFlash(false, other.identity, true))
            assertTrue(attempt.manual)
            assertNull(session.reviewWrite(true))
            session.finish(attempt)
        }
    }

    @Test fun neitherRenameNorReleaseLabelHidesEmbeddedModel() {
        val renamed = v2.copy(filename = "iT32R_V1.18.bin")
        connect(g3.copy(g3DeviceId = "iT32R"))
        load(renamed)
        session.confirm(true)
        val review = requireNotNull(session.reviewWrite(true))
        assertTrue(review.conflict)
        assertTrue(review.message.contains("设备型号　iT32R"))
        assertTrue(review.message.contains("固件型号　iT32_V1.18.bin"))
        assertTrue(review.message.contains("所选文件　iT32R_V1.18.bin"))
        val target = ReleaseTarget("test", "ad200a", "AD200 Pro (VerA)", "V1.0", "G3", "", true)
        load(renamed.copy(target = target, checksumVerified = true))
        session.confirm(true)
        val details = requireNotNull(session.reviewWrite(true)).message
        assertTrue(details.contains("AD200 Pro"))
        assertTrue(details.contains("Version A 版"))
        assertFalse(details.contains("有 Version A 贴纸"))
        assertTrue(details.contains("文件内标注　iT32_V1.18.bin"))
    }

    @Test fun matchedAndUnreportedModelsHaveDifferentPromptsAndStaleReviewsExpire() {
        connect(g3)
        load(v2)
        val original = requireNotNull(session.reviewWrite(true))
        assertFalse(original.conflict || session.safety(false, true).manual)
        assertEquals("确认写入真机", original.action)
        assertTrue(original.message.contains("设备型号　iT32\n"))
        assertEquals(original, session.reviewWrite(true))
        connect(g3)
        assertNotEquals(original, session.reviewWrite(true))
        val fresh = requireNotNull(session.reviewWrite(true))
        load(v2)
        assertNotEquals(fresh, session.reviewWrite(true))
        assertTrue(session.detach(g3.identity))
        assertNull(session.reviewWrite(true))
        connect(legacy)
        for ((id, model, marker) in listOf(
            Triple("ad200", "AD200 Pro", "普通版"),
            Triple("x2ts_v1", "X2T-S", "标准版")
        )) {
            val target = ReleaseTarget("test", id, model, "V1.0", "G3", "", true)
            load(raw.copy(target = target, checksumVerified = true))
            assertNull(session.reviewWrite(true))
            session.confirm(true)
            val manual = requireNotNull(session.reviewWrite(true))
            assertFalse(manual.conflict)
            assertTrue(manual.message.contains("设备未报告"))
            assertTrue(manual.message.contains(model) && manual.message.contains(marker))
            assertTrue(manual.message.contains("同型号、同卡口、同协议"))
            assertTrue(manual.message.contains("写入完成后若功能异常"))
            assertFalse(manual.message.contains("贴纸"))
            session.confirm(false)
            assertNull(session.reviewWrite(true))
            session.confirm(true)
            assertNotEquals(manual, session.reviewWrite(true))
        }
        for (id in listOf("x2tc", "ad200_v1", "ad200proii_mask")) {
            val target = ReleaseTarget("test", id, id, "V1.0", "G3", "", true)
            load(raw.copy(target = target, checksumVerified = true))
            assertFalse(session.hasAlternate)
            assertFalse(session.safety(false, true).message.contains("先试一版"))
        }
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
        attempt.onProgress("erase")
        attempt.onProgress("reset")
        assertTrue(session.detach(g2.identity))
        assertFalse(attempt.stopped)
        assertFalse(attempt.stop())
        attempt.onProgress("done")
        assertTrue(attempt.completed)
        session.finish(attempt)
        assertNull(session.device)
    }

    @Test fun openingAndPreflightFailuresCannotReplaceAnEarlierInterruptedFlash() {
        connect(g3)
        load(raw)
        val original = start(g3)
        original.onProgress("erase")
        session.finish(original)
        val previous = InterruptedFlash(raw, g3)
        for (stage in listOf("open", "probe", "live check")) {
            connect(g2)
            load(dfu)
            val attempt = start(g2)
            if (stage != "open") attempt.onProgress("init")
            if (stage == "live check") {
                assertThrows(TransportError::class.java) {
                    attempt.onProgress("erase") { throw TransportError("target changed") }
                }
            }
            session.finish(attempt)
            assertEquals(previous, attempt.recovery)
            assertEquals(listOf(previous), persisted)
            // The previous raw image still must not be replayed on Legacy.
            connect(legacy)
            load(raw)
            session.confirm(true)
            assertNull(session.beginFlash(false, legacy.identity, true))
        }
    }

    @Test fun markerChangesOnceBeforeEraseAndClearsOnlyAfterCompletion() {
        connect(g2)
        load(dfu)
        val attempt = start(g2)
        attempt.onProgress("init")
        assertTrue(persisted.isEmpty())
        var checks = 0
        repeat(3) { attempt.onProgress("erase") { checks++ } }
        assertEquals(1, checks)
        val marker = InterruptedFlash(dfu, g2)
        assertEquals(listOf(marker), persisted)
        attempt.onProgress("write")
        attempt.onProgress("boot")
        assertThrows(TransportError::class.java) { attempt.onProgress("done") }
        assertFalse(attempt.completed)
        assertEquals(listOf(marker), persisted)
        attempt.onProgress("reset")
        attempt.onProgress("done")
        assertEquals(listOf(marker, null), persisted)
        assertNull(attempt.recovery)
        session.finish(attempt)
    }

    @Test fun failedCommitRestoresOldProcessCacheAndFailedClearKeepsTheCurrentMarker() {
        val old = InterruptedFlash(raw, g3)
        for (failure in listOf("save", "throw", "clear")) {
            var cached: InterruptedFlash? = old
            val attempt = FlashAttempt(dfu, g2, old) { record ->
                cached = record // SharedPreferences publishes to the process even on disk failure.
                when (failure) {
                    "throw" -> throw IllegalStateException("disk unavailable")
                    "save" -> record == old
                    else -> record != null
                }
            }
            if (failure == "clear") {
                attempt.onProgress("erase")
                attempt.onProgress("reset")
                attempt.onProgress("done")
                assertTrue(attempt.completed)
                assertEquals(InterruptedFlash(dfu, g2), cached)
            } else {
                assertThrows(TransportError::class.java) { attempt.onProgress("erase") }
                assertEquals(old, cached)
                assertFalse(attempt.completed)
            }
            assertEquals(cached, attempt.recovery)
        }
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
        val interrupted = start(g3)
        interrupted.onProgress("erase")
        session.finish(interrupted)
        connect(g3)
        val demo = requireNotNull(session.beginFlash(true, null, false))
        assertTrue(demo.dryRun)
        assertNull(demo.device)
        assertTrue(session.detach(g3.identity))
        assertFalse(demo.stopped)
        demo.onProgress("erase")
        demo.onProgress("done")
        session.finish(demo)
        assertEquals(listOf(InterruptedFlash(raw, g3)), persisted)
        connect(g3)
        assertTrue(session.safety(false, true).manual)
        assertFalse(session.safety(false, true).allowed)
    }
}
