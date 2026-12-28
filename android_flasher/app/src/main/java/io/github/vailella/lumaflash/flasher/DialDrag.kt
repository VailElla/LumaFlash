package io.github.vailella.lumaflash.flasher

import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.hypot
import kotlin.math.sign
import kotlin.math.sin

/** Signed angular distance in power steps, including a drag across the -π/π boundary. */
internal fun dialStep(previous: Double, next: Double): Double {
    val delta = next - previous
    return atan2(sin(delta), cos(delta)) / (PI / 6)
}

/**
 * Coordinates are relative to the dial centre. A drag starting on OK or pointing
 * straight out chooses one axis. A tangential drag follows the rim and can carry
 * on in a straight line well beyond it, in either direction.
 */
internal class DialDrag(
    private val width: Float,
    private val slop: Float,
    private var x: Float,
    private var y: Float,
    private var time: Long
) {
    private val center = hypot(x, y) <= width * .275f
    private val pitch = width / 5
    private var horizontal: Boolean? = null
    private var extensionX = 0f
    private var extensionY = 0f
    private var direction = 0.0
    private var lastStep = 0
    private var speed = 0.0
    private var rest = 0.0
    private var moved = false
    val press get() = center && !moved
    var marker = 0f
        private set

    fun move(nextX: Float, nextY: Float, at: Long, fine: Boolean): Int {
        val dx = nextX - x
        val dy = nextY - y
        val distance = hypot(dx, dy)
        if (distance == 0f || (!moved && distance < slop)) return 0
        val r = hypot(nextX, nextY)
        val oldR = hypot(x, y)
        val radial = abs(r - oldR) / distance
        if (!moved && (center || radial > .88f)) horizontal = abs(dx) > abs(dy)
        moved = true
        val delta = when (horizontal) {
            true -> dx.toDouble() / pitch
            false -> -dy.toDouble() / pitch
            null -> {
                val arc = dialStep(atan2(y.toDouble(), x.toDouble()), atan2(nextY.toDouble(), nextX.toDouble()))
                val along = dx * extensionX + dy * extensionY
                when {
                    minOf(r, oldR) < width * .12f || abs(arc) > 5.1 -> {
                        extensionX = 0f
                        extensionY = 0f
                        0.0
                    }
                    extensionX != 0f || extensionY != 0f -> {
                        if (r < width * .49f || (abs(along) < .55f * distance && radial < .45f)) {
                            extensionX = 0f
                            extensionY = 0f
                            arc
                        } else along.toDouble() / pitch
                    }
                    r > width * .62f && radial > .55f -> {
                        val sign = (if (arc == 0.0) direction else sign(arc)).toFloat()
                        extensionX = sign * dx / distance
                        extensionY = sign * dy / distance
                        val extra = minOf(distance, r - width * .62f)
                        arc * (1 - extra / distance) + sign * extra / pitch
                    }
                    else -> arc
                }
            }
        }
        x = nextX
        y = nextY
        val elapsed = at - time
        time = at
        // After the marker has settled, reversing by one pitch must undo one
        // notch even if the pointer had stopped just shy of the next notch.
        if (elapsed > 90 && delta * lastStep < 0 && rest * lastStep > 0) rest = rest.coerceIn(-.25, .25)
        if (fine || elapsed > 90 || delta * direction < 0) speed = 0.0
        val dt = maxOf(2L, elapsed).toDouble()
        if (!fine) speed += (minOf(.11, abs(delta) / dt) - speed) * (1 - exp(-dt / 25))
        if (delta != 0.0) direction = sign(delta)
        val t = ((speed - .006) / .021).coerceIn(0.0, 1.0)
        val free = t * t * (3 - 2 * t)
        rest += delta * if (fine) .25 else 1.0
        val steps = (rest + sign(rest) * (.25 + free * .25)).toInt()
        if (steps != 0) lastStep = steps
        rest -= steps
        val resisted = rest * abs(rest) * .38
        marker = (resisted + (rest - resisted) * free).toFloat()
        return steps
    }
}
