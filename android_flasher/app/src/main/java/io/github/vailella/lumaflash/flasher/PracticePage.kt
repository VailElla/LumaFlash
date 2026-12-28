package io.github.vailella.lumaflash.flasher

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.view.Gravity
import android.view.animation.LinearInterpolator
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.SeekBar
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.widget.SwitchCompat

internal class PracticePage(context: Context) : LinearLayout(context) {
    private var rig = initialRig()
    private val result = context.label("", 14, StudioColors.mist)
    private val level = context.label("", 25, Color.WHITE, true)
    private val transmitter = context.label("", 14, StudioColors.mist)
    private val controls = SeekBar(context)
    private val powerDial = PowerDial(context, { rig.power(it); render() }, ::choosePower)
    private val masterPower = PowerKey(context, "主控") { rig.switchMaster(); render() }
    private val masterTest = context.pilot("模拟试闪", ::shoot)
    private val hint = context.label("转动调节，按 OK 选功率", 13, StudioColors.mist)
    private val lamps = context.column()
    private val tiles = mutableListOf<LampControl>()
    private val add = context.action("添加灯具") { rig.add(); render() }
    private val align = context.action("全部跟随主控", StudioColors.warm, StudioColors.copper) {
        rig.align()
        render()
    }
    private val modeLink = SwitchCompat(context).apply {
        minimumHeight = context.dp(48)
        text = "模式联动"
        inset(0, 10)
        setTextColor(StudioColors.ink)
        setOnClickListener { rig.link(isChecked); render() }
    }
    private val mode = ModePicker(context, rig.state.radioMode) { rig.select(it); render() }
    private val idPicker = AddressPicker(context, "无线 ID", rig.state.radioId, 0..99) {
        rig.id(it)
        render()
    }
    private val channel = AddressPicker(context, "主控频道", rig.state.sender) {
        rig.channel(true, it)
        render()
    }
    private val groups = GroupPicker(context, "主控发射组", rig.state.group) { rig.choose(it); render() }

    private fun initialRig() = PracticeRig().apply { add() }

