package io.github.vailella.lumaflash.flasher

/** Single-group practice desk. No references to firmware, permissions or a USB session. */
internal class PracticeRig {
    enum class Response(val label: String) {
        WAITING("待试闪"), FLASH("已闪光"), CHANNEL("频道不同"), GROUP("组别不同")
    }

    data class Lamp(val channel: Int, val group: Char, val response: Response = Response.WAITING) {
        init { require(channel in 1..32 && group in 'A'..'E') }

        fun receive(source: Practice) = when {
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
        receivers[index] = Lamp(channel, group)
        clearResult()
    }

    fun remove(index: Int) {
        if (receivers.size <= 1) return
        receivers.removeAt(index)
        clearResult()
    }

    fun align() {
        for (i in receivers.indices) receivers[i] = Lamp(sender, selected)
    }

    fun fire(): String {
        attempts++
        val source = state
        for ((i, lamp) in receivers.withIndex()) receivers[i] = lamp.copy(response = lamp.receive(source))
        val lit = receivers.count { it.response == Response.FLASH }
        flashes += lit
        return "第 $attempts 次 · $lit / ${receivers.size} 盏闪光"
    }
}
