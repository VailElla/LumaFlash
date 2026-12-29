package io.github.shengmojiaogexing.openflashtrigger

import android.content.Context
import android.content.res.ColorStateList
import android.content.res.Configuration
import android.graphics.Color
import android.graphics.drawable.ColorDrawable
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.InsetDrawable
import android.os.Bundle
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.CheckedTextView
import android.widget.CompoundButton
import android.widget.EditText
import android.widget.ImageView
import android.widget.TextView
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.appcompat.app.AppCompatDelegate
import androidx.core.view.WindowCompat
import java.util.WeakHashMap

// The camera overlay and photo preview have their own fixed backgrounds.
// Menus and workspaces share the same appearance preference.
private object Palette {
    private val day = mapOf(
        CyberUi.BG to "#F4F7FB", CyberUi.SURFACE to "#FFFFFF", CyberUi.SURFACE_ALT to "#E9EEF6",
        CyberUi.SURFACE_INPUT to "#F8FAFC", CyberUi.BORDER to "#D1DBE9",
        CyberUi.TEXT to "#132039", CyberUi.SUBTEXT to "#44566A", CyberUi.MUTED to "#556577",
        CyberUi.GOLD to "#9D4810", CyberUi.ORANGE to "#A4380E",
        CyberUi.PEACH to "#A5353E", CyberUi.ROSE to "#9E184F",
        "#362121" to "#FFF0E4", "#341C2D" to "#FDECF0",
        CyberUi.CYAN to "#096860", CyberUi.ACCENT to "#10665E", CyberUi.BLUE to "#255667",
        CyberUi.MAGENTA to "#863959", CyberUi.VIOLET to "#624B84", CyberUi.GREEN to "#14654E",
        CyberUi.AMBER to "#884B09", CyberUi.RED to "#A52834",
        "#072617" to "#DEF5E5", "#08241C" to "#E1F6ED", "#0A2A3D" to "#D9EDF9",
        "#0C2135" to "#DCEEF6", "#0E251F" to "#E2F4EA", "#102728" to "#E3F4F4",
        "#122620" to "#E5F5EE", "#13262A" to "#E5F2F6", "#132928" to "#E0F3F0",
        "#14222B" to "#E6F1F7", "#15252B" to "#E7F2F8", "#152B2B" to "#DEF2EF",
        "#18292F" to "#E3EFF6", "#240C1E" to "#FBE8F3", "#241925" to "#F8EBF2",
        "#2A0E2C" to "#F7E6FA", "#2A151B" to "#FFECEC", "#2A2112" to "#FFF1D8",
        "#3B1B22" to "#FEEBEE"
    ).entries.associate { Color.parseColor(it.key) to Color.parseColor(it.value) }
    private val night = day.entries.associate { it.value to it.key }
    fun resolve(color: Int, dark: Boolean) = (if (dark) night else day)[color] ?: color
}

internal fun Context.uiColor(hex: String): Int {
    val color = Color.parseColor(hex)
    return if (this is StudioActivity) resolveColor(color) else color
}

// Remember the original gradient and outline so a change can be applied to
// already visible cards without rebuilding an active firmware session.
internal class StudioBox(
    context: Context, private val fill: String, private val end: String?,
    private val edge: String?, private val stroke: Int, radius: Int
) : GradientDrawable() {
    init {
        cornerRadius = CyberUi.dp(context, radius).toFloat()
        orientation = Orientation.TL_BR
        paint(context)
    }
    fun paint(context: Context) {
        if (end == null) setColor(context.uiColor(fill))
        else colors = intArrayOf(context.uiColor(fill), context.uiColor(end))
        if (edge != null && stroke > 0) setStroke(CyberUi.dp(context, stroke), context.uiColor(edge))
    }
}

abstract class StudioActivity : AppCompatActivity() {
    private val settings by lazy { getSharedPreferences("display", MODE_PRIVATE) }
    private val modes = listOf(AppCompatDelegate.MODE_NIGHT_FOLLOW_SYSTEM,
        AppCompatDelegate.MODE_NIGHT_NO, AppCompatDelegate.MODE_NIGHT_YES)
    private var night = true
    private val dialogs = WeakHashMap<AlertDialog, Unit>()
    internal fun resolveColor(color: Int) = Palette.resolve(color, night)

    override fun onCreate(savedInstanceState: Bundle?) {
        delegate.localNightMode = settings.getInt("appearance", modes.first()).takeIf { it in modes } ?: modes.first()
        super.onCreate(savedInstanceState)
        updateAppearance()
    }

    protected fun chooseAppearance() {
        StudioAlert(this).setTitle("外观").setSingleChoiceItems(
            arrayOf("自动（跟随系统）", "浅色", "深色"), modes.indexOf(delegate.localNightMode)
        ) { dialog, index ->
            dialog.dismiss()
            settings.edit().putInt("appearance", modes[index]).apply()
            delegate.localNightMode = modes[index]
        }.setNegativeButton("取消", null).show()
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        updateAppearance()
    }

    private fun updateAppearance() {
        night = resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK == Configuration.UI_MODE_NIGHT_YES
        window.statusBarColor = uiColor(CyberUi.BG)
        window.navigationBarColor = window.statusBarColor
        WindowCompat.getInsetsController(window, window.decorView).apply {
            isAppearanceLightStatusBars = !night
            isAppearanceLightNavigationBars = !night
        }
        window.decorView.findViewById<View>(android.R.id.content)?.recolor()
        for (dialog in dialogs.keys.toList()) if (dialog.isShowing) {
            panel(dialog)
            dialog.window?.decorView?.recolor(dialog = true)
        }
    }

    private fun panel(dialog: AlertDialog) {
        dialog.window?.setBackgroundDrawable(InsetDrawable(
            CyberUi.box(this, CyberUi.SURFACE, strokeDp = 0), CyberUi.dp(this, 16)))
    }

    protected class StudioAlert(private val owner: StudioActivity) : AlertDialog.Builder(owner) {
        override fun create(): AlertDialog = super.create().also {
            owner.dialogs[it] = Unit
            owner.panel(it)
        }
    }

    private fun View.recolor(dialog: Boolean = false) {
        when (val bg = background) {
            is StudioBox -> bg.paint(this@StudioActivity)
            is ColorDrawable -> bg.color = resolveColor(bg.color)
            is GradientDrawable -> bg.color?.let { bg.setColor(resolveColor(it.defaultColor)) }
        }
        when (this) {
            is TextView -> {
                setTextColor(when {
                    dialog && this is Button -> uiColor(CyberUi.CYAN)
                    dialog -> uiColor(CyberUi.TEXT)
                    else -> resolveColor(currentTextColor)
                })
                if (this is EditText) setHintTextColor(uiColor(CyberUi.MUTED))
                if (this is CheckedTextView) checkMarkTintList = ColorStateList.valueOf(uiColor(CyberUi.CYAN))
                if (this is CompoundButton) buttonTintList = ColorStateList.valueOf(uiColor(CyberUi.CYAN))
            }
            is ImageView -> imageTintList?.let {
                imageTintList = ColorStateList.valueOf(resolveColor(it.defaultColor))
            }
            is ViewGroup -> for (i in 0 until childCount) getChildAt(i).recolor(dialog)
        }
    }
}