    init {
        orientation = VERTICAL
        inset(16, 0)
        result.accessibilityLiveRegion = ACCESSIBILITY_LIVE_REGION_POLITE
        slot(context.column().apply {
            background = context.shape(StudioColors.night, 19)
            inset(17, 14)
            slot(context.row().apply {
                slot(context.label("模拟引闪", 21, Color.WHITE, true), weight = 1f)
                slot(masterTest, width = context.dp(48), height = context.dp(48))
                slot(masterPower, start = 8, width = context.dp(48), height = context.dp(48))
            })
            slot(context.row().apply {
                slot(context.column().apply {
                    slot(transmitter)
                    slot(level, top = 4)
                    slot(hint, top = 5)
                }, weight = 1f)
                slot(powerDial, start = 6, width = context.dp(98), height = context.dp(98))
            }, top = 8)
            slot(result, top = 5)
        })
        slot(context.row().apply {
            slot(context.label("接收灯具", 17, bold = true), weight = 1f)
            slot(add, start = 6)
        }, top = 8)
        slot(lamps)
        slot(align, top = 8)
        controls.max = 7
        controls.contentDescription = "手动功率"
        controls.setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(view: SeekBar, progress: Int, fromUser: Boolean) {
                if (fromUser) { rig.power(progress); render() }
            }
            override fun onStartTrackingTouch(view: SeekBar) = Unit
            override fun onStopTrackingTouch(view: SeekBar) = Unit
        })
        slot(context.panel().apply {
            slot(groups)
            slot(controls, top = 3, height = context.dp(44))
            slot(context.row().apply {
                slot(context.label("1/128", 12, StudioColors.muted), weight = 1f)
                slot(context.label("1/1", 12, StudioColors.muted))
            })
            slot(channel, top = 8)
            slot(idPicker, top = 8)
            slot(modeLink, top = 8)
            slot(mode)
        }, top = 12)
        slot(context.action("重置练习") {
            rig = initialRig()
            render()
        }, top = 12)
        slot(context.label("轻点灯具可设置频道、ID、接收组和无线模式。练习不操作真机。", 13, StudioColors.muted).apply {
            gravity = Gravity.CENTER
            inset(0, 14)
        })
        render()
    }

    private fun choosePower() {
        if (!rig.masterOn) return
        AlertDialog.Builder(context).setTitle("${rig.state.group} 组 · 手动功率")
            .setSingleChoiceItems(Array(8) { Practice(power = it).level }, rig.state.power) { dialog, i ->
                rig.power(i)
                dialog.dismiss()
                render()
            }.setNegativeButton("取消", null).show()
    }

    private fun testLamp(index: Int) {
        if (!rig.testLamp(index)) return
        render("灯 ${index + 1} · 本机试闪")
        tiles[index].light()
    }

    private fun shoot() {
        if (!rig.masterOn) return
        val message = rig.fire()
        render(message)
        for ((i, lamp) in rig.lamps.withIndex()) {
            if (lamp.response == PracticeRig.Response.FLASH) tiles[i].light()
        }
    }

    private fun configure(index: Int) {
        val lamp = rig.lamps[index]
        val receiver = AddressPicker(context, "灯具频道", lamp.channel) {}
        val receiverId = AddressPicker(context, "无线 ID", lamp.id, 0..99) {}
        val receiverMode = ModePicker(context, lamp.mode) {}
        val group = GroupPicker(context, "接收组", lamp.group) {}
        val settings = context.column().apply {
            inset(18, 10)
            slot(group)
            slot(receiver, top = 12)
            slot(receiverId, top = 12)
            slot(receiverMode, top = 12)
            slot(context.action("跟随主控") {
                receiver.show(rig.state.sender)
                group.show(rig.state.group)
            }, top = 12)
        }
        val dialog = AlertDialog.Builder(context).setTitle("灯 ${index + 1} · 接收设置")
            .setView(ScrollView(context).apply { addView(settings) })
            .setNegativeButton("取消", null)
            .setPositiveButton("应用") { _, _ ->
                rig.configure(index, receiver.value, group.value, receiverId.value, receiverMode.value)
                render()
            }
        if (rig.lamps.size > 1) dialog.setNeutralButton("移除灯具") { _, _ ->
            rig.remove(index)
            render()
        }
        dialog.show()
    }

    private fun render(message: String? = null) {
        val state = rig.state
        level.text = if (rig.masterOn) state.level else "已关机"
        hint.text = if (rig.masterOn) "转动调节，按 OK 选功率" else "长按电源键开机"
        masterPower.reflect(rig.masterOn)
        masterTest.available(rig.masterOn)
        powerDial.available(rig.masterOn)
        controls.available(rig.masterOn)
        transmitter.text = "主控 · CH ${state.sender} · ${state.group} 组\n${radioLabel(state.radioId, state.radioMode)}"
        controls.progress = state.power
        powerDial.power = state.power
        channel.show(state.sender, rig.masterOn)
        idPicker.show(state.radioId, rig.masterOn)
        modeLink.isChecked = rig.modeLink
        modeLink.available(rig.masterOn)
        mode.show(state.radioMode, rig.masterOn)
        groups.show(state.group, rig.masterOn)
        add.shown(rig.canAdd)
        val canAlign = rig.lamps.any { it.on && (it.channel != state.sender || it.group != state.group) }
        align.shown(rig.masterOn && canAlign)
        result.text = message ?: when {
            !rig.masterOn -> "灯具仍可单独试闪。"
            rig.lamps.none { it.on } -> "请先打开接收灯具。"
            else -> "按闪电键试闪"
        }
        result.setTextColor(StudioColors.mist)
        if (tiles.size != rig.lamps.size) {
            lamps.removeAllViews()
            tiles.clear()
            for (i in rig.lamps.indices step 2) {
                lamps.slot(context.row().apply {
                    for (j in i..minOf(i + 1, rig.lamps.lastIndex)) {
                        val tile = LampControl(context, j + 1, { configure(j) }, { testLamp(j) }) {
                            rig.switchLamp(j)
                            render()
                        }
                        slot(tile, weight = 1f, start = if (j > i) 8 else 0)
                        tiles += tile
                    }
                }, top = 6)
            }
        }
        for ((i, lamp) in rig.lamps.withIndex()) tiles[i].bind(i, lamp)
    }
}

