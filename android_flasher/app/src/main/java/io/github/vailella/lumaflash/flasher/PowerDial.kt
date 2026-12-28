package io.github.vailella.lumaflash.flasher

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Typeface
import android.os.Bundle
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.View
import android.view.ViewConfiguration
import android.view.accessibility.AccessibilityNodeInfo
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.roundToInt
import kotlin.math.sin

/** Signed angular distance including a drag across the -π/π boundary. */
internal fun dialStep(previous: Double, next: Double): Double {
    val delta = next - previous
    return atan2(sin(delta), cos(delta)) / (PI / 6)
}

internal class PowerDial(
    context: Context,
    private val setPower: (Int) -> Unit,
    onPress: () -> Unit
) : View(context) {
    private val pen = Paint(Paint.ANTI_ALIAS_FLAG)
    private val slop = ViewConfiguration.get(context).scaledTouchSlop
    private var pointer = -1
    private var startX = 0f
    private var startY = 0f
    private var previousY = 0f
    private var angle = 0.0
    private var rest = 0.0
    private var center = false
    private var moved = false
    private var wheelTime = -1L
    private var wheelRest = 0f
    var power = 3
        set(value) {
            field = value
            invalidate()
        }

    init {
        contentDescription = "模拟试闪"
        isFocusable = true
        setOnClickListener { onPress() }
    }

    private fun to(value: Int) {
        val next = value.coerceIn(0, 7)
        if (next != power) setPower(next)
    }

    private fun turn(delta: Double) {
        rest += delta
        val steps = rest.toInt()
        rest -= steps
        if (steps != 0) to(power + steps)
    }

    private fun finish() {
        pointer = -1
        isPressed = false
        parent?.requestDisallowInterceptTouchEvent(false)
        invalidate()
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                pointer = event.getPointerId(0)
                startX = event.x - width / 2f
                startY = event.y - height / 2f
                center = hypot(startX, startY) <= width * .275f
                angle = atan2(startY.toDouble(), startX.toDouble())
                previousY = startY
                rest = 0.0
                moved = false
                isPressed = true
                parent?.requestDisallowInterceptTouchEvent(true)
                invalidate()
            }
            MotionEvent.ACTION_MOVE -> {
                val i = event.findPointerIndex(pointer)
                if (i < 0) return false
                val x = event.getX(i) - width / 2f
                val y = event.getY(i) - height / 2f
                if (!moved && hypot(x - startX, y - startY) < slop) return true
                moved = true
                if (center) {
                    turn((previousY - y).toDouble() / context.dp(15))
                    previousY = y
                } else {
                    val next = atan2(y.toDouble(), x.toDouble())
                    if (hypot(x, y) > width * .12f) turn(dialStep(angle, next))
                    angle = next
                }
            }
            MotionEvent.ACTION_UP -> {
                if (pointer >= 0) {
                    if (moved && abs(rest) >= .75) to(power + rest.roundToInt())
                    if (center && !moved) performClick()
                }
                finish()
            }
            MotionEvent.ACTION_POINTER_DOWN, MotionEvent.ACTION_CANCEL -> finish()
        }
        return true
    }

    override fun onGenericMotionEvent(event: MotionEvent): Boolean {
        if (event.actionMasked == MotionEvent.ACTION_SCROLL && event.metaState and KeyEvent.META_CTRL_ON == 0) {
            val delta = event.getAxisValue(MotionEvent.AXIS_VSCROLL)
                .takeIf { it != 0f } ?: event.getAxisValue(MotionEvent.AXIS_HSCROLL)
            if (event.eventTime - wheelTime > 200 || wheelRest * delta < 0) wheelRest = 0f
            wheelTime = event.eventTime
            wheelRest += delta
            val steps = wheelRest.toInt()
            wheelRest -= steps
            if (steps != 0) to(power + steps)
            return true
        }
        return super.onGenericMotionEvent(event)
    }

    override fun onKeyDown(keyCode: Int, event: KeyEvent): Boolean {
        when (keyCode) {
            KeyEvent.KEYCODE_DPAD_UP, KeyEvent.KEYCODE_DPAD_RIGHT -> to(power + 1)
            KeyEvent.KEYCODE_DPAD_DOWN, KeyEvent.KEYCODE_DPAD_LEFT -> to(power - 1)
            else -> return super.onKeyDown(keyCode, event)
        }
        return true
    }

    override fun onInitializeAccessibilityNodeInfo(info: AccessibilityNodeInfo) {
        super.onInitializeAccessibilityNodeInfo(info)
        info.className = "android.widget.Button"
        info.isScrollable = true
        if (power < 7) info.addAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_SCROLL_FORWARD)
        if (power > 0) info.addAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_SCROLL_BACKWARD)
    }

    override fun performAccessibilityAction(action: Int, arguments: Bundle?): Boolean {
        when (action) {
            AccessibilityNodeInfo.ACTION_SCROLL_FORWARD -> to(power + 1)
            AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD -> to(power - 1)
            else -> return super.performAccessibilityAction(action, arguments)
        }
        return true
    }

    override fun onDraw(canvas: Canvas) {
        val scale = minOf(width, height) / 100f
        canvas.save()
        canvas.translate(width / 2f, height / 2f)
        canvas.scale(scale, scale)
        fun circle(r: Float, color: Int) {
            pen.color = color
            canvas.drawCircle(0f, 0f, r, pen)
        }
        circle(49f, if (isFocused || isPressed) StudioColors.orange else Color.rgb(132, 154, 171))
        circle(46.5f, Color.rgb(39, 57, 73))
        canvas.save()
        canvas.rotate(-105f)
        repeat(22) { n ->
            pen.color = if (n == power * 3) StudioColors.orange else StudioColors.mist
            pen.strokeWidth = if (n == power * 3) 4f else 1.3f
            canvas.drawLine(0f, -44f, 0f, if (n % 3 == 0) -34f else -40f, pen)
            canvas.rotate(10f)
        }
        canvas.restore()
        circle(28f, if (isPressed) StudioColors.orange else StudioColors.paper)
        pen.color = StudioColors.ink
        pen.typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
        pen.textAlign = Paint.Align.CENTER
        pen.textSize = 15f
        canvas.drawText("试闪", 0f, -(pen.ascent() + pen.descent()) / 2f, pen)
        canvas.restore()
    }
}
