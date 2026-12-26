package io.github.vailella.lumaflash.flasher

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
        val header = "AD600".toByteArray().copyOf(16)
        return FirmwareProbe.encodeFriBytes(header + FirmwareProbe.md5Bytes(records) + records)
    }

    @Test fun checkFriModelArchitectureChecksumEofRecordTypeAndAbsoluteRange() {
        val record = ":0100000034CB\n"
        val eof = ":00000001FF\n"
        val good = friWithHex(record + eof)
        assertTrue(FirmwareProbe.inspect(good, "AD600.fri").valid)
        for (body in listOf(
            record, record + record + eof, eof + record, record + eof + eof,
            record + ":00000006FA\n" + eof, record + ":00000101FE\n",
            ":02000004FFFFFC\n" + record + eof, ":020000040002F8\n" + record + eof,
            ":0100000034AA\n" + eof
        )) assertFalse(body, FirmwareProbe.inspect(friWithHex(body), "AD600.fri").valid)
        for (index in listOf(0, 15, 20)) {
            val invalid = good.copyOf().apply { this[index] = -1 }
            assertFalse(FirmwareProbe.inspect(invalid, "AD600.fri").valid)
        }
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
                }
                println("Verified ${archive.members.size} local firmware targets")
            }
        }
    }
}
