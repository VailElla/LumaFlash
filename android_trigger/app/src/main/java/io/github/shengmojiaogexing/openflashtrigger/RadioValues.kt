package io.github.shengmojiaogexing.openflashtrigger

/** Index order is A–F, then 0–9. The six-group binding UI only owns A–F. */
@JvmInline
value class GroupAddress private constructor(val index: Int) {
    enum class Kind { SINGLE, ALL, UNBOUND, INVALID }

    val kind: Kind get() = when (index) {
        in 0..15 -> Kind.SINGLE
        ALL -> Kind.ALL
        UNBOUND -> Kind.UNBOUND
        else -> Kind.INVALID
    }

    val label: String get() = when (kind) {
        Kind.SINGLE -> NAMES[index].toString()
        Kind.ALL -> "ALL"
        Kind.UNBOUND -> "NONE"
        Kind.INVALID -> "?"
    }

    val addressable: Boolean get() = kind == Kind.SINGLE || kind == Kind.ALL
    val supportedByPanel: Boolean get() = index in 0..5 || kind == Kind.ALL

    fun wire(allowAll: Boolean = true): Int = when {
        kind == Kind.SINGLE -> (index + 10) % 16
        allowAll && kind == Kind.ALL -> 0x50
        else -> error("Expected an addressable group")
    }

    fun selects(bound: GroupAddress): Boolean =
        bound.kind == Kind.SINGLE && (kind == Kind.ALL || index == bound.index)

    companion object {
        const val ALL = -1
        const val INVALID = -2
        const val UNBOUND = -3
        private const val NAMES = "ABCDEF0123456789"

        fun fromWire(raw: Int) = GroupAddress(when (raw) {
            in 0..15 -> (raw + 6) % 16
            0x50 -> ALL
            0xFF -> UNBOUND
            else -> INVALID
        })

        fun fromIndex(index: Int) = GroupAddress(when (index) {
            in 0..15, ALL, UNBOUND -> index
            else -> INVALID
        })

        // Older binding records used -1 for unbound. Never pass that value to fromIndex.
        fun fromBinding(value: Int) = GroupAddress(when (value) {
            in 0..5 -> value
            -1 -> UNBOUND
            else -> INVALID
        })

        fun fromLabel(label: String): GroupAddress {
            val text = label.trim().uppercase()
            return GroupAddress(when {
                text == "ALL" -> ALL
                text.length == 1 && text[0] in NAMES -> NAMES.indexOf(text[0])
                else -> INVALID
            })
        }
    }
}

/** BC is attenuation in 0.1 EV. Slider coordinates and light brightness are separate units. */
object ManualPower {
    const val LAST = 130
    const val OVERDRIVE = 0xFE
    const val OFF = 0xFF
    fun valid(raw: Int) = raw in 0..LAST || raw == OFF || raw == OVERDRIVE

    fun label(raw: Int): String = when (raw) {
        OFF -> "OFF"
        OVERDRIVE -> "1.1/1"
        in 0..LAST -> {
            val q = raw / 10
            val rem = raw % 10
            if (rem == 0) "1/${1 shl q}" else "1/${1 shl (q + 1)}+0.${10 - rem}"
        }
        else -> "?"
    }

    fun step(raw: Int, delta: Int, floor: Int): Int {
        require(valid(raw) && floor in 0..LAST)
        return when {
            delta == 0 -> raw
            raw == OFF -> if (delta > 0) floor else OFF
            raw == OVERDRIVE -> if (delta < 0) 0 else OVERDRIVE
            delta < 0 && raw >= floor -> OFF
            else -> (raw.toLong() - delta).coerceIn(0, floor.toLong()).toInt()
        }
    }
}
