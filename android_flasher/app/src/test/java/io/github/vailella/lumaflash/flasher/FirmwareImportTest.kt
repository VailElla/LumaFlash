package io.github.vailella.lumaflash.flasher

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeNotNull
import org.junit.Test
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.InputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

class FirmwareImportTest {
    @Test fun operationLogSuppressesPrivateLocations() {
        for (input in listOf("/tmp/fixture/file", "content://fixture/item", "C:\\fixture\\input",
                "https://example.invalid/fixture", "%2ftmp%2ffixture%2finput")) {
            assertFalse(safeOperationLog("error $input").contains("fixture"))
        }
        assertEquals("G3 1/2", safeOperationLog("G3 1/2"))
    }

    private val bin = makeValidArmBin(2048)

    private fun zip(vararg files: Pair<String, ByteArray>): ByteArray {
        val bytes = ByteArrayOutputStream()
        ZipOutputStream(bytes).use { stream ->
            for ((name, data) in files) {
                stream.putNextEntry(ZipEntry(name))
                stream.write(data)
                stream.closeEntry()
            }
        }
        return bytes.toByteArray()
    }

    @Test fun localArchiveKeepsItsEntryLimitAndExplainsFullBundleImport() {
        val entries = Array(257) { "image-$it.bin" to bin }
        FirmwareArchive.open(zip(*entries.take(256).toTypedArray()).inputStream()).use {
            assertEquals(256, it.members.size)
        }
        val error = assertThrows(IllegalArgumentException::class.java) {
            FirmwareArchive.open(zip(*entries).inputStream()).close()
        }
        assertTrue(error.message.orEmpty().contains("先解压"))
    }

    @Test fun documentReadDoesNotTrustProviderSizeOrReadPastLimit() {
        val exact = ByteArrayInputStream(bin)
        assertArrayEquals(bin, exact.readFirmwareBytes(bin.size))
        val unknown = object : InputStream() {
            var consumed = 0
            override fun read(): Int {
                consumed++
                return 0
            }
        }
        assertThrows(IllegalArgumentException::class.java) { unknown.readFirmwareBytes(128) }
        assertEquals(129, unknown.consumed)
    }

    @Test fun rejectUnsupportedExtensionsAndDisguisedFiles() {
        for (name in listOf("image.apk", "upload", "bad\u202Ename.bin", "")) {
            assertThrows(IllegalArgumentException::class.java) { FirmwareProbe.inspect(bin, name) }
        }
        assertFalse(FirmwareProbe.inspect(bin, "wrong.dfu").valid)
        assertFalse(FirmwareProbe.inspect(bin, "wrong.fri").valid)
        assertFalse(FirmwareProbe.inspect(makeSampleDfu(0x08003000, bin), "wrong.bin").valid)
        assertFalse(FirmwareProbe.inspect(ByteArray(0), "empty.bin").valid)
        assertFalse(FirmwareProbe.inspect(ByteArray(1024), "garbage.bin").valid)
        assertThrows(java.util.zip.ZipException::class.java) { FirmwareProbe.inspect(bin, "fake.zip") }
    }

    @Test fun multipleMembersRequireAnExplicitSelectionEvenWhenOneIsLarger() {
        val bytes = zip(
            "__MACOSX/._bad.bin" to byteArrayOf(1), "docs/guide.txt" to byteArrayOf(0),
            "large.dfu" to makeSampleDfu(0x08003000, bin), "dir/small.BIN" to bin
        )
        assertThrows(IllegalArgumentException::class.java) { FirmwareProbe.inspect(bytes, "test.zip") }
        FirmwareArchive.open(bytes.inputStream()).use { archive ->
            assertEquals(listOf("dir/small.BIN", "large.dfu"), archive.members)
            assertEquals(listOf("dir/small.BIN"), archive.search(" SMALL   bin "))
            assertEquals(archive.members, archive.search(""))
            assertTrue(archive.search("missing").isEmpty())
            assertThrows(IllegalArgumentException::class.java) { archive.inspect("docs/guide.txt") }
            val chosen = archive.inspect("dir/small.BIN")
            assertTrue(chosen.fromZip)
            assertEquals("G3", chosen.protocol)
            assertEquals("dir/small.BIN", chosen.zipMember)
            assertArrayEquals(bin, chosen.payload)
            assertFalse(chosen.checksumVerified)
        }
    }

