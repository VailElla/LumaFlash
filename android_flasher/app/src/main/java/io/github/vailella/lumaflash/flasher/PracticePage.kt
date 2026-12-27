package io.github.vailella.lumaflash.flasher

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.LinearLayout
import android.widget.SeekBar
import android.widget.TextView
import kotlin.math.roundToInt

/** Standalone teaching view, deliberately not given a flash session or a device. */
internal class PracticePage(context: Context) : LinearLayout(context) {
    private var settings = Practice()
    private val accent = 0xFF70E0BF.toInt()
    private val ink = 0xFFE6EEF8.toInt()
    private val slate = 0xFF1D2D3F.toInt()
    private val quiet = 0xFFB4C7D9.toInt()
    private val preview = Diagram(context)
    private val result = heading("", 15, ink)
    private val power = heading("", 15, ink)
    private val groups = row()
    private val sender = heading("", 15, ink)
    private val receiver = heading("", 15, ink)
    private val align = button("把闪光灯调到同一频道") { settings = settings.align(); refresh() }
    private var count = 0

    private fun dp(n: Int) = (resources.displayMetrics.density * n).roundToInt()
    private fun row() = LinearLayout(context).apply { orientation = HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
    private fun heading(label: String, size: Int, color: Int) = TextView(context).apply {
        text = label
        textSize = size.toFloat()
        setTextColor(color)
        setPadding(dp(4), dp(9), dp(4), dp(9))
    }
    private fun shape(color: Int) = GradientDrawable().apply {
        setColor(color)
        cornerRadius = dp(12).toFloat()
    }
    private fun button(label: String, action: () -> Unit) = Button(context).apply {
        text = label
        textSize = 15f
        isAllCaps = false
        setTextColor(accent)
        background = shape(slate)
        minHeight = dp(48)
        layoutParams = LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT).apply {
            setMargins(dp(3), dp(4), dp(3), dp(4))
        }
        setPadding(dp(5), dp(8), dp(5), dp(8))
        setOnClickListener { action() }
    }
    private fun channel(label: String, display: TextView, send: Boolean) = row().apply {
        fun adjust(delta: Int) {
            val value = if (send) settings.sender else settings.receiver
            val next = (value + delta - 1).mod(32) + 1
            settings = if (send) settings.copy(sender = next) else settings.copy(receiver = next)
            refresh()
        }
        addView(display, LayoutParams(0, LayoutParams.WRAP_CONTENT, 1f))
        for (step in listOf(-1, 1)) {
            val action = button(if (step < 0) "−" else "＋") { adjust(step) }
            action.contentDescription = label + if (step < 0) "减一" else "加一"
            addView(action, LayoutParams(dp(52), dp(48)).apply { setMargins(dp(4), dp(3), 0, dp(3)) })
        }
    }

