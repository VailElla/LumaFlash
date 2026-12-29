package io.github.vailella.lumaflash.flasher

import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Typeface
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.CheckBox
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import java.util.Locale

internal class FlashWorkspace(
    context: Context,
    private val events: Events,
    hasBundle: Boolean,
    version: String
) : LinearLayout(context) {
    data class Events(
        val mode: (Boolean) -> Unit,
        val tools: () -> Unit,
        val project: () -> Unit,
        val chooseOnline: () -> Unit,
        val chooseFile: () -> Unit,
        val lookupReference: () -> Unit,
        val choosePack: () -> Unit,
        val chooseKey: () -> Unit,
        val fileInfo: () -> Unit,
        val scan: () -> Unit,
        val confirm: (Boolean) -> Unit,
        val rehearse: () -> Unit,
        val review: () -> Unit,
        val stop: () -> Unit
    )

    private val title = context.label("准备固件", 24, Color.WHITE, true)
    private val subtitle = context.label("", 13, StudioColors.mist)
    private val stepLabels = listOf("准备固件", "核对设备", "写入").map { context.label(it, 12) }
    private val segmentBars = stepLabels.map { View(context) }
    private val hero = context.column()
    val updateButton = context.action("应用更新", StudioColors.soft, StudioColors.copper) {}.apply {
        studioSize(13)
        inset(8, 8)
        maxWidth = context.dp(116)
    }
    private val projectButton = context.action("☆  GitHub 项目", StudioColors.soft, StudioColors.ink, events.project)
    private val brandButton = context.glyph(Mark.TOOLS, StudioColors.ink, "设置与记录", events.tools)
    val libraryButton = context.action("正在校验内置固件库…", StudioColors.soft, StudioColors.copper) {}.apply {
        studioSize(13)
        shown(false)
    }
    private val scroll = ScrollView(context)
    private val firmwarePage = context.column()
    private val practice = PracticePage(context)
    private val source = context.panel()
    private val key = context.action("默认 KEY · ${Pairing.PUBLIC}", StudioColors.soft, StudioColors.ink, events.chooseKey)
    private val online = SourceItem(context, Mark.ONLINE, "选择设备", "正在读取固件清单…")
    private val local = SourceItem(context, Mark.FILE, "导入本机文件", "保留文件原有配置 · BIN、DFU、FRI 和 ZIP")
    private val reference = context.action("按已有固件文件查版本", StudioColors.soft, StudioColors.ink,
        events.lookupReference).apply { shown(false) }
    private val pack = SourceItem(context, Mark.PACK, "用随附更新包制作", "默认 KEY 为 ${Pairing.PUBLIC}，选择机型后提供匹配的底包")
    private val selected = context.panel()
    private val name = context.label("", 17, bold = true)
    private val fileDetails = context.label("", 13, StudioColors.muted)
    private val fileDigest = context.label("", 12, StudioColors.muted)
    private val chooseAgain = context.action("更换固件") { expandSources(!source.isShown) }
    private val more = context.action("文件详情", press = events.fileInfo)
    private val connection = context.panel()
    private val connectionLabel = context.label("设备连接", 17, bold = true)
    private val usbCaption = context.label("", 13, StudioColors.muted)
    private val usbAction = context.action("检查设备连接", press = events.scan)
    private val advice = context.label("", 14)
    private val manual = CheckBox(context)
    val verify = CheckBox(context)
    private val review = context.action("核对并写入真机", StudioColors.confirm, Color.WHITE, events.review)
    private val rehearse = context.action("模拟演练", StudioColors.primary, Color.WHITE, events.rehearse)
    private val rehearsalSection = context.panel()
    private val stop = context.action("中止任务", StudioColors.blush, StudioColors.danger, events.stop)
    val progress = ProgressBar(context, null, android.R.attr.progressBarStyleHorizontal)
    val stage = context.label("", 14)
    private val output = context.panel()
    private var expanded = false
    private var refreshing = false

    private val tabs = listOf(
        navItem(Mark.FLASH, "刷写固件") { events.mode(false) },
        navItem(Mark.RADIO, "模拟引闪") { events.mode(true) }
    )

    init {
        orientation = VERTICAL
        setBackgroundColor(StudioColors.canvas)
        slot(context.row().apply {
            setPadding(context.dp(20), context.dp(6), context.dp(8), context.dp(6))
            slot(Symbol(context, Mark.BRAND, StudioColors.orange), width = context.dp(28), height = context.dp(28))
            slot(context.label("LumaFlash", 21, bold = true).apply {
                letterSpacing = -0.025f
                maxLines = 1
                setAutoSizeTextTypeUniformWithConfiguration(13, 21, 1, android.util.TypedValue.COMPLEX_UNIT_SP)
            }, weight = 1f, start = 7)
            slot(updateButton, start = 4)
            slot(brandButton, width = context.dp(48), height = context.dp(48))
        })
        hero.apply {
            background = context.shape(StudioColors.night, 19)
            inset(19, 17)
            slot(context.row().apply {
                slot(context.column().apply {
                    slot(title)
                    slot(subtitle, top = 7)
                }, weight = 1f)
                slot(FlashGlyph(context), start = 8, width = context.dp(64), height = context.dp(74))
            })
            slot(context.row().apply {
                stepLabels.forEachIndexed { index, label ->
                    slot(context.column().apply {
                        slot(segmentBars[index], height = context.dp(3))
                        slot(label, top = 7)
                    }, weight = 1f, start = if (index > 0) 7 else 0)
                }
            }, top = 14)
        }
        key.contentDescription = "设置完整固件的配对 KEY"
        online.setOnClickListener { events.chooseOnline() }
        local.setOnClickListener { events.chooseFile() }
        pack.setOnClickListener { events.choosePack() }
        source.apply {
            setPadding(context.dp(16), context.dp(10), context.dp(16), context.dp(5))
            slot(context.row().apply {
                slot(context.label("固件来源", 17, bold = true), weight = 1f)
                slot(key)
            })
            slot(online, top = 3)
            divider()
            slot(local)
            slot(reference, top = 4)
            slot(libraryButton, top = 4)
            if (hasBundle) {
                divider()
                slot(pack)
            }
        }
        selected.apply {
            slot(name)
            slot(fileDetails, top = 7)
            slot(fileDigest.apply { typeface = Typeface.MONOSPACE }, top = 7)
            slot(context.row().apply {
                slot(more, weight = 1f)
                slot(chooseAgain, weight = 1f, start = 10)
            }, top = 13)
        }
        rehearsalSection.apply {
            slot(context.label("模拟刷写", 17, bold = true))
            slot(context.label("用虚拟设备预览刷写进度。", 13, StudioColors.muted), top = 6)
            slot(rehearse, top = 12)
        }
        manual.apply {
            studioSize(14)
            minimumHeight = context.dp(48)
            setOnCheckedChangeListener { _, checked -> if (!refreshing) events.confirm(checked) }
        }
        verify.apply {
            text = "写入后回读校验"
            studioSize(14)
            isChecked = true
            minimumHeight = context.dp(48)
        }
        connection.apply {
            slot(context.row().apply {
                slot(Symbol(context, Mark.USB, StudioColors.muted), width = context.dp(22), height = context.dp(22))
                slot(connectionLabel, weight = 1f, start = 7)
            })
            slot(usbCaption, top = 8)
            slot(usbAction, top = 12)
            slot(verify, top = 7)
            slot(manual, top = 5)
            slot(review, top = 12)
        }
        progress.max = 1000
        progress.progressTintList = ColorStateList.valueOf(StudioColors.copper)
        stage.accessibilityLiveRegion = ACCESSIBILITY_LIVE_REGION_POLITE
        output.apply {
            slot(stage)
            slot(progress, top = 11, height = context.dp(12))
            slot(stop, top = 12)
        }
        advice.inset(15, 13)
        advice.accessibilityLiveRegion = ACCESSIBILITY_LIVE_REGION_POLITE
        firmwarePage.apply {
            setPadding(context.dp(16), 0, context.dp(16), context.dp(18))
            slot(hero)
            slot(output, top = 13)
            slot(advice, top = 13)
            slot(selected, top = 13)
            slot(source, top = 13)
            slot(connection, top = 13)
            slot(rehearsalSection, top = 13)
            slot(projectButton, top = 16)
            slot(context.label("LumaFlash  $version", 12, StudioColors.muted).apply {
                gravity = Gravity.CENTER
            }, top = 20)
        }
        scroll.isFillViewport = true
        scroll.addView(firmwarePage, MATCH_PARENT, WRAP_CONTENT)
        slot(scroll, weight = 1f, height = 0, width = MATCH_PARENT)
        slot(ScrollView(context).apply {
            addView(practice, MATCH_PARENT, WRAP_CONTENT)
            isFillViewport = true
            visibility = GONE
        }, weight = 1f, height = 0, width = MATCH_PARENT)
        divider()
        slot(context.row().apply {
            setBackgroundColor(StudioColors.paper)
            inset(14, 7)
            slot(tabs[0], weight = 1f)
            slot(tabs[1], weight = 1f, start = 10)
        })
        mode(false)
    }

    private fun navItem(mark: Mark, title: String, click: () -> Unit) = context.row().apply {
        gravity = Gravity.CENTER
        minimumHeight = context.dp(50)
        contentDescription = title
        isFocusable = true
        inset(4, 10)
        slot(Symbol(context, mark, StudioColors.ink), width = context.dp(21), height = context.dp(21))
        slot(context.label(title, 14, bold = true), start = 7)
        setOnClickListener { click() }
    }

    fun mode(practising: Boolean) {
        scroll.shown(!practising)
        (practice.parent as View).shown(practising)
        tabs.forEachIndexed { index, tab ->
            val selected = (index == 1) == practising
            tab.isSelected = selected
            val color = if (selected) StudioColors.copper else StudioColors.muted
            tab.background = context.clickSurface(if (selected) StudioColors.warm else StudioColors.paper, 13)
            (tab.getChildAt(0) as Symbol).tint(color)
            (tab.getChildAt(1) as TextView).setTextColor(color)
        }
    }

    fun top() { scroll.post { scroll.scrollTo(0, 0) } }

    fun referenceAvailable(show: Boolean) { reference.shown(show) }
    fun referenceLoading(loading: Boolean) {
        reference.text = if (loading) "正在核对本机固件目录…" else "按已有固件文件查版本"
    }

    fun catalog(busy: Boolean, total: Int, cached: Boolean, libraryVersion: String? = null) {
        online.titleView.text = when {
            busy -> "正在读取设备清单"
            libraryVersion == "" -> "内置固件库不可用"
            libraryVersion != null -> "离线选择设备"
            total == 0 -> "重新获取设备清单"
            cached -> "从离线清单选择"
            else -> "联网选择设备"
        }
        online.caption.text = when {
            busy -> "仍可直接导入本机文件"
            libraryVersion == "" -> "请重新安装完整应用或导入本机文件"
            libraryVersion != null -> "$total 个硬件版本 · 无需网络或底包"
            total == 0 -> "暂时无法加载，请检查网络或下载地址"
            else -> "$total 个硬件版本 · 按型号、卡口或板型查找"
        }
    }

    private fun expandSources(show: Boolean) {
        expanded = show
        source.shown(show)
        chooseAgain.text = if (show) "收起来源" else "更换固件"
        if (show) scroll.post { scroll.smoothScrollTo(0, selected.top) }
    }

    fun render(
        guide: FlashGuide, flash: FlashSession, permission: Boolean, hasUsb: Boolean, usbMessage: String,
        error: String?, onlineBusy: Boolean, custom: Boolean, result: FlashOutcome?
    ) {
        refreshing = true
        val file = flash.firmware
        val valid = file?.valid == true && (guide.mayRehearse || guide.performing)
        val device = flash.device
        val live = device != null && permission
        val activity = guide.performing || flash.importing
        val index = guide.step.ordinal
        title.text = when {
            guide.dryRun -> "模拟刷写中"
            guide.performing -> "正在写入真机"
            flash.importing -> "正在准备固件"
            result?.rehearsalResult != null -> result.rehearsalResult.title
            result?.complete == true -> "写入已完成"
            result != null && !result.rehearsal -> "核对设备状态"
            !valid -> "准备固件"
            guide.mayReview -> "写入前确认"
            else -> "核对设备"
        }
        subtitle.text = when {
            guide.dryRun -> "当前是演练，未向真机写入。"
            guide.performing -> "请保持供电，不要断开连接。"
            flash.importing -> "读取完成后请确认机身和文件。"
            result != null && !result.rehearsal -> "请先检查设备上的版本，避免重复写入。"
            result?.rehearsal == true -> "要写入真机，请重新检查连接。"
            !valid -> "从目录选择设备，或导入固件。"
            guide.mayReview -> "再次核对设备、版本与文件，写入前会单独确认。"
            else -> "用 OTG 连接设备，检查连接后确认写入。"
        }
        stepLabels.forEachIndexed { i, text ->
            segmentBars[i].background = context.shape(if (i <= index) StudioColors.orange else 0xFF485663.toInt(), 2)
            text.setTextColor(if (i <= index) Color.WHITE else StudioColors.mist)
        }
        output.shown(activity || result != null)
        if (result != null && !activity) stage.text = result.message
        val resultTint = when {
            activity || result == null -> StudioColors.ink
            result.complete -> StudioColors.green
            else -> StudioColors.copper
        }
        stage.setTextColor(resultTint)
        output.background = context.shape(when {
            activity || result == null -> StudioColors.paper
            result.complete -> StudioColors.mint
            else -> StudioColors.warm
        }, 14)
        progress.shown(guide.performing)
        stop.shown(guide.performing)
        stop.available(flash.active?.canStop == true)
        if (!valid || activity) expanded = false
        selected.shown(valid && !guide.performing)
        source.shown(!activity && (!valid || expanded))
        chooseAgain.text = if (expanded) "收起来源" else "更换固件"
        key.text = if (custom) "自定义 KEY" else "默认 KEY · ${Pairing.PUBLIC}"
        online.available(!onlineBusy && guide.allowSource)
        local.available(guide.allowSource)
        reference.available(guide.allowSource)
        pack.available(guide.allowSource)
        key.available(guide.allowSource)
        brandButton.available(guide.allowSource)
        projectButton.available(guide.allowSource)
        tabs.forEach { it.available(guide.allowSource) }
        if (file != null && valid) {
            name.text = file.target?.displayChoiceLabel() ?: file.filename
            fileDetails.text = listOfNotNull(
                flash.firmwarePairing?.label, file.target?.version, file.protocol,
                String.format(Locale.ROOT, "%.2f MiB", file.fileSize / 1048576.0),
                if (file.checksumVerified) "清单已核对" else "请核对文件指纹"
            ).joinToString(" · ")
            fileDigest.text = "SHA-256  " + file.sha256.take(15) + "…" + file.sha256.takeLast(7)
        }
        val safety = guide.safety
        val warning = when {
            activity -> null
            !error.isNullOrBlank() -> error
            file != null && !file.valid -> safety.message
            !valid && safety.message.contains("上次写入") -> safety.message
            valid && live -> safety.message
            else -> null
        }
        advice.shown(warning != null)
        if (warning != null) {
            val severe = safety.conflict || error != null && !error.startsWith("已取消") || file?.valid == false
            val ok = !severe && safety.allowed
            advice.text = warning
            advice.setTextColor(if (severe) StudioColors.danger else if (ok) StudioColors.green else StudioColors.copper)
            advice.background = context.shape(if (severe) StudioColors.blush else if (ok) StudioColors.mint else StudioColors.warm, 12)
        }
        rehearsalSection.shown(guide.mayRehearse)
        connection.shown(!activity)
        connectionLabel.text = if (live) device!!.displayTitle() else "设备连接"
        usbCaption.text = if (!hasUsb) "当前系统不支持 USB Host，仍可导入固件和演练。" else usbMessage
        usbAction.available(guide.allowSource && hasUsb)
        usbAction.text = if (live) "重新检查设备" else "检查设备连接"
        verify.shown(guide.showReadback)
        manual.shown(guide.showManual)
        manual.text = if (flash.hasAlternate) "已核对型号、卡口和升级协议，确认选择此版本"
            else "已核实机身型号、卡口、硬件版本与当前固件一致"
        manual.isChecked = flash.confirmed
        review.shown(valid && live)
        review.available(guide.mayReview)
        review.text = if (safety.conflict) "再次核对型号" else "核对并写入真机"
        refreshing = false
    }
}