private fun idLabel(id: Int) = if (id == 0) "OFF" else id.toString().padStart(2, '0')
private fun radioLabel(id: Int, mode: PracticeMode) = "ID ${idLabel(id)} · $mode"

private class AddressPicker(
    context: Context,
    private val title: String,
    current: Int,
    private val range: IntRange = 1..32,
    private val change: (Int) -> Unit
) : LinearLayout(context) {
    var value = current
        private set
    private val minus = context.action("−") { update(value - 1) }
    private val plus = context.action("+") { update(value + 1) }
    private fun label(value: Int) = if (range.first == 0) idLabel(value) else "CH $value"
    private val number = context.action("", StudioColors.paper) {
        AlertDialog.Builder(context).setTitle(title)
            .setSingleChoiceItems(range.map(::label).toTypedArray(), value - range.first) { dialog, index ->
                update(index + range.first)
                dialog.dismiss()
            }.setNegativeButton("取消", null).show()
    }

    init {
        orientation = HORIZONTAL
        gravity = Gravity.CENTER_VERTICAL
        isBaselineAligned = false
        minus.contentDescription = "降低$title"
        plus.contentDescription = "提高$title"
        number.inset(3, 8)
        slot(context.label(title, 14), weight = 1f)
        slot(minus, width = context.dp(48))
        slot(number, width = context.dp(78))
        slot(plus, width = context.dp(48))
        show(current)
    }

    private fun update(next: Int) {
        show(next.coerceIn(range))
        change(value)
    }

    fun show(channel: Int, enabled: Boolean = true) {
        value = channel
        number.text = label(channel)
        number.contentDescription = "$title ${number.text}"
        minus.available(enabled && channel > range.first)
        number.available(enabled)
        plus.available(enabled && channel < range.last)
    }
}

private class ModePicker(context: Context, current: PracticeMode, change: (PracticeMode) -> Unit) :
    LinearLayout(context) {
    var value = current
        private set
    private val buttons = PracticeMode.entries.map { mode ->
        context.action(mode.name) { show(mode); change(mode) }.apply {
            contentDescription = "无线模式 $mode"
            inset(3, 8)
        }
    }

    init {
        orientation = HORIZONTAL
        buttons.forEachIndexed { i, button -> slot(button, weight = 1f, start = if (i == 0) 0 else 5) }
        show(current)
    }

    fun show(mode: PracticeMode, enabled: Boolean = true) {
        value = mode
        buttons.forEachIndexed { i, button ->
            val selected = i == mode.ordinal
            button.available(enabled)
            button.isSelected = selected
            button.background = context.clickSurface(if (selected) StudioColors.night else StudioColors.soft)
            button.setTextColor(if (selected) Color.WHITE else StudioColors.ink)
        }
    }
}

private class GroupPicker(context: Context, title: String, current: Char, change: (Char) -> Unit) :
    LinearLayout(context) {
    var value = current
        private set
    private val buttons = mutableListOf<Button>()
    private val more = context.action("F 和数字组") {
        val choices = PRACTICE_GROUPS.drop(5)
        AlertDialog.Builder(context)
            .setTitle(title)
            .setSingleChoiceItems(choices.map { "$it 组" }.toTypedArray(), choices.indexOf(value)) { dialog, index ->
                val group = choices[index]
                show(group)
                change(group)
                dialog.dismiss()
            }
            .setNegativeButton("取消", null)
            .show()
    }

    init {
        orientation = VERTICAL
        slot(context.row().apply {
            slot(context.label(title, 16, bold = true), weight = 1f)
            slot(more, start = 6)
        })
        slot(context.row().apply {
            for (group in 'A'..'E') {
                val button = context.action(group.toString()) { show(group); change(group) }
                button.contentDescription = "$group 组"
                button.inset(3, 8)
                buttons += button
                slot(button, weight = 1f, start = if (group == 'A') 0 else 5)
            }
        }, top = 9)
        show(current)
    }

    fun show(group: Char, enabled: Boolean = true) {
        value = group
        more.available(enabled)
        val extended = group !in 'A'..'E'
        more.text = if (extended) "已选 $group 组" else "F 和数字组"
        more.isSelected = extended
        more.background = context.clickSurface(if (extended) StudioColors.night else StudioColors.soft)
        more.setTextColor(if (extended) Color.WHITE else StudioColors.ink)
        buttons.forEachIndexed { i, button ->
            val selected = 'A' + i == group
            button.available(enabled)
            button.isSelected = selected
            button.background = context.clickSurface(if (selected) StudioColors.night else StudioColors.soft)
            button.setTextColor(if (selected) Color.WHITE else StudioColors.ink)
        }
    }
}

