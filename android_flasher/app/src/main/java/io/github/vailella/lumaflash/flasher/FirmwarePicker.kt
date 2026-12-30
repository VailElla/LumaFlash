package io.github.vailella.lumaflash.flasher

import android.content.Context
import android.graphics.Color
import android.graphics.drawable.ColorDrawable
import android.text.InputType
import android.view.KeyEvent
import android.view.View
import android.view.ViewGroup
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.WindowManager
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputMethodManager
import android.widget.BaseAdapter
import android.widget.EditText
import android.widget.HorizontalScrollView
import android.widget.ListView
import android.widget.ScrollView
import android.widget.TextView
import androidx.appcompat.app.AlertDialog
import androidx.core.widget.doAfterTextChanged
import java.util.Locale

internal data class FirmwareChoice(
    val id: String, val title: String, val hint: String, val family: String = "", val group: Boolean = false
)

// Old imports can carry a separate linked image. Never infer that choice
// from a current target's built-in continuous-light controls.
internal fun ReleaseTarget.standard(): StandardBuild? =
    if (runCatching { appVersionKey(version) >= appVersionKey(FIRST_UNIFIED) }.getOrDefault(false))
        standardBuild(id) else null

internal fun ReleaseTarget.needsEdition(): Boolean = id == "x3pron" || standard()?.continuous == true

/** The lookup key stays the exact member path for an archive and the target id for a feed. */
internal data class PickerEntry(
    val key: String, val target: ReleaseTarget, val filename: String, val family: String = "", val board: String = ""
)

internal fun OnlineFirmware.Entry.pickerEntry() = PickerEntry(target.id, target, filename, family, board)

internal fun FirmwareArchive.pickerEntries() = members.mapNotNull { member ->
    releaseTarget(member)?.let { PickerEntry(member, it, member.substringAfterLast('/'), board = boardMarker(member)) }
}.associateBy { it.key }

internal fun PickerEntry.pickerFamily(): String {
    if (family.isNotBlank()) return family
    // Older release manifests predate the family field. Group names are for
    // browsing only. A board is always selected using its own verified key.
    when (target.id) {
        "v100" -> return "V100"
        "ad600bm_g3", "ad600m" -> return "AD600M / AD600BM"
        "it32_wz" -> return "iT32"
        "ad100proii" -> return "AD100 Pro II"
    }
    val model = target.model.removeSuffix(" (${target.generation})").removeSuffix(" (VerA)")
        .removeSuffix(" Z01").removeSuffix(" Z02")
    return if (target.mount.length == 1) model.removeSuffix(target.mount).trimEnd('-', ' ').ifEmpty { model }
    else model
}

private val numbers = Regex("\\d+")
private val candidateSpace = Regex("""候选\s+(?=\d)""")

internal fun PickerEntry.familyOrder() = pickerFamily().lowercase(Locale.ROOT)
    .replace(numbers) { it.value.padStart(6, '0') }

internal fun PickerEntry.matchesSearch(query: String): Boolean {
    if (target.id == "ad200" || target.id == "ad200a") {
        val term = query.lowercase(Locale.ROOT).replace(Regex("""[\s._-]+"""), "")
        if ("versiona" in term) {
            val ordinary = "无versiona" in term || "没有versiona" in term
            if (ordinary != (target.id == "ad200")) return false
        }
    }
    // A standalone number could match X2T or the base version of the other candidate.
    val words = query.trim().replace(candidateSpace, "候选").split(Regex("\\s+")).filter(String::isNotBlank)
    return words.all { word ->
        when {
            word.equals("Z01", true) || word.equals("Z02", true) ->
                if (board.isNotBlank()) board.equals(word, true)
                else target.matchesChoice(listOf(word), filename) && !target.choiceLabel().contains("无 Z", true)
            word.length == 1 -> target.matchesChoice(listOf(word), filename)
            else -> target.matchesChoice(listOf(word), filename) ||
                board.contains(word, true) || family.contains(word, true)
        }
    }
}

/** Never choose a board implicitly. Even a single visible search match needs a deliberate tap. */
internal fun firmwareChoices(
    names: List<String>,
    entries: Map<String, PickerEntry>,
    family: String?,
    label: (String) -> String
): List<FirmwareChoice> {
    if (entries.isEmpty()) return names.map { FirmwareChoice(it, label(it), it) }
    val visible = names.mapNotNull(entries::get)
    if (family == null) return visible.groupBy { it.pickerFamily() }.map { (name, rows) ->
        val mounts = rows.map { it.target.mount }.filter(String::isNotBlank).distinct().joinToString(" / ")
        FirmwareChoice(name, name, listOfNotNull("${rows.size} 个版本", mounts.ifBlank { null }).joinToString(" · "),
            family = name, group = true)
    }
    return visible.filter { it.pickerFamily() == family }.map { entry ->
        val target = entry.target
        val board = target.candidateName() ?: entry.board
        val info = listOf(board, target.generation, target.version)
            .filter { it.isNotBlank() && !label(entry.key).contains(it) }
        FirmwareChoice(entry.key, label(entry.key), info.joinToString(" · "), family)
    }
}

