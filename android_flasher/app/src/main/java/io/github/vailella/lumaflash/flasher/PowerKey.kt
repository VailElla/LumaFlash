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

/** Long click consumes the gesture, so releasing after power-off never fires the lamp. */
internal class PowerKey(
    context: Context, private val label: String, private val test: (() -> Unit)? = null, switch: () -> Unit
) : FrameLayout(context) {
    private var powered = true
    private val symbol = Symbol(context, if (test == null) Mark.POWER else Mark.BOLT, StudioColors.ink).apply { inset(12) }
    private val progress = View(context).apply {
        background = context.shape(StudioColors.orange, 2)
        pivotX = 0f
        scaleX = 0f
    }

    init {
        isFocusable = true
        addView(symbol, LayoutParams(MATCH_PARENT, MATCH_PARENT))
        addView(progress, LayoutParams(MATCH_PARENT, context.dp(3), Gravity.BOTTOM))
        setOnClickListener {
            if (powered && test != null) test.invoke()
            else Toast.makeText(context, Language.text(if (powered) "长按关机" else "长按开机"), Toast.LENGTH_SHORT).show()
        }
        setOnLongClickListener {
            stopProgress()
            switch()
            true
        }
        reflect(true)
    }

    fun reflect(on: Boolean) {
        powered = on
        if (on && test != null) {
            background = context.clickSurface(Color.rgb(255, 173, 83))
            symbol.tint(StudioColors.onOrange)
            localizedDescription = "$label，轻点本机试闪，长按关机"
            return
        }
        background = context.clickSurface(if (on) StudioColors.mint else StudioColors.soft)
        symbol.tint(if (on) StudioColors.green else StudioColors.muted)
        localizedDescription = label + if (on) "，长按关机" else "，长按开机"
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
    glyph(Mark.BOLT, StudioColors.onOrange, label, press).apply {
        inset(12)
        background = clickSurface(Color.rgb(255, 173, 83))
    }
