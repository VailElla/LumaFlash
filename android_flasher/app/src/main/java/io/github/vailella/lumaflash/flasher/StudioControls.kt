package io.github.vailella.lumaflash.flasher

import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import androidx.core.graphics.PathParser
import kotlin.math.roundToInt

/** The native guide and the simulated lighting desk use the same control scale. */
internal object StudioColors {
    val ink = Color.rgb(23, 35, 48)
    val night = Color.rgb(25, 36, 48)
    val muted = Color.rgb(82, 96, 111)
    val canvas = Color.rgb(244, 245, 245)
    val paper = Color.WHITE
    val line = Color.rgb(218, 224, 227)
    val soft = Color.rgb(235, 239, 242)
    val orange = Color.rgb(255, 119, 71)
    val copper = Color.rgb(159, 55, 20)
    val warm = Color.rgb(255, 240, 231)
    val green = Color.rgb(16, 102, 80)
    val mint = Color.rgb(227, 245, 236)
    val danger = Color.rgb(165, 42, 51)
    val blush = Color.rgb(254, 238, 239)
    val mist = Color.rgb(205, 217, 227)
}

internal fun Context.dp(value: Int) = (value * resources.displayMetrics.density).roundToInt()

private val Context.displayPreferences
    get() = getSharedPreferences("display", Context.MODE_PRIVATE)

internal val fontChoices = listOf(90, 100, 110, 120)
internal val Context.studioFontPercent
    get() = displayPreferences.getInt("fontPercent", 100).takeIf { it in fontChoices } ?: 100

internal fun TextView.studioSize(sp: Int) {
    setTag(R.id.studio_text_sp, sp)
    textSize = sp * context.studioFontPercent / 100f
}

// Keep the active selection, practice rig and USB session intact while adjusting text.
internal fun View.applyFontPercent(percent: Int) {
    require(percent in fontChoices)
    context.displayPreferences.edit().putInt("fontPercent", percent).apply()
    fun visit(v: View) {
        if (v is TextView) (v.getTag(R.id.studio_text_sp) as? Int)?.let { v.textSize = it * percent / 100f }
        if (v is ViewGroup) for (i in 0 until v.childCount) visit(v.getChildAt(i))
    }
    visit(this)
}

internal fun View.inset(horizontal: Int, vertical: Int = horizontal) {
    val h = context.dp(horizontal)
    val v = context.dp(vertical)
    setPadding(h, v, h, v)
}

internal fun Context.shape(color: Int, radius: Int = 14, stroke: Int = Color.TRANSPARENT) =
    GradientDrawable().apply {
        setColor(color)
        cornerRadius = dp(radius).toFloat()
        if (stroke != Color.TRANSPARENT) setStroke(dp(1), stroke)
    }

internal fun Context.clickSurface(color: Int, radius: Int = 10, stroke: Int = Color.TRANSPARENT): RippleDrawable {
    val ripple = if (color == StudioColors.night) 0x38FFFFFF else 0x180A2533
    return RippleDrawable(ColorStateList.valueOf(ripple), shape(color, radius, stroke), shape(Color.WHITE, radius))
}

internal fun Context.column() = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
internal fun Context.row() = LinearLayout(this).apply {
    orientation = LinearLayout.HORIZONTAL
    gravity = Gravity.CENTER_VERTICAL
    isBaselineAligned = false
}

internal fun Context.panel() = column().apply {
    background = shape(StudioColors.paper, 16, StudioColors.line)
    inset(16)
}

internal fun LinearLayout.slot(
    view: View,
    weight: Float = 0f,
    top: Int = 0,
    start: Int = 0,
    width: Int = if (weight > 0) 0 else if (orientation == LinearLayout.VERTICAL) MATCH_PARENT else WRAP_CONTENT,
    height: Int = WRAP_CONTENT
) {
    addView(view, LinearLayout.LayoutParams(width, height, weight).apply {
        topMargin = context.dp(top)
        marginStart = context.dp(start)
    })
}

internal fun LinearLayout.divider(top: Int = 0) =
    slot(View(context).apply { setBackgroundColor(StudioColors.line) }, top = top, height = context.dp(1))

internal fun Context.label(value: String, size: Int = 14, color: Int = StudioColors.ink, bold: Boolean = false) =
    TextView(this).apply {
        text = value
        studioSize(size)
        setTextColor(color)
        if (bold) typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
        includeFontPadding = false
        setLineSpacing(dp(2).toFloat(), 1f)
        textDirection = View.TEXT_DIRECTION_LOCALE
    }