internal const val VERSION_EVIDENCE = "可查本机以前的升级记录，也可请设备售后确认版本。"

internal const val TRIAL_HINT = "先按原文件摘要选择。若不匹配，重新进入升级模式，换用同型号、同协议、同卡口、同基版的另一候选，或恢复原固件。"

internal fun pickerVersionGuidance(family: String?, recommended: Boolean): String {
    val board = family.orEmpty().lowercase(Locale.ROOT).replace(" ", "")
    return when {
        board.startsWith("ad200pro") && !board.contains("ii") ->
            "AD200 Pro 一代 G3 V1.60 有候选 1、候选 2。" + TRIAL_HINT
        board.startsWith("x2t") ->
            "X2T-C 和 S 的 G3 Legacy V1.4 各有两个候选。C 口 G3 V2.0 和 N 口不同基版不可混用。" + TRIAL_HINT
        recommended -> "请核对机身的硬件版本与推荐固件是否匹配。"
        else -> ""
    }
}

internal class FirmwarePicker(
    private val context: Context,
    private val names: List<String>,
    private val label: (String) -> String,
    private val search: (String) -> List<String>,
    private val hasPanel: (String) -> Boolean,
    private val entries: Map<String, PickerEntry>,
    private val advice: Boolean,
    private val onCancel: () -> Unit,
    private val onChoice: (String, Boolean) -> Unit
) {
    private var family: String? = null
    private var selected: String? = null
    private var mount = ""
    private val filters = context.row()
    private val filterStrip = HorizontalScrollView(context).apply {
        isHorizontalScrollBarEnabled = false
        addView(filters)
    }
    private var choices = emptyList<FirmwareChoice>()
    private var submitted = false
    private val back = context.glyph(Mark.BACK, StudioColors.ink, "返回上一级") { previous() }
    private val title = context.label("", 20, bold = true)
    private val hint = context.label("", 13, StudioColors.muted)
    private val warning = context.label("", 13, StudioColors.copper).apply {
        background = context.shape(StudioColors.warm, 10)
        inset(12)
    }
    private val query = EditText(context).apply {
        hint = Language.text(if (entries.isEmpty()) "搜索型号、卡口或文件名" else "搜索型号、卡口或基版")
        isSingleLine = true
        studioSize(16)
        imeOptions = EditorInfo.IME_ACTION_SEARCH
        inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
        background = context.shape(StudioColors.canvas, 12, StudioColors.line)
        minimumHeight = context.dp(50)
        inset(13, 10)
    }
    private val list = ListView(context).apply {
        divider = ColorDrawable(StudioColors.line)
        dividerHeight = context.dp(1)
        isFastScrollEnabled = true
    }
    private val edition = context.column()
    private val editionScroll = ScrollView(context).apply { addView(edition) }
    private val adapter = object : BaseAdapter() {
        override fun getCount() = choices.size
        override fun getItem(position: Int) = choices[position]
        override fun getItemId(position: Int) = position.toLong()
        override fun getView(position: Int, convertView: View?, parent: ViewGroup): View {
            val cell = (convertView as? ViewGroup) ?: context.row().apply {
                inset(4, 14)
                minimumHeight = context.dp(65)
                slot(context.column().apply {
                    slot(context.label("", 16, bold = true))
                    slot(context.label("", 13, StudioColors.muted), top = 4)
                }, weight = 1f)
                slot(Symbol(context, Mark.NEXT, StudioColors.muted), start = 9,
                    width = context.dp(19), height = context.dp(19))
            }
            val content = cell.getChildAt(0) as ViewGroup
            val item = getItem(position)
            (content.getChildAt(0) as TextView).localizedText = item.title
            (content.getChildAt(1) as TextView).apply {
                localizedText = item.hint
                shown(item.hint.isNotBlank() && item.hint != item.title)
            }
            return cell
        }
    }
    private lateinit var dialog: AlertDialog

    fun show(): AlertDialog {
        val body = context.column().apply {
            inset(18, 10)
            background = context.shape(StudioColors.paper, 18)
            slot(context.row().apply {
                slot(back, width = context.dp(48), height = context.dp(48))
                slot(title, weight = 1f)
                slot(context.glyph(Mark.CLOSE, StudioColors.muted, "取消选择") { dialog.cancel() },
                    width = context.dp(48), height = context.dp(48))
            })
            slot(query, top = 9)
            slot(filterStrip, top = 8)
            slot(hint, top = 12)
            slot(warning, top = 8)
            slot(editionScroll, weight = 1f, width = MATCH_PARENT, height = 0, top = 8)
            slot(list, weight = 1f, width = MATCH_PARENT, height = 0, top = 6)
        }
        dialog = StudioDialog(context, customPanel = true).setView(body)
            .setOnCancelListener { if (!submitted) onCancel() }
            .setOnKeyListener { _, code, event ->
                if (code == KeyEvent.KEYCODE_BACK && (family != null || selected != null)) {
                    if (event.action == KeyEvent.ACTION_UP) previous()
                    true
                } else false
            }.create()
        list.adapter = adapter
        list.setOnItemClickListener { _, _, position, _ ->
            val choice = choices.getOrNull(position) ?: return@setOnItemClickListener
            hideKeyboard()
            when {
                choice.group -> { family = choice.family; mount = ""; render() }
                hasPanel(choice.id) || entries[choice.id]?.target?.needsEdition() == true -> { selected = choice.id; render() }
                else -> submit(choice.id, false)
            }
        }
        query.doAfterTextChanged { render() }
        query.setOnEditorActionListener { _, action, _ ->
            if (action != EditorInfo.IME_ACTION_SEARCH) return@setOnEditorActionListener false
            hideKeyboard()
            // A search can narrow the family, but never confirm a hardware version.
            choices.singleOrNull()?.takeIf { it.group }?.let {
                family = it.family
                mount = ""
                render()
            }
            true
        }
        render()
        dialog.show()
        query.requestFocus()
        dialog.window?.apply {
            setBackgroundDrawable(ColorDrawable(Color.TRANSPARENT))
            setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_HIDDEN)
            setLayout(MATCH_PARENT, (context.resources.displayMetrics.heightPixels * 0.86).toInt())
        }
        return dialog
    }

    private fun hideKeyboard() {
        context.getSystemService(InputMethodManager::class.java)?.hideSoftInputFromWindow(query.windowToken, 0)
    }

    private fun submit(id: String, linked: Boolean) {
        if (submitted) return
        submitted = true
        dialog.dismiss()
        onChoice(id, linked)
    }

    private fun previous() {
        if (selected != null) selected = null else family = null
        render()
    }

    private fun render() {
        val id = selected
        val visible = if (query.text.isNullOrBlank()) names else search(query.text.toString())
        val mounts = visible.mapNotNull(entries::get).filter { it.pickerFamily() == family }
            .map { it.target.mount }.filter { it.isNotBlank() }.distinct().sorted()
        if (mount !in mounts) mount = ""
        filterStrip.shown(id == null && mounts.size > 1)
        filters.removeAllViews()
        if (mounts.size > 1) {
            for (name in listOf("") + mounts) {
                val active = name == mount
                val button = context.action(name.ifEmpty { "全部卡口" },
                    if (active) StudioColors.primary else StudioColors.soft,
                    if (active) Color.WHITE else StudioColors.ink) {
                    mount = name
                    render()
                }
                button.isSelected = active
                button.localizedDescription = if (name.isEmpty()) "全部卡口" else "$name 卡口"
                button.minWidth = context.dp(48)
                filters.slot(button, start = if (name.isEmpty()) 0 else 6)
            }
        }
        val filtered = if (mount.isEmpty()) visible else visible.filter {
            entries[it]?.target?.let { t -> t.mount == mount || t.id == "v100" } == true
        }
        choices = firmwareChoices(filtered, entries, family, label)
        title.localizedText = when {
            id != null -> "确认固件"
            entries.isEmpty() -> "选择包内固件"
            family != null -> family.orEmpty()
            else -> "选择设备"
        }
        back.shown(family != null || id != null)
        query.shown(id == null)
        list.shown(id == null)
        hint.localizedText = when {
            id != null -> label(id)
            choices.isEmpty() -> "没有匹配项。请清除搜索或返回上一级。"
            entries.isNotEmpty() && family == null -> "${choices.size} 个型号 · 请先选择机身"
            entries.isEmpty() -> "${choices.size} 个文件 · 请核对完整路径和版本"
            else -> "${choices.size} 个版本 · 按卡口和硬件版本核对"
        }
        warning.localizedText = if (id != null && (entries[id]?.target?.id == "x3pron" || label(id).contains("X3 Pro N", true))) {
            "X3 Pro N 完整固件会修改热靴固件。如需保留，请改用桌面本机制作并关闭双芯片 TTL 试用。"
        } else {
            pickerVersionGuidance(family, advice && family != null && choices.any { it.title.startsWith("建议 · ") })
        }
        warning.shown(warning.text.isNotBlank())
        editionScroll.shown(id != null)
        editionScroll.scrollTo(0, 0)
        edition.removeAllViews()
        if (id != null) {
            val legacy = hasPanel(id)
            val help = entries[id]?.target?.standard()?.help.orEmpty()
            if (legacy) {
                edition.slot(SourceItem(context, Mark.FLASH, "历史联动版", "含 LumaSync 面板联动。").apply {
                    setOnClickListener { submit(id, true) }
                })
            }
            edition.slot(SourceItem(context, Mark.FLASH, if (legacy) "历史普通版" else "标准固件",
                if (legacy) "保留此包的原有功能。" else help.ifBlank { "请核对版本与热靴说明。" }).apply {
                setOnClickListener { submit(id, false) }
            })
        }
        adapter.notifyDataSetChanged()
        list.setSelection(0)
    }
}