    init {
        orientation = VERTICAL
        visibility = GONE
        addView(heading("仅模拟 · 不连接或触发真机", 16, 0xFFFFD987.toInt()))
        addView(preview, LayoutParams(LayoutParams.MATCH_PARENT, dp(142)))
        addView(result.apply { accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE })
        addView(heading("选择要控制的组", 14, quiet))
        for (group in 'A'..'E') {
            groups.addView(button(group.toString()) {
                settings = settings.copy(group = group)
                refresh()
            }, LayoutParams(0, dp(48), 1f).apply { setMargins(dp(3), 0, dp(3), 0) })
        }
        addView(groups)
        addView(power)
        val bar = SeekBar(context).apply {
            max = 7
            progress = settings.power
            contentDescription = "模拟闪光功率"
            setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(view: SeekBar, value: Int, user: Boolean) {
                    settings = settings.copy(power = value)
                    refresh()
                }
                override fun onStartTrackingTouch(view: SeekBar) = Unit
                override fun onStopTrackingTouch(view: SeekBar) = Unit
            })
        }
        addView(bar, LayoutParams(LayoutParams.MATCH_PARENT, dp(43)))
        addView(channel("引闪器频道", sender, true))
        addView(channel("闪光灯频道", receiver, false))
        addView(align)
        addView(button("模拟试闪") {
            count++
            preview.show(settings, settings.aligned)
            result.text = "第 $count 次 · ${settings.result()}"
            result.announceForAccessibility(result.text)
        }.apply { background = shape(accent); setTextColor(Color.BLACK) })
        addView(button("恢复默认设置") {
            count = 0
            settings = Practice()
            bar.progress = settings.power
            refresh()
        })
        addView(heading("此处演示组别、功率和频道。画面亮度不代表真实出光量。常亮灯联动需另用 LumaSync。", 13, quiet))
        refresh()
    }

    private fun refresh() {
        preview.show(settings, false)
        for (i in 0 until groups.childCount) {
            val button = groups.getChildAt(i) as Button
            button.isSelected = 'A' + i == settings.group
            button.background = shape(if (button.isSelected) accent else slate)
            button.setTextColor(if (button.isSelected) Color.BLACK else ink)
        }
        power.text = "闪光功率   ${settings.level}    ·    向右调亮"
        sender.text = "引闪器频道    ${settings.sender}"
        receiver.text = "闪光灯频道    ${settings.receiver}"
        align.visibility = if (settings.aligned) GONE else VISIBLE
        result.text = if (settings.aligned) "两边频道一致。按「模拟试闪」看看效果。" else "两边频道不同。试闪后，调到同一频道再试。"
    }
}

private class Diagram(context: Context) : View(context) {
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply { typeface = Typeface.DEFAULT_BOLD }
    private var state = Practice()
    private var lit = false
    private val dim = Runnable { lit = false; invalidate() }
    fun show(value: Practice, fired: Boolean) {
        state = value
        removeCallbacks(dim)
        lit = fired
        if (fired) postDelayed(dim, 850)
        contentDescription = "模拟引闪器，${state.group} 组，功率 ${state.level}，引闪器频道 ${state.sender}，闪光灯频道 ${state.receiver}"
        invalidate()
    }

    override fun onDetachedFromWindow() {
        removeCallbacks(dim)
        super.onDetachedFromWindow()
    }

    override fun onDraw(canvas: Canvas) {
        val scale = minOf(width / 330f, height / 142f)
        canvas.save()
        canvas.translate((width - 330 * scale) / 2, (height - 142 * scale) / 2)
        canvas.scale(scale, scale)
        fun box(x: Float, y: Float, w: Float, h: Float, r: Float, color: Int) {
            paint.color = color
            canvas.drawRoundRect(x, y, x + w, y + h, r, r, paint)
        }
        fun label(value: String, x: Float, y: Float, size: Float, color: Int) {
            paint.color = color
            paint.textSize = size
            canvas.drawText(value, x, y, paint)
        }
        box(0f, 0f, 330f, 142f, 16f, 0xFF15242D.toInt())
        box(24f, 16f, 118f, 110f, 17f, 0xFF445663.toInt())
        box(30f, 22f, 106f, 98f, 13f, 0xFF0A151B.toInt())
        label("${state.group} 组", 45f, 47f, 14f, Color.WHITE)
        label(state.level, 45f, 82f, 29f, 0xFFFFD083.toInt())
        label("频道 ${state.sender}", 45f, 104f, 12f, 0xFFAFC8D7.toInt())
        paint.color = if (state.aligned) 0xFF77DBBE.toInt() else 0xFFFFAE77.toInt()
        for (i in 0..2) canvas.drawCircle(160f + i * 12f, 66f, 2.7f, paint)
        box(225f, 59f, 56f, 67f, 11f, 0xFF3C4C5A.toInt())
        paint.color = 0xFF081218.toInt()
        canvas.drawCircle(253f, 57f, 46f, paint)
        paint.color = if (lit) Color.rgb(255, 198 + state.power * 8, 118 + state.power * 18) else 0xFF758B92.toInt()
        canvas.drawCircle(253f, 57f, 37f, paint)
        label("频道 ${state.receiver}", 232f, 118f, 12f, Color.WHITE)
        canvas.restore()
    }
}
