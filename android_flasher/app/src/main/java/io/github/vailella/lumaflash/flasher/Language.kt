package io.github.vailella.lumaflash.flasher

import android.content.Context
import android.view.View
import android.view.ViewGroup
import android.widget.TextView
import org.json.JSONObject

/** Load the same Chinese source keys and English messages used by Studio. */
internal class Messages(private val values: Map<String, String>) {
    private val singular = Regex("""\b1 ((?:hardware )?(?:version|variant)|model|device|file|item|light)s\b""")
    private val filename = Regex("""[^\s·]+\.(bin|dfu|fri|zip|json|hex|fw)""", RegexOption.IGNORE_CASE)
    private val phrases = values.keys.sortedByDescending { it.length }.groupBy { it.first() }

    fun english(source: String): String {
        values[source]?.let { return it }
        if (source.none { it in '\u3400'..'\u9fff' } || filename.matches(source)) return source
        return buildString {
            var i = 0
            while (i < source.length) {
                val phrase = phrases[source[i]]?.firstOrNull { source.startsWith(it, i) }
                if (phrase == null) {
                    append(source[i++])
                } else {
                    val label = values.getValue(phrase)
                    if (lastOrNull()?.isLetterOrDigit() == true && label.first().isLetterOrDigit()) append(' ')
                    append(label)
                    i += phrase.length
                    if (label.last().isLetterOrDigit() && source.getOrNull(i)?.isLetterOrDigit() == true) append(' ')
                }
            }
        }.replace(singular, "1 $1")
    }
}

internal object Language {
    var current = "zh"
        private set
    private var messages: Messages? = null

    fun resolve(saved: String?, system: String?): String {
        if (saved == "en" || saved == "zh") return saved
        val tag = system.orEmpty().trim().substringBefore('-').substringBefore('_')
        return if (tag.isEmpty() || tag.equals("zh", ignoreCase = true)) "zh" else "en"
    }

    fun load(context: Context) {
        val system = runCatching { context.resources.configuration.locales[0]?.language }.getOrNull()
        current = resolve(context.getSharedPreferences("display", Context.MODE_PRIVATE).getString("language", null), system)
        if (messages == null) {
            val json = JSONObject(context.assets.open("messages.json").bufferedReader().use { it.readText() })
            messages = Messages(json.keys().asSequence().associateWith { json.getString(it) })
        }
    }

    fun toggle(context: Context) {
        current = if (current == "zh") "en" else "zh"
        context.getSharedPreferences("display", Context.MODE_PRIVATE).edit().putString("language", current).apply()
    }

    fun text(source: String): String = if (current == "en") messages!!.english(source) else source
}

// Retain source text on the view, never in a static activity or session reference.
// A switch only updates presentation, preserving USB transfers and the practice rig.
internal var TextView.localizedText: CharSequence
    get() = getTag(R.id.studio_text_source) as? String ?: text
    set(value) {
        setTag(R.id.studio_text_source, value.toString())
        text = Language.text(value.toString())
    }

internal var View.localizedDescription: CharSequence
    get() = getTag(R.id.studio_description_source) as? String ?: contentDescription ?: ""
    set(value) {
        setTag(R.id.studio_description_source, value.toString())
        contentDescription = Language.text(value.toString())
    }

internal fun View.refreshLanguage() {
    if (this is TextView) (getTag(R.id.studio_text_source) as? String)?.let { text = Language.text(it) }
    (getTag(R.id.studio_description_source) as? String)?.let { contentDescription = Language.text(it) }
    if (this is ViewGroup) for (i in 0 until childCount) getChildAt(i).refreshLanguage()
}
