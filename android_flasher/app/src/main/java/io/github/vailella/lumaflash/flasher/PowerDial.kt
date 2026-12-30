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

internal class PowerDial(
    context: Context,
    private val setPower: (Int) -> Unit,
    onPress: () -> Unit
) : View(context) {
    private val pen = Paint(Paint.ANTI_ALIAS_FLAG)
    private val slop = ViewConfiguration.get(context).scaledTouchSlop
    private var pointer = -1
    private var drag: DialDrag? = null
    private var marker = 0f
    private val settle = Runnable {
        marker = 0f
        invalidate()
    }
    private var wheelTime = -1L
    private var wheelRest = 0f
    var power = 3
        set(value) {
            field = value
            invalidate()
        }

    init {
        localizedDescription = "OK · 选择功率"
        isFocusable = true
        setOnClickListener { onPress() }
    }

    private fun to(value: Int) {
        val next = value.coerceIn(0, 7)
        if (next != power) setPower(next)
    }

    private fun sample(event: MotionEvent) {
        val input = drag ?: return
        val index = event.findPointerIndex(pointer)
        if (index < 0) return finish()
        val fine = event.metaState and KeyEvent.META_SHIFT_ON != 0
        var next = power
        fun move(x: Float, y: Float, time: Long) {
            val steps = input.move(x - width / 2f, y - height / 2f, time, fine)
            next = (next + steps).coerceIn(0, 7)
        }
        // Android may batch a fast motion. Apply all samples, but redraw the rig only once.
        for (i in 0 until event.historySize) {
            move(event.getHistoricalX(index, i), event.getHistoricalY(index, i), event.getHistoricalEventTime(i))
        }
        move(event.getX(index), event.getY(index), event.eventTime)
        to(next)
        marker = input.marker.coerceIn(-power.toFloat(), 7f - power)
        invalidate()
        removeCallbacks(settle)
        postDelayed(settle, 80)
    }

    private fun finish() {
        removeCallbacks(settle)
        drag = null
        pointer = -1
        marker = 0f
        isPressed = false
        parent?.requestDisallowInterceptTouchEvent(false)
        invalidate()
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        if (!isEnabled || width <= 0) return false
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                pointer = event.getPointerId(0)
                drag = DialDrag(width.toFloat(), slop.toFloat(),
                    event.x - width / 2f, event.y - height / 2f, event.eventTime)
                isPressed = true
                parent?.requestDisallowInterceptTouchEvent(true)
                invalidate()
            }
            MotionEvent.ACTION_MOVE -> sample(event)
            MotionEvent.ACTION_UP -> {
                sample(event)
                val click = drag?.press == true
                finish()
                if (click) performClick()
            }
            MotionEvent.ACTION_POINTER_DOWN, MotionEvent.ACTION_CANCEL -> finish()
        }
        return true
    }

    override fun onDetachedFromWindow() {
        finish()
        super.onDetachedFromWindow()
    }

    override fun onGenericMotionEvent(event: MotionEvent): Boolean {
        if (isEnabled && event.actionMasked == MotionEvent.ACTION_SCROLL && event.metaState and KeyEvent.META_CTRL_ON == 0) {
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
        if (!isEnabled) return false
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
        if (!isEnabled) return false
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
            pen.color = StudioColors.mist
            pen.strokeWidth = 1.3f
            canvas.drawLine(0f, -44f, 0f, if (n % 3 == 0) -34f else -40f, pen)
            canvas.rotate(10f)
        }
        canvas.restore()
        canvas.save()
        canvas.rotate(-105f + (power + marker) * 30)
        pen.color = StudioColors.orange
        pen.strokeWidth = 4f
        canvas.drawLine(0f, -45f, 0f, -33f, pen)
        canvas.restore()
        circle(28f, if (isPressed) StudioColors.orange else StudioColors.paper)
        pen.color = if (isPressed) StudioColors.onOrange else StudioColors.ink
        pen.typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
        pen.textAlign = Paint.Align.CENTER
        pen.textSize = 15f
        canvas.drawText("OK", 0f, -(pen.ascent() + pen.descent()) / 2f, pen)
        canvas.restore()
    }
}
