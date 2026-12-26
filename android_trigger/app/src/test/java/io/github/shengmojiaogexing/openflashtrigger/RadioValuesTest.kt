package io.github.shengmojiaogexing.openflashtrigger

import org.junit.Assert.*
import org.junit.Test

class RadioValuesTest {
    @Test fun transportAndMirrorPreserveAllValidCodes() {
        for (index in 0..15) {
            val rf = GroupAddress.fromIndex(index).wire()
            for (p in (0..130).toList() + listOf(0xFE, 0xFF)) {
                val usb = TriggerProtocol.buildX3GroupPowerRaw(index, p, 7)
                assertEquals(rf, usb[3].toInt() and 0xFF)
                assertEquals(0xBC, usb[4].toInt() and 0xFF)
                assertEquals(p, usb[5].toInt() and 0xFF)
                val report = TriggerProtocol.buildX3UsbPacket(TriggerProtocol.X3_EVT_PROP, rf, 0xBC, p)
                val ble = TriggerProtocol.buildX3ProGroupA1Raw(index, p)
                assertEquals(rf, ble[3].toInt() and 0xFF)
                assertEquals(if (p == 0xFF) 0 else 1, ble[4].toInt())
                assertEquals(if (p == 0xFF) 0x32 else p, ble[5].toInt() and 0xFF)
                val expected = BleLightProtocols.TriggerMirrorEvent.GroupProp(index, rf, 0xBC, p)
                assertEquals(expected, BleLightProtocols.decodeX3ProNotifyFrame(ble))
                assertEquals(expected, BleLightProtocols.decodeX3UsbInEvent(report))
            }
        }
        for (p in 131..253) {
            assertTrue(runCatching { TriggerProtocol.buildX3GroupPowerRaw(0, p) }.isFailure)
            assertTrue(runCatching { TriggerProtocol.buildX3ProGroupA1Raw(0, p) }.isFailure)
            val report = TriggerProtocol.buildX3UsbPacket(TriggerProtocol.X3_EVT_PROP, 0x0A, 0xBC, p)
            assertNull(BleLightProtocols.decodeX3UsbInEvent(report))
        }
        assertEquals(0x50, TriggerProtocol.buildX3GroupPowerRaw(GroupAddress.ALL, 100)[3].toInt())
        assertTrue(runCatching { TriggerProtocol.buildX3ProGroupA1Raw(GroupAddress.ALL, 100) }.isFailure)
        for (index in listOf(-3, -2, 16, 255, 336)) {
            assertTrue(runCatching { TriggerProtocol.buildX3GroupPowerRaw(index, 100) }.isFailure)
            assertTrue(runCatching { TriggerProtocol.buildX3ProGroupA1Raw(index, 100) }.isFailure)
        }
    }

    @Test fun pulseAcceptsOnlyExplicitTargets() {
        for (gid in 0..255) {
            val frame = byteArrayOf(0xF0.toByte(), 0xB8.toByte(), 9, 9, 1, 15, gid.toByte(), 50, 56, 18, 0, 1, 0)
            frame[12] = BleLightProtocols.crc8Maxim(frame, 0, 12).toByte()
            val event = BleLightProtocols.decodeX3ProNotifyFrame(frame)
            if (gid in 0..15 || gid == 0x50) {
                val pulse = event as BleLightProtocols.TriggerMirrorEvent.FlashPulse
                assertEquals(GroupAddress.fromWire(gid).index, pulse.groupIndex)
            } else assertNull(event)
        }
        assertEquals(120, ManualPower.step(130, 10, 130))
        assertEquals(100, ManualPower.step(0xFF, 1, 100))
        assertEquals(0, ManualPower.step(0xFE, -1, 100))
        assertEquals(0xFF, ManualPower.step(130, -1, 130))
    }

    @Test fun sharedByteVectors() {
        val rows = checkNotNull(javaClass.getResourceAsStream("/radio.csv"))
            .bufferedReader().use { it.readLines().drop(1) }
        assertEquals(256, rows.size)
        rows.forEachIndexed { raw, line ->
            val fields = line.split(',')
            val address = GroupAddress.fromWire(raw)
            assertEquals(raw, fields[0].toInt())
            assertEquals(fields[1], address.kind.name.lowercase())
            assertEquals(fields[2], address.label)
            assertEquals(fields[3].toInt(), address.index)
            if (address.addressable) assertEquals(raw, address.wire())
            else assertTrue(runCatching { address.wire() }.isFailure)
            assertEquals(fields[4] != "invalid", ManualPower.valid(raw))
            assertEquals(fields[5], ManualPower.label(raw))
            if (ManualPower.valid(raw)) {
                assertEquals(fields[6].toInt(), BleLightProtocols.GodoxPowerCodec.powerRawToDim(raw))
            }
            val selected = (-1..6).filter { address.selects(GroupAddress.fromBinding(it)) }
            val expected = when (raw) {
                0x50 -> (0..5).toList()
                in 10..15 -> listOf(raw - 10)
                else -> emptyList()
            }
            assertEquals(expected, selected)
        }
        assertEquals(GroupAddress.Kind.UNBOUND, GroupAddress.fromBinding(-1).kind)
        assertEquals(GroupAddress.Kind.ALL, GroupAddress.fromIndex(-1).kind)
        assertFalse(GroupAddress.fromWire(336).addressable)
        assertFalse(GroupAddress.fromLabel("G").addressable)
        assertFalse(GroupAddress.fromLabel("").addressable)
    }
}
