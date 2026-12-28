package io.github.vailella.lumaflash.flasher

import android.content.Context
import android.graphics.Color
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.ViewConfiguration
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.widget.FrameLayout
import android.widget.Toast

/** Independent simulated power switch. Use the system long-press timeout and accessibility action. */
internal class PowerKey(context: Context, private val label: String, switch: () -> Unit) : FrameLayout(context) {
    private val symbol = Symbol(context, Mark.POWER, StudioColors.ink).apply { inset(12) }
    private val progress = View(context).apply {
        background = context.shape(StudioColors.orange, 2)
        pivotX = 0f
        scaleX = 0f
    }

    init {
        isFocusable = true
        addView(symbol, LayoutParams(MATCH_PARENT, MATCH_PARENT))
        addView(progress, LayoutParams(MATCH_PARENT, context.dp(3), Gravity.BOTTOM))
        setOnClickListener { Toast.makeText(context, "长按电源键可开关机", Toast.LENGTH_SHORT).show() }
        setOnLongClickListener {
            stopProgress()
            switch()
            true
        }
        reflect(true)
    }

    fun reflect(on: Boolean) {
        background = context.clickSurface(if (on) StudioColors.mint else StudioColors.soft)
        symbol.tint(if (on) StudioColors.green else StudioColors.muted)
        contentDescription = label + if (on) "，长按关机" else "，长按开机"
    }

    private fun stopProgress() {
        progress.animate().cancel()
        progress.scaleX = 0f
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                progress.animate().scaleX(1f).setDuration(ViewConfiguration.getLongPressTimeout().toLong()).start()
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> stopProgress()
        }
        return super.onTouchEvent(event)
    }

    override fun onDetachedFromWindow() {
        stopProgress()
        super.onDetachedFromWindow()
    }
}

internal fun Context.pilot(label: String, press: () -> Unit) =
    glyph(Mark.BOLT, StudioColors.ink, label, press).apply {
        inset(12)
        background = clickSurface(Color.rgb(255, 173, 83))
    }