internal fun Context.action(
    title: String,
    fill: Int = StudioColors.soft,
    tint: Int = StudioColors.ink,
    press: () -> Unit
) = Button(this).apply {
    text = title
    isAllCaps = false
    studioSize(14)
    typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
    minimumHeight = dp(48)
    minHeight = dp(48)
    minimumWidth = 0
    minWidth = 0
    includeFontPadding = false
    setTextColor(tint)
    stateListAnimator = null
    backgroundTintList = null
    background = clickSurface(fill)
    inset(11, 10)
    setOnClickListener { press() }
}

internal fun View.available(enabled: Boolean) {
    isEnabled = enabled
    alpha = if (enabled) 1f else 0.48f
}

internal fun View.shown(yes: Boolean) {
    visibility = if (yes) View.VISIBLE else View.GONE
}

internal enum class Mark(val path: String) {
    BRAND("M9 2h7L9 15H2z M16 9h7l-7 13H9z M3 17h5l-3 5H0z"),
    ONLINE("M12 3v12 M7 10l5 5 5-5 M4 16v4h16v-4"),
    FILE("M3 5h7l2 3h9v11H3z M3 11h18"),
    PACK("M2 7l10-5 10 5-10 5z M2 12l10 5 10-5 M2 17l10 5 10-5"),
    USB("M12 21V3 M9 6l3-3 3 3 M12 15l-6-3V8 M12 18l6-3v-4 M17 10h2v2h-2z"),
    FLASH("M6 9V4h12v5H6z M8 9v9h8V9 M10 21h4 M11 13h2"),
    BOLT("M14 2L4 14h7l-1 8 10-12h-7z"),
    POWER("M12 2v10 M6 5.7a9 9 0 1 0 12 0"),
    RADIO("M8 8a6 6 0 0 0 0 8 M16 16a6 6 0 0 0 0-8 M5 5a10 10 0 0 0 0 14 M19 19a10 10 0 0 0 0-14 M14 12a2 2 0 1 1-4 0 2 2 0 0 1 4 0z"),
    TOOLS("M3 7h4 M11 7h10 M3 17h10 M17 17h4 M7 4h4v6H7z M13 14h4v6h-4z"),
    CHECK("M4 12l5 5L20 6"),
    NEXT("M9 6l6 6-6 6"),
    BACK("M15 6l-6 6 6 6"),
    CLOSE("M6 6l12 12 M18 6L6 18")
}

internal class Symbol(context: Context, mark: Mark, color: Int) : View(context) {
    private val symbol = PathParser.createPathFromPathData(mark.path)
    private val pen = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        this.color = color
        style = if (mark == Mark.BRAND) Paint.Style.FILL else Paint.Style.STROKE
        strokeWidth = 1.8f
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }

    fun tint(color: Int) { pen.color = color; invalidate() }

    override fun onDraw(canvas: Canvas) {
        val scale = minOf(width - paddingLeft - paddingRight, height - paddingTop - paddingBottom) / 24f
        canvas.save()
        canvas.translate((width - 24 * scale) / 2, (height - 24 * scale) / 2)
        canvas.scale(scale, scale)
        canvas.drawPath(symbol, pen)
        canvas.restore()
    }
}

internal fun Context.glyph(mark: Mark, color: Int, description: String, click: () -> Unit) =
    Symbol(this, mark, color).apply {
        contentDescription = description
        inset(13)
        background = clickSurface(Color.TRANSPARENT)
        isFocusable = true
        setOnClickListener { click() }
    }

internal class SourceItem(context: Context, icon: Mark, title: String, description: String) :
    LinearLayout(context) {
    val titleView = context.label(title, 16, bold = true)
    val caption = context.label(description, 13, StudioColors.muted)

    init {
        gravity = Gravity.CENTER_VERTICAL
        orientation = HORIZONTAL
        isFocusable = true
        isClickable = true
        importantForAccessibility = IMPORTANT_FOR_ACCESSIBILITY_YES
        background = context.clickSurface(StudioColors.paper, 10)
        inset(0, 12)
        val symbol = Symbol(context, icon, StudioColors.ink).apply {
            inset(9)
            background = context.shape(StudioColors.soft, 11)
        }
        slot(symbol, width = context.dp(41), height = context.dp(41))
        slot(context.column().apply {
            slot(titleView)
            slot(caption, top = 4)
        }, weight = 1f, start = 13)
        slot(Symbol(context, Mark.NEXT, StudioColors.muted), start = 6,
            width = context.dp(18), height = context.dp(18))
    }
}
