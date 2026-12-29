package io.github.shengmojiaogexing.openflashtrigger

import android.content.Context
import android.content.res.Resources
import android.content.res.ColorStateList
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView

/** The workspace maps these colours to their day equivalents in StudioActivity. */
object CyberUi {
    const val BG = "#0D1320"
    const val SURFACE = "#162033"
    const val SURFACE_ALT = "#222F46"
    const val SURFACE_INPUT = "#10182B"
    const val BORDER = "#35435A"
    const val BORDER_GLOW = "#54CAD3"
    const val CYAN = "#65E9DD"
    const val ACCENT = "#54CAD3"
    const val BLUE = "#608AD8"
    const val MAGENTA = "#EEAAE7"
    const val VIOLET = "#A795F7"
    const val GOLD = "#FFE072"
    const val ORANGE = "#FF9755"
    const val PEACH = "#FFA787"
    const val ROSE = "#FC648A"
    const val GREEN = "#34D399"      // 状态在线绿
    const val AMBER = "#F59E0B"      // 警示/造型灯暖琥珀
    const val RED = "#F87171"        // 离线/危险红
    const val TEXT = "#EFF4FC"
    const val SUBTEXT = "#B7C6DC"
    const val MUTED = "#9EADC2"

    fun dp(v: Int): Int =
        TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v.toFloat(), Resources.getSystem().displayMetrics).toInt()

    fun dp(ctx: Context, v: Int): Int =
        TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v.toFloat(), ctx.resources.displayMetrics).toInt()

    fun box(
        ctx: Context,
        fill: String = SURFACE,
        stroke: String = BORDER,
        radiusDp: Int = 14,
        strokeDp: Int = 1
    ): GradientDrawable = StudioBox(ctx, fill, null, stroke, strokeDp, radiusDp)

    fun gradientBox(
        ctx: Context,
        startHex: String,
        endHex: String,
        radiusDp: Int = 14,
        strokeHex: String? = null
    ): GradientDrawable = StudioBox(ctx, startHex, endHex, strokeHex, 1, radiusDp)

    fun icon(ctx: Context, resId: Int, sizeDp: Int = 18, tintHex: String = TEXT): ImageView =
        ImageView(ctx).apply {
            setImageResource(resId)
            imageTintList = ColorStateList.valueOf(ctx.uiColor(tintHex))
            val s = dp(ctx, sizeDp)
            layoutParams = LinearLayout.LayoutParams(s, s)
        }

    fun iconBtn(
        ctx: Context,
        resId: Int,
        tintHex: String = CYAN,
        bgHex: String = SURFACE_ALT,
        strokeHex: String = BORDER,
        sizeDp: Int = 36,
        iconDp: Int = 18,
        onClick: () -> Unit
    ): LinearLayout = LinearLayout(ctx).apply {
        gravity = Gravity.CENTER
        background = box(ctx, bgHex, strokeHex, 10)
        val s = dp(ctx, sizeDp)
        layoutParams = LinearLayout.LayoutParams(s, s)
        addView(icon(ctx, resId, iconDp, tintHex))
        setOnClickListener { onClick() }
    }

    fun chip(
        ctx: Context,
        label: String,
        iconRes: Int? = null,
        bgHex: String = SURFACE_ALT,
        strokeHex: String = BORDER,
        fgHex: String = TEXT,
        mono: Boolean = false,
        onClick: (() -> Unit)? = null
    ): LinearLayout = LinearLayout(ctx).apply {
        orientation = LinearLayout.HORIZONTAL
        gravity = Gravity.CENTER_VERTICAL
        background = box(ctx, bgHex, strokeHex, 10)
        setPadding(dp(ctx, 10), dp(ctx, 7), dp(ctx, 10), dp(ctx, 7))
        if (iconRes != null) {
            val iv = icon(ctx, iconRes, 14, fgHex)
            (iv.layoutParams as LinearLayout.LayoutParams).marginEnd = dp(ctx, 5)
            addView(iv)
        }
        addView(TextView(ctx).apply {
            text = label
            textSize = 12f
            typeface = if (mono) Typeface.MONOSPACE else Typeface.DEFAULT_BOLD
            setTextColor(ctx.uiColor(fgHex))
        })
        if (onClick != null) setOnClickListener { onClick() }
    }

    fun statusDot(ctx: Context, colorHex: String, sizeDp: Int = 8): View = View(ctx).apply {
        val s = dp(ctx, sizeDp)
        layoutParams = LinearLayout.LayoutParams(s, s)
        background = GradientDrawable().apply {
            shape = GradientDrawable.OVAL
            setColor(ctx.uiColor(colorHex))
        }
    }

    fun neonButton(
        ctx: Context,
        label: String,
        iconRes: Int? = null,
        startHex: String = ACCENT,
        endHex: String = BLUE,
        fgHex: String = BG,
        onClick: () -> Unit
    ): LinearLayout = LinearLayout(ctx).apply {
        orientation = LinearLayout.HORIZONTAL
        gravity = Gravity.CENTER
        background = gradientBox(ctx, startHex, endHex, 12)
        setPadding(dp(ctx, 14), dp(ctx, 12), dp(ctx, 14), dp(ctx, 12))
        if (iconRes != null) {
            val iv = icon(ctx, iconRes, 17, fgHex)
            (iv.layoutParams as LinearLayout.LayoutParams).marginEnd = dp(ctx, 7)
            addView(iv)
        }
        addView(TextView(ctx).apply {
            text = label
            textSize = 13.5f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(ctx.uiColor(fgHex))
        })
        setOnClickListener { onClick() }
    }
}