    @Test fun rejectUnsafeOrAmbiguousArchivePathsAndTruncation() {
        for (path in listOf("../image.bin", "/abs.bin", "sub\\image.bin", "./image.bin", "a\u0001.bin")) {
            assertThrows(IllegalArgumentException::class.java) {
                FirmwareProbe.inspect(zip(path to bin), "test.zip")
            }
        }
        for (files in listOf(
            arrayOf("X.BIN" to bin, "x.bin" to bin),
            arrayOf("a.txt" to bin, "._image.bin" to bin),
            Array(257) { "$it.bin" to byteArrayOf(0) }
        )) {
            assertThrows(IllegalArgumentException::class.java) { FirmwareProbe.inspect(zip(*files), "test.zip") }
        }
        val bytes = zip("image.bin" to bin)
        assertThrows(java.util.zip.ZipException::class.java) {
            FirmwareProbe.inspect(bytes.copyOf(bytes.size - 10), "test.zip")
        }
    }

    @Test fun rejectsOversizedMemberBeforeInflationAndCleansTemporaryFiles() {
        val dir = java.nio.file.Files.createTempDirectory("firmware-test-").toFile()
        try {
            val bytes = zip("too-big.bin" to ByteArray(MAX_FIRMWARE_BYTES + 1))
            assertThrows(IllegalArgumentException::class.java) { FirmwareArchive.open(bytes.inputStream(), dir) }
            assertEquals(0, dir.listFiles()!!.size)
            FirmwareArchive.open(zip("ok.bin" to bin).inputStream(), dir).use { assertTrue(it.inspect().valid) }
            assertEquals(0, dir.listFiles()!!.size)
        } finally {
            dir.delete()
        }
    }

    private fun release(
        data: ByteArray = bin,
        generation: String = "G3",
        size: Int = bin.size,
        includeSums: Boolean = true,
        corruptManifest: Boolean = false,
        historical: Boolean = false
    ): ByteArray {
        val file = "iT32_V1.18_LumaFlash_it32_demo.bin"
        val digest = FirmwareProbe.sha256Hex(bin)
        val versionInfo = if (historical) """"catalog_matched":false,"input_version":null,"mount":null"""
            else """"catalog_matched":true,"input_version":"V1.18""""
        val manifest = """{"schema":1,"version":"demo","count":1,"targets":[{"id":"it32","model":"iT32",
            $versionInfo,"generation":"$generation","filename":"$file","sha256":"$digest","size":$size}]}""".toByteArray()
        val sums = "$digest  firmware/$file\n${FirmwareProbe.sha256Hex(manifest)}  manifest.json\n"
        val files = mutableListOf("firmware/$file" to data, "manifest.json" to manifest)
        if (includeSums) files.add("SHA256SUMS" to sums.toByteArray())
        if (corruptManifest) manifest[0] = 0
        return zip(*files.toTypedArray())
    }

    @Test fun verifyManifestDigestSelectedBytesAndProtocol() {
        FirmwareArchive.open(release().inputStream()).use { archive ->
            assertEquals(archive.members, archive.search("g3  v1.18 IT32"))
        }
        val result = FirmwareProbe.inspect(release(), "LumaFlash-demo.zip")
        assertTrue(result.valid && result.checksumVerified)
        val target = requireNotNull(result.target)
        assertEquals("demo", target.version)
        assertEquals("V1.18", target.inputVersion)
        for (broken in listOf(
            release(data = bin.copyOf().apply { this[100]++ }), release(generation = "G1"),
            release(size = 22), release(includeSums = false), release(corruptManifest = true)
        )) {
            assertThrows(IllegalArgumentException::class.java) { FirmwareProbe.inspect(broken, "LumaFlash-demo.zip") }
        }
    }

    private data class PackageEntry(
        val id: String, val model: String, val mount: String, val stem: String,
        val image: ByteArray, val source: String = "${stem}_V1.03.bin"
    ) {
        val member = "firmware/${stem}_V1.03_LumaFlash_${id}_demo.${source.substringAfterLast('.')}"
    }

