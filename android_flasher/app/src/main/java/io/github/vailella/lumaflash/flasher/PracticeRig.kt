package io.github.vailella.lumaflash.flasher

/** Single-group practice desk. No references to firmware, permissions or a USB session. */
internal class PracticeRig {
    enum class Response(val label: String) {
        WAITING("待试闪"), FLASH("已闪光"), CHANNEL("频道不同"), GROUP("组别不同"),
        ID("ID 不同"), MODE("模式不同"), OFF("已关机")
    }

    /** Virtual controls for a desk with shared pairing material. No group or shot fields. */
    data class Request(val channel: Int, val id: Int, val carrier: PracticeMode, val mode: PracticeMode)

    data class Lamp(
        val channel: Int, val group: Char, val response: Response = Response.WAITING,
        val on: Boolean = true, val id: Int = 0, val mode: PracticeMode = PracticeMode.OFF
    ) {
        init { require(channel in 1..32 && group in PRACTICE_GROUPS && id in 0..99) }

        fun receive(request: Request): Lamp {
            if (!on || channel != request.channel || id != request.id || mode != request.carrier) return this
            return if (request.mode == mode) this else copy(mode = request.mode)
        }

        fun receive(source: Practice) = when {
            !on -> Response.OFF
            channel != source.sender -> Response.CHANNEL
            id != source.radioId -> Response.ID
            mode != source.radioMode -> Response.MODE
            group != source.group -> Response.GROUP
            else -> Response.FLASH
        }
    }

    private val levels = IntArray(PRACTICE_GROUPS.length) { Practice().power }
    private var selected = 'A'
    private var sender = 1
    private var radioId = 0
    private var radioMode = PracticeMode.OFF
    var modeLink = false
        private set
    private val receivers = mutableListOf(Lamp(1, 'A'))
    val lamps: List<Lamp> get() = receivers
    val state get() = Practice(selected, levels[PRACTICE_GROUPS.indexOf(selected)], sender, receivers.first().channel, radioId, radioMode)
    val canAdd get() = receivers.size < 4
    val matches get() = receivers.count { it.receive(state) == Response.FLASH }
    var masterOn = true
        private set
    var attempts = 0
        private set
    var flashes = 0
        private set

    private fun clearResult() {
        for ((i, lamp) in receivers.withIndex()) receivers[i] = lamp.copy(response = Response.WAITING)
    }

    fun choose(group: Char) {
        require(group in PRACTICE_GROUPS)
        selected = group
        clearResult()
    }

    fun power(value: Int) {
        levels[PRACTICE_GROUPS.indexOf(selected)] = value.coerceIn(0, 7)
        clearResult()
    }

    fun channel(transmitter: Boolean, value: Int) {
        val ch = value.coerceIn(1, 32)
        if (transmitter) sender = ch else receivers[0] = receivers[0].copy(channel = ch)
        clearResult()
    }

    fun id(value: Int) {
        require(value in 0..99)
        if (!masterOn) return
        radioId = value
        clearResult()
    }

    fun link(enabled: Boolean) {
        if (!masterOn || enabled == modeLink) return
        modeLink = enabled
        if (enabled) select(radioMode)
    }

    fun select(mode: PracticeMode) {
        if (!masterOn) return
        radioMode = mode
        if (modeLink) {
            // Each listener decides independently, including when the master reselects its mode.
            for (carrier in PracticeMode.entries.reversed()) {
                val request = Request(sender, radioId, carrier, mode)
                receivers.replaceAll { it.receive(request) }
            }
        }
        clearResult()
    }

    fun add() {
        if (!canAdd) return
        receivers.add(Lamp(sender, selected))
        clearResult()
    }

    fun configure(
        index: Int, channel: Int, group: Char,
        id: Int = receivers[index].id, mode: PracticeMode = receivers[index].mode
    ) {
        val lamp = receivers[index]
        if (!lamp.on) return
        receivers[index] = lamp.copy(channel = channel, group = group, id = id, mode = mode)
        clearResult()
    }

    fun remove(index: Int) {
        if (receivers.size <= 1) return
        receivers.removeAt(index)
        clearResult()
    }

    fun align() {
        if (!masterOn) return
        for ((i, lamp) in receivers.withIndex()) if (lamp.on) receivers[i] = lamp.copy(channel = sender, group = selected)
        clearResult()
    }

    fun switchMaster() {
        masterOn = !masterOn
        clearResult()
    }

    fun switchLamp(index: Int) {
        val lamp = receivers[index]
        receivers[index] = lamp.copy(on = !lamp.on)
        clearResult()
    }

    fun testLamp(index: Int): Boolean {
        val lamp = receivers[index]
        if (!lamp.on) return false
        clearResult()
        receivers[index] = lamp.copy(response = Response.FLASH)
        flashes++
        return true
    }

    fun fire(): String {
        if (!masterOn) return "主控已关机"
        attempts++
        val source = state
        for ((i, lamp) in receivers.withIndex()) receivers[i] = lamp.copy(response = lamp.receive(source))
        val lit = receivers.count { it.response == Response.FLASH }
        flashes += lit
        return "第 $attempts 次 · $lit / ${receivers.size} 盏闪光"
    }
}
