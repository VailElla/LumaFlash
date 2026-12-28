package io.github.vailella.lumaflash.flasher

/** Single-group practice desk. No references to firmware, permissions or a USB session. */
internal class PracticeRig {
    enum class Response(val label: String) {
        WAITING("待试闪"), FLASH("已闪光"), CHANNEL("频道不同"), GROUP("组别不同"), OFF("已关机")
    }

    data class Lamp(val channel: Int, val group: Char, val response: Response = Response.WAITING, val on: Boolean = true) {
        init { require(channel in 1..32 && group in 'A'..'E') }

        fun receive(source: Practice) = when {
            !on -> Response.OFF
            channel != source.sender -> Response.CHANNEL
            group != source.group -> Response.GROUP
            else -> Response.FLASH
        }
    }

    private val levels = IntArray(5) { Practice().power }
    private var selected = 'A'
    private var sender = 1
    private val receivers = mutableListOf(Lamp(1, 'A'))
    val lamps: List<Lamp> get() = receivers
    val state get() = Practice(selected, levels[selected - 'A'], sender, receivers.first().channel)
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
        require(group in 'A'..'E')
        selected = group
        clearResult()
    }

    fun power(value: Int) {
        levels[selected - 'A'] = value.coerceIn(0, 7)
        clearResult()
    }

    fun channel(transmitter: Boolean, value: Int) {
        val ch = value.coerceIn(1, 32)
        if (transmitter) sender = ch else receivers[0] = receivers[0].copy(channel = ch)
        clearResult()
    }

    fun add() {
        if (!canAdd) return
        receivers.add(Lamp(sender, selected))
        clearResult()
    }

    fun configure(index: Int, channel: Int, group: Char) {
        if (!receivers[index].on) return
        receivers[index] = Lamp(channel, group)
        clearResult()
    }

    fun remove(index: Int) {
        if (receivers.size <= 1) return
        receivers.removeAt(index)
        clearResult()
    }

    fun align() {
        if (!masterOn) return
        for ((i, lamp) in receivers.withIndex()) if (lamp.on) receivers[i] = Lamp(sender, selected)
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