    /** Recompute every digest, including the manifest, after changing a target or swapping images. */
    private fun packageWith(vararg entries: PackageEntry): ByteArray {
        val rows = JSONArray()
        val files = linkedMapOf<String, ByteArray>()
        for (entry in entries) {
            files[entry.member] = entry.image
            val generation = if (entry.member.endsWith(".fri")) "G1" else "G3"
            rows.put(JSONObject().put("id", entry.id).put("model", entry.model).put("mount", entry.mount)
                .put("source", entry.source).put("generation", generation).put("catalog_matched", true)
                .put("input_version", "V1.03").put("filename", entry.member.substringAfterLast('/'))
                .put("sha256", FirmwareProbe.sha256Hex(entry.image)).put("size", entry.image.size))
        }
        files["manifest.json"] = JSONObject().put("schema", 1).put("version", "demo").put("count", rows.length())
            .put("targets", rows).toString().toByteArray()
        files["SHA256SUMS"] = files.entries.joinToString("\n") { (path, data) ->
            "${FirmwareProbe.sha256Hex(data)}  $path"
        }.toByteArray()
        return zip(*files.toList().toTypedArray())
    }

    @Test fun verifiedPackagesAllowManualSelectionDespiteConflictingModelHints() {
        val sony = PackageEntry("v480s", "V480 S", "S", "V480S", FirmwareProbe.packG3V2Container(bin, "V480S_V1.03.bin"))
        val canon = PackageEntry("v480c", "V480 C", "C", "V480C", FirmwareProbe.packG3V2Container(bin, "V480C_V1.03.bin"))
        FirmwareArchive.open(packageWith(sony, canon).inputStream()).use { archive ->
            val image = archive.inspect(sony.member)
            assertTrue(image.checksumVerified && image.valid)
            assertTrue(FirmwareProbe.g3DeviceIdMatchesFirmware("V480S", image))
            assertFalse(FirmwareProbe.g3DeviceIdMatchesFirmware("V480C", image))
            val target = requireNotNull(image.target)
            for (other in listOf(target.copy(model = "V480 C"), target.copy(mount = "C"), target.copy(id = "v480c"))) {
                assertFalse(FirmwareProbe.g3DeviceIdMatchesFirmware("V480S", image.copy(target = other)))
            }
        }
        for (bad in listOf(
            sony.copy(model = "V480 C"), sony.copy(mount = "C"), sony.copy(mount = "S/C"),
            sony.copy(id = "v480n"), sony.copy(stem = "V480N", source = "V480N_V1.03.bin"),
            sony.copy(source = "V480C_V1.03.bin"), sony.copy(image = canon.image)
        )) {
            FirmwareArchive.open(packageWith(bad, canon).inputStream()).use {
                assertTrue(it.inspect(bad.member).valid)
            }
        }
        val swapped = packageWith(sony.copy(image = canon.image), canon.copy(image = sony.image))
        FirmwareArchive.open(swapped.inputStream()).use { archive ->
            for (member in archive.members) assertTrue(archive.inspect(member).valid)
        }
        val fri = PackageEntry("tt685s", "TT685S", "S", "TT685S",
            makeSampleFri("TT685C", 0, makeXmegaApp(entry = 0x1FC)), "TT685S_V1.03.fri")
        assertTrue(FirmwareProbe.inspect(packageWith(fri), "wrong.zip").valid)
    }

    @Test fun publicNamesStillRequireTheSpecificOriginalAndTarget() {
        val model = ReleaseTarget("2027.1.1", "x2tc", "X2T-C", "V1.01", "G3", "C", true)
        val name = "X2TC_Z02_V1.01_LumaFlash_x2tc_2027.1.1.bin"
        assertTrue(model.matchesFilename(name))
        assertTrue(model.copy(model = "X2T-C Z02").matchesFilename(name))
        assertFalse(model.copy(model = "X2T-S").matchesFilename(name))
        assertFalse(model.copy(mount = "S").matchesFilename(name))
        assertFalse(model.matchesFilename(name.replace("Z02", "Z01")))
        assertFalse(model.matchesFilename(name.replace("_x2tc_", "_x2tc_v1_")))
        val second = model.copy(model = "AD200 Pro", id = "ad200a", mount = "", inputVersion = "V1.60")
        val original = "AD200pro_V1.60_VerA_LumaFlash_ad200a_2027.1.1.bin"
        assertTrue(second.matchesFilename(original))
        assertFalse(second.matchesFilename(original.replace("_VerA", "")))
        assertTrue(second.matchesFilename(original.replace("V1.60", "app")))
        val special = model.copy(model = "iT32", id = "it32_wz", mount = "", inputVersion = "V1.18")
        val specialName = "iT32_app_WZ_LumaFlash_it32_wz_2027.1.1.bin"
        assertTrue(special.matchesFilename(specialName))
        assertFalse(special.matchesFilename(specialName.replace("_WZ", "")))
        val studio = model.copy(model = "P2400", id = "p2400", mount = "", inputVersion = "V2.7")
        val studioName = "P2400_V2.7_LumaFlash_p2400_2027.1.1.bin"
        assertTrue(studio.matchesFilename(studioName))
        assertFalse(studio.matchesFilename(studioName.replace("V2.7", "V2.8")))
        assertFalse(studio.copy(inputVersion = "V2.8").matchesFilename(studioName))
    }