/** A hand-drawn hot-shoe flash silhouette, independent of any specific model or firmware screen. */
private class FlashGlyph(context: Context) : View(context) {
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
    override fun onDraw(canvas: Canvas) {
        canvas.save()
        canvas.scale(width / 64f, height / 74f)
        fun rect(x: Int, y: Int, w: Int, h: Int, radius: Int, color: Int) {
            paint.color = color
            canvas.drawRoundRect(x.toFloat(), y.toFloat(), (x + w).toFloat(), (y + h).toFloat(),
                radius.toFloat(), radius.toFloat(), paint)
        }
        val shell = Color.rgb(86, 108, 127)
        val trim = Color.rgb(137, 157, 174)
        val lens = Color.rgb(220, 232, 233)
        rect(24, 60, 16, 7, 1, trim)
        rect(20, 65, 24, 3, 1, shell)
        rect(17, 23, 30, 38, 5, shell)
        rect(17, 34, 30, 3, 0, StudioColors.orange)
        rect(23, 42, 18, 12, 2, StudioColors.night)
        rect(7, 6, 50, 26, 5, trim)
        rect(10, 9, 44, 17, 3, lens)
        repeat(9) { rect(14 + 4 * it, 11, 1, 13, 0, trim) }
        rect(10, 28, 44, 2, 1, shell)
        canvas.restore()
    }
}
