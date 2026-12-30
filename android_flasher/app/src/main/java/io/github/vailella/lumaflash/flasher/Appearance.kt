package io.github.vailella.lumaflash.flasher

import android.content.Context
import android.content.DialogInterface
import android.content.res.ColorStateList
import android.content.res.Configuration
import android.graphics.drawable.ColorDrawable
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.InsetDrawable
import android.graphics.drawable.RippleDrawable
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.CheckBox
import android.widget.CheckedTextView
import android.widget.EditText
import android.widget.ListView
import android.widget.ProgressBar
import android.widget.SeekBar
import android.widget.TextView
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatDelegate
import androidx.appcompat.widget.SwitchCompat
import java.util.WeakHashMap
import kotlin.properties.ReadOnlyProperty

internal enum class Appearance(val title: String, val mode: Int) {
    AUTO("自动（跟随系统）", AppCompatDelegate.MODE_NIGHT_FOLLOW_SYSTEM),
    LIGHT("浅色", AppCompatDelegate.MODE_NIGHT_NO),
    DARK("深色", AppCompatDelegate.MODE_NIGHT_YES)
}

internal var Context.appearance: Appearance
    get() {
        val saved = getSharedPreferences("display", Context.MODE_PRIVATE).getString("appearance", null)
        return Appearance.entries.firstOrNull { it.name == saved } ?: Appearance.AUTO
    }
    set(value) {
        getSharedPreferences("display", Context.MODE_PRIVATE).edit().putString("appearance", value.name).apply()
    }

// One foreground activity owns the workspace and dialogs. Retint existing views
// in place so a night-mode change cannot cancel a transfer or reset an editor.
internal object StudioColors {
    private val lightToDark = mutableMapOf<Int, Int>()
    private val darkToLight = mutableMapOf<Int, Int>()
    private fun pair(day: Long, night: Long): ReadOnlyProperty<Any?, Int> {
        val a = day.toInt()
        val b = night.toInt()
        lightToDark[a] = b
        darkToLight[b] = a
        return ReadOnlyProperty { _, _ -> if (dark) b else a }
    }

    var dark = false
        private set

    fun configure(uiMode: Int): Boolean {
        val previous = dark
        dark = uiMode and Configuration.UI_MODE_NIGHT_MASK == Configuration.UI_MODE_NIGHT_YES
        return previous != dark
    }

    fun resolve(color: Int) = (if (dark) lightToDark else darkToLight)[color] ?: color

    val ink by pair(0xff132039, 0xffeff4fc)
    val muted by pair(0xff516178, 0xffb7c6dc)
    val canvas by pair(0xfff4f7fb, 0xff0d1320)
    val paper by pair(0xffffffff, 0xff162033)
    val line by pair(0xffdbe3ee, 0xff35435a)
    val soft by pair(0xffe9eef6, 0xff23314a)
    val copper by pair(0xffa4380e, 0xffffad78)
    val warm by pair(0xfffff0e4, 0xff492a20)
    val green by pair(0xff106650, 0xff86e2c5)
    val mint by pair(0xffe3f5ec, 0xff143e36)
    val danger by pair(0xffa52a33, 0xffffa6a9)
    val blush by pair(0xfffeeeef, 0xff49242b)
    val primary by pair(0xff16223a, 0xff455a7a)
    val night = 0xff141d31.toInt()
    val orange = 0xffff9048.toInt()
    val mist = 0xffd1ddef.toInt()
    val onOrange = 0xff211c1a.toInt()
    val confirm = 0xffa62d39.toInt()
}

private val dialogs = WeakHashMap<AlertDialog, Boolean>()

internal class StudioDialog(context: Context, private val customPanel: Boolean = false) : AlertDialog.Builder(context) {
    private fun localized(value: CharSequence?) = value?.toString()?.let(Language::text)
    private fun localized(values: Array<out CharSequence>?) = values?.map { Language.text(it.toString()) }?.toTypedArray()