    @Test fun hardwareMustAgreeWithBothG3NamesAndTheSelectedMount() {
        val container = FirmwareProbe.packG3V2Container(bin, "V480S_V1.03.bin")
        val image = FirmwareProbe.inspect(container, "V480C.bin")
        assertFalse(FirmwareProbe.g3DeviceIdMatchesFirmware("V480S", image))
        assertFalse(FirmwareProbe.g3DeviceIdMatchesFirmware("V480C", image))
        val raw = PackageEntry("v480s", "V480 S", "S", "V480S", bin)
        val session = FlashSession()
        val dev = GodoxUsbDeviceInfo("usb", 0x0483, 0x572B, "G3", "V2", null, true, "V480S")
        val scan = requireNotNull(session.beginScan(listOf(dev)))
        assertTrue(session.resolve(scan, dev, dev.identity, true))
        session.beginImport()
        session.finishImport(FirmwareProbe.inspect(packageWith(raw), "raw.zip"))
        assertTrue(session.safety(false, true).manual)
        assertFalse(session.safety(false, true).allowed)
    }

    @Test fun uncataloguedHistoricalTargetsKeepUnknownVersionAndNeedConfirmation() {
        val image = FirmwareProbe.inspect(release(historical = true), "LumaFlash-demo.zip")
        val target = requireNotNull(image.target)
        assertTrue(image.valid && image.checksumVerified)
        assertNull(target.inputVersion)
        assertFalse(target.catalogMatched)
        assertFalse(target.label().contains("null"))
        val session = FlashSession()
        val dev = GodoxUsbDeviceInfo("usb", 0x0483, 0x572B, "G3", "V2", null, true, "iT32")
        val scan = requireNotNull(session.beginScan(listOf(dev)))
        assertTrue(session.resolve(scan, dev, dev.identity, true))
        session.beginImport()
        session.finishImport(image)
        assertTrue(session.safety(false, true).manual)
        assertFalse(session.safety(false, true).allowed)
    }

    @Test fun rejectDamagedG3PayloadNameVectorOrTrailer() {
        val image = FirmwareProbe.packG3V2Container(bin, "iT32_V1.18.bin")
        for (broken in listOf(
            image.copyOf().apply { this[8]++ }, image.copyOf().apply { this[bin.size + 16] = -1 },
            image.copyOf().apply { this[lastIndex]++ }, image.copyOf(image.size - 1),
            FirmwareProbe.packG3V2Container(bin, "../iT32.bin"),
            FirmwareProbe.packG3V2Container(ByteArray(2048), "iT32_V1.18.bin"),
            bin.copyOf().apply { this[4] = 0 }, bin.copyOf().apply { this[0] = 1 }
        )) {
            assertFalse(FirmwareProbe.inspect(broken, "iT32.bin").valid)
        }
    }

    @Test fun truncatedV2NamesLengthsAndNonterminalMagicNeverBecomeRawImages() {
        val container = FirmwareProbe.packG3V2Container(bin, "iT32_V1.18_王者荣耀.bin")
        for (size in bin.size + 8 until container.size) {
            val rejected = FirmwareProbe.inspect(container.copyOf(size), "iT32.bin")
            assertFalse("retained ${size - bin.size} footer bytes", rejected.valid)
            assertEquals("G3_CONTAINER", rejected.formatId)
        }
        for (corrupt in listOf(
            container + 0.toByte(), container + ByteArray(2048),
            bin + FirmwareProbe.G3_CONTAINER_MAGIC + byteArrayOf(1, 2),
            container.copyOf().apply { fill(0, size - 8, size) },
            container.copyOf(container.size - 8).apply { this[100]++ }
        )) assertFalse(FirmwareProbe.inspect(corrupt, "iT32.bin").valid)
        // An incidental single-byte match or a file name in program data is not a footer.
        assertTrue(FirmwareProbe.inspect(bin + 0xAA.toByte(), "iT32.bin").valid)
        assertTrue(FirmwareProbe.inspect(bin + "strings.bin".toByteArray(), "iT32.bin").valid)
    }