private class LampControl(
    context: Context, number: Int, configure: () -> Unit, test: () -> Unit, switch: () -> Unit
) : LinearLayout(context) {
    private val pilot = context.pilot("灯 $number · 本机试闪", test)
    private val power = PowerKey(context, "灯 $number", switch)
    private val name = context.label("", 14, bold = true)
    private val status = context.label("", 14, StudioColors.muted)
    private val radio = context.label("", 14, StudioColors.ink)
    private var channelText = ""
    private var responseText = ""
    private val symbol = Symbol(context, Mark.FLASH, StudioColors.muted)
    private val burst = context.shape(0xFFFFC64A.toInt(), 14, StudioColors.orange).apply { alpha = 0 }
    private val animation = ValueAnimator.ofInt(0, 255, 228, 150, 60, 0).apply {
        duration = 560
        interpolator = LinearInterpolator()
        addUpdateListener {
            burst.alpha = it.animatedValue as Int
            invalidate()
        }
    }

    init {
        orientation = VERTICAL
        inset(12)
        slot(context.row().apply {
            slot(symbol, width = context.dp(20), height = context.dp(20))
            slot(name, weight = 1f, start = 4)
            slot(Symbol(context, Mark.NEXT, StudioColors.muted), width = context.dp(16), height = context.dp(16))
        })
        slot(radio, top = 6)
        slot(status, top = 4)
        slot(context.row().apply {
            slot(pilot, weight = 1f, height = context.dp(48))
            slot(power, weight = 1f, height = context.dp(48), start = 8)
        }, top = 8)
        setOnClickListener { configure() }
    }

    override fun dispatchDraw(canvas: Canvas) {
        // Flash the housing under the legends and controls so the group,
        // channel and result stay legible at the peak of the pulse.
        if (burst.alpha > 0) {
            burst.setBounds(0, 0, width, height)
            burst.draw(canvas)
        }
        super.dispatchDraw(canvas)
    }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        // Keep the full group label and the settings affordance on narrow / large-text screens.
        val room = MeasureSpec.getSize(widthMeasureSpec) - paddingLeft - paddingRight
        symbol.shown(name.paint.measureText(name.text.toString()) <= room - context.dp(40))
        // Reserve a whole line for the response on both cards if a long result
        // would wrap. This also keeps the two sets of physical controls aligned.
        val separator = if (status.paint.measureText("CH 32 · 频道不同") <= room) " · " else "\n"
        val line = channelText + separator + responseText
        if (status.text != line) status.text = line
        super.onMeasure(widthMeasureSpec, heightMeasureSpec)
    }

    fun bind(index: Int, lamp: PracticeRig.Lamp) {
        animation.cancel()
        burst.alpha = 0
        val lit = lamp.response == PracticeRig.Response.FLASH
        val response = if (lamp.on) lamp.response else PracticeRig.Response.OFF
        radio.text = radioLabel(lamp.id, lamp.mode)
        val tone = when (response) {
            PracticeRig.Response.FLASH -> StudioColors.copper
            PracticeRig.Response.WAITING, PracticeRig.Response.OFF -> StudioColors.muted
            else -> StudioColors.danger
        }
        channelText = "CH ${lamp.channel}"
        responseText = response.label
        name.text = "灯${index + 1} · ${lamp.group}组"
        pilot.available(lamp.on)
        power.reflect(lamp.on)
        isClickable = lamp.on
        requestLayout()
        status.setTextColor(tone)
        symbol.tint(tone)
        background = context.clickSurface(if (lit) StudioColors.warm else StudioColors.paper, 14,
            if (lit) StudioColors.orange else StudioColors.line)
        contentDescription = "${name.text}，$channelText，${radio.text}，$responseText，接收设置"
    }

    fun light() {
        if (ValueAnimator.areAnimatorsEnabled()) animation.start()
    }

    override fun onDetachedFromWindow() {
        animation.cancel()
        super.onDetachedFromWindow()
    }
}
