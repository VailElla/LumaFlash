package io.github.shengmojiaogexing.openflashtrigger

import org.junit.Assert.*
import org.junit.Test

class RadioValuesTest {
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