    @Test fun x3ProStackPointerAndModelNamesAcrossReleaseVariants() {
        val image = bin.copyOf()
        ByteBuffer.wrap(image).order(ByteOrder.LITTLE_ENDIAN).putInt(0, 0x20270000)
        val x3 = FirmwareProbe.inspect(image, "X3pro_S_v1.11_app_LumaFlash_x3pros_demo.bin")
        assertTrue(x3.valid)
        assertTrue(FirmwareProbe.g3DeviceIdMatchesFirmware("X3ProS", x3))
        assertFalse(FirmwareProbe.g3DeviceIdMatchesFirmware("X3Pro", x3))
        for ((name, expected) in mapOf(
            "V100S_V1.06.bin" to "V100S", "X2T-S_Z01_V1.4_key1234.bin" to "X2T-S_Z01",
            "iT30ProSiT30SV480S_V1.07.bin" to "iT30ProS", "AD100ProII_RF433V1_07_LumaFlash_x.bin" to "AD100ProII"
        )) assertEquals(expected, FirmwareProbe.inspect(bin, name).modelHint)
    }

    private fun friWithHex(body: String): ByteArray {
        val records = body.toByteArray()
        val header = "AD600".toByteArray().copyOf(16).apply { this[15] = 1 }
        return FirmwareProbe.encodeFriBytes(header + FirmwareProbe.md5Bytes(records) + records)
    }

    @Test fun checkFriModelArchitectureChecksumEofRecordTypeAndAbsoluteRange() {
        val good = makeSampleFri("AD600", 1, makeXmegaApp(512))
        val record = FirmwareProbe.decodeFriBytes(good).decodeToString(32).substringBefore(":00000001FF")
        val eof = ":00000001FF\n"
        assertTrue(FirmwareProbe.inspect(good, "AD600.fri").valid)
        assertTrue(FirmwareProbe.inspect(friWithHex(record + eof), "AD600.fri").valid)
        for (body in listOf(
            record, record + record + eof, eof + record, record + eof + eof,
            record + ":00000006FA\n" + eof, record + ":00000101FE\n",
            ":02000004FFFFFC\n" + record + eof, ":020000040002F8\n" + record + eof,
            record + ":0102000034AA\n" + eof
        )) assertFalse(body, FirmwareProbe.inspect(friWithHex(body), "AD600.fri").valid)
        for (index in listOf(0, 15, 20)) {
            val invalid = good.copyOf().apply { this[index] = -1 }
            assertFalse(FirmwareProbe.inspect(invalid, "AD600.fri").valid)
        }
    }

    @Test fun g1RequiresACompleteApplicationAndExecutableResetTargetEvenWithCorrectChecksums() {
        val eof = ":00000001FF\n"
        val app = makeXmegaApp(512)
        val lines = FirmwareProbe.decodeFriBytes(makeSampleFri("AD600", 1, app))
            .decodeToString(32).lines()
        for (hex in listOf(
            ":0101000034CA\n" + eof, ":0100000034CB\n" + eof,
            lines.drop(1).joinToString("\n"), lines.filterIndexed { i, _ -> i != 6 }.joinToString("\n")
        )) assertFalse(FirmwareProbe.inspect(friWithHex(hex), "AD600.fri").valid)
        fun valid(data: ByteArray) = FirmwareProbe.inspect(makeSampleFri("AD600", 1, data), "AD600.fri").valid
        assertTrue(valid(app))
        assertTrue(valid(makeXmegaApp(512, relative = true)))
        assertTrue(FirmwareProbe.inspect(makeSampleFri("TT685S", 0, makeXmegaApp(entry = 0x1FC)), "TT685S.fri").valid)
        assertFalse(FirmwareProbe.inspect(makeSampleFri("TT685S", 0, app), "TT685S.fri").valid)
        for (bad in listOf(
            ByteArray(512), ByteArray(512) { -1 }, app.copyOf(4), app.copyOf(511),
            makeXmegaApp(entry = 0x142), makeXmegaApp(relative = true, entry = 0x142),
            app.copyOf().apply { this[0] = 0 }, // not a jump
            app.copyOf().apply { this[0] = 0x0D }, // high JMP address bit, outside flash
            app.copyOf().apply { this[2] = 0 }, // JMP to itself
            app.copyOf().apply { this[3] = 1 }, // JMP beyond image
            app.copyOf().apply { this[0] = -1; this[1] = 0xCF.toByte() }, // RJMP -1
            app.copyOf().apply { this[0x144] = -1; this[0x145] = 0xCF.toByte() },
            app.copyOf().apply { fill(-1, 0x144, 0x148) },
            app.copyOf().apply { fill(0, 0x144, 0x148) }
        )) assertFalse(valid(bad))
    }