    override fun setTitle(title: CharSequence?) = super.setTitle(localized(title))
    override fun setMessage(message: CharSequence?) = super.setMessage(localized(message))
    override fun setPositiveButton(text: CharSequence?, listener: DialogInterface.OnClickListener?) =
        super.setPositiveButton(localized(text), listener)
    override fun setNegativeButton(text: CharSequence?, listener: DialogInterface.OnClickListener?) =
        super.setNegativeButton(localized(text), listener)
    override fun setNeutralButton(text: CharSequence?, listener: DialogInterface.OnClickListener?) =
        super.setNeutralButton(localized(text), listener)
    override fun setItems(items: Array<out CharSequence>?, listener: DialogInterface.OnClickListener?) =
        super.setItems(localized(items), listener)
    override fun setSingleChoiceItems(items: Array<out CharSequence>?, checked: Int, listener: DialogInterface.OnClickListener?) =
        super.setSingleChoiceItems(localized(items), checked, listener)

    override fun create(): AlertDialog = super.create().also {
        dialogs[it] = customPanel
        if (!customPanel) it.applyPanel()
    }
}

private fun AlertDialog.applyPanel() {
    window?.setBackgroundDrawable(InsetDrawable(context.shape(StudioColors.paper, 16), context.dp(16)))
}

internal fun View.refreshAppearance() {
    retint()
    for (dialog in dialogs.keys.toList()) {
        if (!dialog.isShowing) continue
        val decor = dialog.window?.decorView ?: continue
        // The firmware picker draws its own rounded panel on a transparent window.
        if (dialogs[dialog] == false) dialog.applyPanel()
        decor.retint(dialog = true)
    }
}

private fun View.retint(dialog: Boolean = false) {
    when (val bg = background) {
        is StudioShape -> bg.retint()
        is RippleDrawable -> if (bg.numberOfLayers > 0) {
            // Button tinting may clone a StudioShape into a plain GradientDrawable.
            when (val fill = bg.getDrawable(0)) {
                is StudioShape -> fill.retint()
                is GradientDrawable -> fill.color?.let { fill.setColor(StudioColors.resolve(it.defaultColor)) }
            }
        }
        is ColorDrawable -> bg.color = StudioColors.resolve(bg.color)
    }
    val accent = ColorStateList.valueOf(StudioColors.copper)
    when (this) {
        is Symbol -> retintSymbol()
        is EditText -> {
            setTextColor(StudioColors.ink)
            setHintTextColor(StudioColors.muted)
            if (background !is StudioShape) backgroundTintList = accent
        }
        is CheckBox -> {
            setTextColor(StudioColors.ink)
            buttonTintList = accent
        }
        is SwitchCompat -> {
            setTextColor(StudioColors.ink)
            thumbTintList = ColorStateList(
                arrayOf(intArrayOf(android.R.attr.state_checked), intArrayOf()),
                intArrayOf(StudioColors.copper, StudioColors.muted)
            )
            trackTintList = ColorStateList.valueOf(StudioColors.line)
        }
        is CheckedTextView -> {
            setTextColor(StudioColors.ink)
            checkMarkTintList = accent
        }
        is TextView -> {
            val color = currentTextColor
            when {
                getTag(R.id.studio_text_sp) != null -> if (color != android.graphics.Color.WHITE) setTextColor(StudioColors.resolve(color))
                dialog && this is Button -> setTextColor(if (StudioColors.resolve(color) == StudioColors.danger) StudioColors.danger else StudioColors.copper)
                dialog -> setTextColor(StudioColors.ink)
            }
        }
        is ProgressBar -> {
            progressTintList = accent
            if (this is SeekBar) thumbTintList = accent
        }
        is ListView -> {
            (divider as? ColorDrawable)?.color = StudioColors.line
            // Recycled system rows otherwise retain the former theme.
            invalidateViews()
        }
    }
    if (this is ViewGroup) for (i in 0 until childCount) getChildAt(i).retint(dialog)
    invalidate()
}