    @Test fun dfuValidatesEveryElementAndRejectsPartialOrTotalOverlap() {
        val address = 0x08003000L
        fun inspect(second: Long) =
            FirmwareProbe.inspect(makeDfuElements(address to bin, second to bin), "AD200.dfu")
        val adjacent = inspect(address + bin.size)
        assertTrue(adjacent.valid)
        assertEquals(bin.size * 2, adjacent.payloadSize)
        assertEquals(2, adjacent.g2Targets.single().elements.size)
        for (offset in listOf(0, 1, -1, bin.lastIndex, -bin.lastIndex)) {
            assertFalse(inspect(address + offset).valid)
        }
        assertFalse(inspect(0x08FFFFFF).valid)
        assertFalse(inspect(0xFFFFFFFF).valid)
    }

    @Test fun checkDfuUnsignedLengthsTargetsAddressesAndUsbIdsEvenWithCorrectCrc() {
        val good = makeSampleDfu(0x08003000L, bin)
        fun invalid(change: ByteBuffer.() -> Unit) {
            val data = good.copyOf()
            val bytes = ByteBuffer.wrap(data).order(ByteOrder.LITTLE_ENDIAN)
            bytes.change()
            bytes.putInt(data.size - 4, FirmwareProbe.calcDfuCrc32(data, data.size - 4).toInt())
            assertFalse(FirmwareProbe.inspect(data, "AD200.dfu").valid)
        }
        invalid { put(17, 1) }
        invalid { putInt(281, -1) }
        invalid { putInt(281, 0) }
        invalid { putInt(289, Int.MAX_VALUE) }
        invalid { putInt(289, 0) }
        invalid { putInt(285, -9) }
        invalid { putShort(good.size - 12, 0x1234) }
        invalid { putShort(good.size - 14, 0x1234) }
        invalid { putShort(good.size - 10, 0) }
        val crcMismatch = good.copyOf().apply { this[305]++ }
        assertFalse(FirmwareProbe.inspect(crcMismatch, "AD200.dfu").valid)
    }

    /** Optional local integration fixture. No firmware or host path is embedded in this project. */
    @Test fun verifyEveryMemberOfLocalReleaseWhenProvided() {
        val path = System.getenv("LUMAFLASH_TEST_ARCHIVE")
        assumeNotNull(path)
        File(requireNotNull(path)).inputStream().use { input ->
            FirmwareArchive.open(input).use { archive ->
                for (member in archive.members) {
                    val fw = archive.inspect(member)
                    assertTrue("$member ${fw.errors}", fw.valid && fw.checksumVerified)
                    assertEquals(member, fw.target!!.generation, fw.protocol)
                    assertTrue(member, fw.payloadSize > 0)
                    if (fw.protocol == "G1") assertArrayEquals(member, fw.payload, FirmwareProbe.g1ApplicationForFlash(fw))
                    if (fw.g3IsV2Container) {
                        assertTrue(member, FirmwareProbe.g3DeviceIdMatchesFirmware(fw.modelHint, fw))
                        assertFalse(member, FirmwareProbe.g3DeviceIdMatchesFirmware(fw.modelHint + "X", fw))
                    }
                }
                println("Verified ${archive.members.size} local firmware targets")
            }
        }
    }
}
