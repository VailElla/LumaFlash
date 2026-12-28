package io.github.vailella.lumaflash.flasher

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.OpenableColumns
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.widget.AbsListView
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ListView
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.Switch
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.widget.doAfterTextChanged
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.UUID
import java.util.concurrent.Executors

internal fun FlashSession.invalidatePairing(): Boolean {
    if (firmware == null || importing || active != null) return false
    beginImport() // Clears the previous confirmation and invalidates any open write review.
    finishImport(null)
    return true
}

/**
 * LumaFlash 刷写器（Android USB-C OTG G1 / G2 / G3 三代合一防变砖刷固件工具）。
 */
class MainActivity : AppCompatActivity() {

    companion object {
        private const val CHANGE_PACK = "LumaFlash-2026.12.28.1.zip"
        private const val PENDING_FLASH = "pendingFlash"
        private const val EXTRA_SCAN = "usbScanId"
        private const val COLOR_BG = 0xFF0B1018.toInt()
        private const val COLOR_CARD = 0xFF131B27.toInt()
        private const val COLOR_BORDER = 0xFF233044.toInt()
        private const val COLOR_TEXT = 0xFFE6EEF8.toInt()
        private const val COLOR_SUB = 0xFF94A3B8.toInt()
        private const val COLOR_ACCENT = 0xFF38BDF8.toInt()
        private const val COLOR_OK = 0xFF34D399.toInt()
        private const val COLOR_WARN = 0xFFFBBF24.toInt()
        private const val COLOR_BAD = 0xFFF87171.toInt()
    }

    private val usbManager by lazy { getSystemService(Context.USB_SERVICE) as? UsbManager }
    private val hasUsbHost by lazy {
        usbManager != null && packageManager.hasSystemFeature(android.content.pm.PackageManager.FEATURE_USB_HOST)
    }
    private val worker = Executors.newSingleThreadExecutor()
    private val recoveryPrefs by lazy { getSharedPreferences("otg", MODE_PRIVATE) }
    private val session by lazy {
        FlashSession(InterruptedFlash.decode(recoveryPrefs.getString(PENDING_FLASH, null))) { marker ->
            // A null value removes the entry. Both transitions must complete on the worker thread.
            recoveryPrefs.edit().putString(PENDING_FLASH, marker?.encode()).commit()
        }
    }
    private val usbPermissionAction by lazy { "$packageName.USB_PERMISSION.${UUID.randomUUID()}" }
    private var pendingArchive: FirmwareArchive? = null
    private var pendingInput: LocalInputRequired? = null
    private var memberDialog: AlertDialog? = null
    private var usbMessage = "用可传输数据的线连接手机和设备，按设备说明进入升级模式。"
    private var importError: String? = null

    // UI refs
    private lateinit var tvUsbBadge: TextView
    private lateinit var tvUsbDetail: TextView
    private lateinit var btnScanUsb: Button
    private lateinit var tvFwBadge: TextView
    private lateinit var tvFwDetail: TextView
    private lateinit var btnPickFw: Button
    private lateinit var tvSafetyBanner: TextView
    private lateinit var cbManualConfirm: CheckBox
    private lateinit var swVerify: Switch
    private lateinit var swDryRun: Switch
    private lateinit var pbProgress: ProgressBar
    private lateinit var tvStage: TextView
    private lateinit var btnFlash: Button
    private lateinit var btnCancel: Button
    private lateinit var tvLog: TextView
    private lateinit var svLog: ScrollView
    private lateinit var practiceTab: Button
    private lateinit var appUpdates: AppUpdateControl
    private lateinit var firmwareTab: Button
    private lateinit var practice: PracticePage
    private lateinit var chooser: LinearLayout
    private lateinit var offlineButton: Button
    private var showingPractice = false

    private val timeFmt = SimpleDateFormat("HH:mm:ss", Locale.US)

    private val pickFirmwareLauncher = registerForActivityResult(
        object : ActivityResultContracts.OpenDocument() {
            override fun createIntent(context: Context, input: Array<String>): Intent =
                super.createIntent(context, input).putExtra(Intent.EXTRA_LOCAL_ONLY, true)
        }
    ) { uri: Uri? ->
        if (uri != null) loadFirmwareFromUri(uri)
    }

    private val pickBaseLauncher = registerForActivityResult(
        object : ActivityResultContracts.OpenDocument() {
            override fun createIntent(context: Context, input: Array<String>): Intent =
                super.createIntent(context, input).putExtra(Intent.EXTRA_LOCAL_ONLY, true)
        }
    ) { uri: Uri? ->
        val request = pendingInput ?: return@registerForActivityResult
        pendingInput = null
        if (uri == null) {
            finishImport(null, "已取消选择输入文件。")
        } else {
            tvStage.text = "正在本机合成并核对固件…"
            worker.execute {
                try {
                    val stream = requireNotNull(contentResolver.openInputStream(uri)) { "无法打开输入文件" }
                    val base = stream.use { it.readFirmwareBytes(request.spec.baseSize) }
                    val result = online.complete(request, base)
                    onUi { finishImport(result) }
                } catch (e: Exception) {
                    onUi { finishImport(null, importFailure(e)) }
                }
            }
        }
    }

    private val usbReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            when (intent.action) {
                usbPermissionAction -> {
                    val ticket = session.scan ?: return
                    if (intent.getIntExtra(EXTRA_SCAN, -1) != ticket.id) return
                    // An immutable PendingIntent carries our ticket only. Verify the actual grant.
                    val live = connectedDevices().singleOrNull()
                    if (live?.identity != ticket.candidate.identity || !permitted(live)) {
                        session.resolve(ticket, null, null, false)
                        usbMessage = "未获得 USB 访问权限或设备已更换。请重新扫描并授权。"
                        appendLog(usbMessage)
                        refreshUiState()
                    } else {
                        inspectDevice(ticket)
                    }
                }
                UsbManager.ACTION_USB_DEVICE_ATTACHED -> scanUsbDevices(requestPermissionIfMissing = true)
                UsbManager.ACTION_USB_DEVICE_DETACHED -> {
                    val identity = getParcelableUsbDevice(intent)?.identity
                    val expected = session.device ?: session.scan?.candidate
                    if (expected == null) {
                        if (session.active == null) scanUsbDevices(requestPermissionIfMissing = false)
                        return
                    }
                    if (identity == null && connectedDevices().any { it.identity == expected.identity }) return
                    if (!session.detach(identity ?: expected.identity)) return
                    usbMessage = "USB 已断开。请让原设备重新进入升级模式，接回 OTG 并重新授权。"
                    if (session.active?.detached == true) tvStage.text = "连接中断，已停止刷写"
                    appendLog("USB OTG 设备已断开")
                    refreshUiState()
                }
            }
        }
    }

    @Suppress("DEPRECATION")
    private fun getParcelableUsbDevice(intent: Intent): UsbDevice? =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            intent.getParcelableExtra(UsbManager.EXTRA_DEVICE, UsbDevice::class.java)
        } else {
            intent.getParcelableExtra(UsbManager.EXTRA_DEVICE)
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(buildContentView())

        val filter = IntentFilter().apply {
            addAction(usbPermissionAction)
            addAction(UsbManager.ACTION_USB_DEVICE_ATTACHED)
            addAction(UsbManager.ACTION_USB_DEVICE_DETACHED)
        }
        ContextCompat.registerReceiver(this, usbReceiver, filter, ContextCompat.RECEIVER_NOT_EXPORTED)
        appendLog("LumaFlash 刷写器 ${BuildConfig.VERSION_NAME} 已就绪 · 支持 G1、G2、G3")
        if (intent.action == UsbManager.ACTION_USB_DEVICE_ATTACHED) scanUsbDevices(requestPermissionIfMissing = true)
        refreshCatalog()
        appUpdates.start()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (intent.action == UsbManager.ACTION_USB_DEVICE_ATTACHED) scanUsbDevices(requestPermissionIfMissing = true)
    }

    override fun onDestroy() {
        appUpdates.stop()
        unregisterReceiver(usbReceiver)
        session.active?.stop()
        session.scan?.obsolete = true
        memberDialog?.dismiss()
        memberDialog = null
        pendingArchive?.close()
        pendingArchive = null
        pendingInput = null
        network.shutdownNow()
        worker.shutdown()
        super.onDestroy()
    }

    private fun onUi(block: () -> Unit) = runOnUiThread {
        if (!isDestroyed && !isFinishing) block()
    }

    private fun dp(v: Int): Int =
        TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v.toFloat(), resources.displayMetrics).toInt()

    private fun makeCardBg(strokeColor: Int = COLOR_BORDER, fillColor: Int = COLOR_CARD, radiusDp: Int = 14): GradientDrawable =
        GradientDrawable().apply {
            setColor(fillColor)
            setStroke(dp(1), strokeColor)
            cornerRadius = dp(radiusDp).toFloat()
        }

    private fun makePill(text: String, bgColor: Int, textColor: Int = COLOR_TEXT): TextView =
        TextView(this).apply {
            this.text = text
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
            setTypeface(Typeface.DEFAULT_BOLD)
            setTextColor(textColor)
            setPadding(dp(10), dp(4), dp(10), dp(4))
            background = GradientDrawable().apply {
                setColor(bgColor)
                cornerRadius = dp(99).toFloat()
            }
        }

    private fun makeButton(label: String, bgColor: Int, textColor: Int = COLOR_BG): Button =
        Button(this).apply {
            text = label
            isAllCaps = false
            setTextColor(textColor)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 14f)
            setTypeface(Typeface.DEFAULT_BOLD)
            background = GradientDrawable().apply {
                setColor(bgColor)
                cornerRadius = dp(10).toFloat()
            }
            setPadding(dp(14), dp(10), dp(14), dp(10))
        }

    private fun makeCard(title: String, badge: TextView? = null): LinearLayout {
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = makeCardBg()
            setPadding(dp(14), dp(12), dp(14), dp(14))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = dp(12) }
        }
        val hdr = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = dp(8) }
        }
        val tvTitle = TextView(this).apply {
            text = title
            setTextColor(COLOR_TEXT)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 15f)
            setTypeface(Typeface.DEFAULT_BOLD)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        hdr.addView(tvTitle)
        if (badge != null) hdr.addView(badge)
        card.addView(hdr)
        return card
    }

    private fun buildContentView(): View {
        val outer = ScrollView(this).apply {
            setBackgroundColor(COLOR_BG)
            isFillViewport = true
        }
        val page = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(14), dp(16), dp(14), dp(24))
        }
        outer.addView(page)

        // Header
        val header = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
        header.addView(TextView(this).apply {
            text = "LumaFlash"
            setTextColor(COLOR_TEXT)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 21f)
            setTypeface(Typeface.DEFAULT_BOLD)
        }, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        val updateButton = makeButton("应用更新", COLOR_CARD, COLOR_ACCENT)
        header.addView(updateButton)
        appUpdates = AppUpdateControl(this, updateButton) {
            session.active != null || session.importing || session.scan != null
        }
        page.addView(header)
        val tabs = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(0, dp(12), 0, dp(14))
        }
        firmwareTab = makeButton("刷写固件", COLOR_OK)
        practiceTab = makeButton("模拟引闪", COLOR_CARD, COLOR_TEXT)
        tabs.addView(firmwareTab, LinearLayout.LayoutParams(0, dp(48), 1f).apply { marginEnd = dp(5) })
        tabs.addView(practiceTab, LinearLayout.LayoutParams(0, dp(48), 1f).apply { marginStart = dp(5) })
        page.addView(tabs)
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        chooser = root
        page.addView(root)
        practice = PracticePage(this)
        page.addView(practice)
        firmwareTab.setOnClickListener { showPractice(false) }
        practiceTab.setOnClickListener { showPractice(true) }

        // Card 1: USB OTG 设备
        tvUsbBadge = makePill("未连接", 0xFF334155.toInt(), COLOR_TEXT)
        val usbCard = makeCard("2. 连接设备", tvUsbBadge)
        tvUsbDetail = TextView(this).apply {
            text = usbMessage
            setTextColor(COLOR_SUB)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
            setPadding(0, 0, 0, dp(10))
        }
        usbCard.addView(tvUsbDetail)
        btnScanUsb = makeButton("检查设备连接", 0xFF1E293B.toInt(), COLOR_ACCENT).apply {
            setOnClickListener { scanUsbDevices(requestPermissionIfMissing = true) }
        }
        usbCard.addView(btnScanUsb)

        // Card 2: 固件文件
        tvFwBadge = makePill("未选择", 0xFF334155.toInt(), COLOR_TEXT)
        val fwCard = makeCard("1. 选择设备和固件", tvFwBadge)
        tvFwDetail = TextView(this).apply {
            text = "按机身型号、卡口和版本标记选择。"
            setTextColor(COLOR_SUB)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
            setTextIsSelectable(true)
            setPadding(0, 0, 0, dp(10))
        }
        onlineButton = makeButton("正在获取固件清单…", COLOR_ACCENT).apply {
            setOnClickListener { chooseOnline() }
        }
        pairingPreset = android.widget.Spinner(this).apply {
            adapter = ArrayAdapter(this@MainActivity, android.R.layout.simple_spinner_dropdown_item,
                listOf("联网下载 · 默认配置", "联网下载 · 自定义 KEY"))
        }
        customKey = EditText(this).apply {
            hint = "4 位十六进制配对 KEY"
            inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD
            isSaveEnabled = false
            visibility = View.GONE
        }
        customKey.doAfterTextChanged { pairingChanged() }
        pairingPreset.onItemSelectedListener = object : android.widget.AdapterView.OnItemSelectedListener {
            override fun onNothingSelected(parent: android.widget.AdapterView<*>?) = Unit
            override fun onItemSelected(parent: android.widget.AdapterView<*>?, view: View?, position: Int, id: Long) {
                val visibility = if (position == 1) View.VISIBLE else View.GONE
                if (customKey.visibility != visibility) pairingChanged()
                customKey.visibility = visibility
                if (position != 1) customKey.text.clear()
            }
        }
        fwCard.addView(pairingPreset)
        fwCard.addView(customKey)
        fwCard.addView(onlineButton)
        sourceButton = makeButton("更换下载地址", COLOR_CARD, COLOR_ACCENT).apply {
            setOnClickListener {
                val field = EditText(this@MainActivity).apply { setText(source()); selectAll() }
                AlertDialog.Builder(this@MainActivity).setTitle("HTTPS 清单地址（留空恢复默认）")
                    .setView(field).setNegativeButton("取消", null)
                    .setPositiveButton("保存并刷新") { _, _ ->
                        getPreferences(MODE_PRIVATE).edit()
                            .putString("source", field.text.toString().trim().ifEmpty { DEFAULT_SOURCE }).apply()
                        refreshCatalog()
                    }.show()
            }
        }
        offlineButton = makeButton("用随附更新包制作", 0xFF1E293B.toInt(), COLOR_OK).apply {
            visibility = if (assets.list("")?.contains(CHANGE_PACK) == true) View.VISIBLE else View.GONE
            setOnClickListener { loadBundledArchive() }
        }
        fun addChoice(button: Button) {
            fwCard.addView(button, LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { topMargin = dp(8) })
        }
        addChoice(offlineButton)
        btnPickFw = makeButton("选择手机里的固件或压缩包", 0xFF1E293B.toInt(), COLOR_ACCENT).apply {
            setOnClickListener {
                try {
                    pickFirmwareLauncher.launch(arrayOf("*/*"))
                } catch (_: android.content.ActivityNotFoundException) {
                    appendLog("无法打开系统文件选择器，请检查系统文档应用。")
                }
            }
        }
        addChoice(btnPickFw)
        fwCard.addView(tvFwDetail.apply { setPadding(0, dp(10), 0, 0) })
        root.addView(fwCard)
        root.addView(usbCard)

        // Card 3: 防变砖联锁 & 刷写控制
        val flashCard = makeCard("3. 核对目标并刷写")
        tvSafetyBanner = TextView(this).apply {
            text = "等待连接 USB 设备并选择固件..."
            setTextColor(COLOR_SUB)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
            setPadding(dp(10), dp(8), dp(10), dp(8))
            background = makeCardBg(COLOR_BORDER, 0xFF0F172A.toInt(), 10)
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = dp(10) }
        }
        flashCard.addView(tvSafetyBanner)

        cbManualConfirm = CheckBox(this).apply {
            setTextColor(COLOR_WARN)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
            visibility = View.GONE
            setOnCheckedChangeListener { _, checked ->
                if (session.confirmed != checked) {
                    session.confirm(checked)
                    refreshUiState()
                }
            }
        }
        flashCard.addView(cbManualConfirm)

        val optsRow = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { topMargin = dp(4); bottomMargin = dp(10) }
        }
        swVerify = Switch(this).apply {
            text = "写入后再次读取并核对"
            minHeight = dp(44)
            isChecked = true
            setTextColor(COLOR_TEXT)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
        }
        swDryRun = Switch(this).apply {
            text = "模拟刷写（只演示进度，不写入真机）"
            minHeight = dp(44)
            isChecked = false
            setTextColor(COLOR_SUB)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
            setOnCheckedChangeListener { _, dryRun ->
                session.confirm(false)
                if (dryRun) {
                    session.beginScan(emptyList())
                    usbMessage = "模拟刷写不会访问真机。"
                    refreshUiState()
                } else {
                    usbMessage = "请连接设备并点「检查设备连接」。"
                    refreshUiState()
                }
            }
        }
        optsRow.addView(swVerify)
        optsRow.addView(swDryRun)
        flashCard.addView(optsRow)

        tvStage = TextView(this).apply {
            text = "待命"
            setTextColor(COLOR_SUB)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12.5f)
            setPadding(0, 0, 0, dp(4))
        }
        flashCard.addView(tvStage)

        pbProgress = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 1000
            progress = 0
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                dp(10)
            ).apply { bottomMargin = dp(12) }
        }
        flashCard.addView(pbProgress)

        val btnRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
        }
        btnFlash = makeButton("开始刷入固件", COLOR_OK, COLOR_BG).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                marginEnd = dp(8)
            }
            setOnClickListener { if (swDryRun.isChecked) startFlashing() else confirmWrite() }
        }
        btnCancel = makeButton("中止", 0xFF3F1D24.toInt(), COLOR_BAD).apply {
            isEnabled = false
            setOnClickListener {
                if (session.active?.stop() == true) {
                    appendLog("已请求中止，正在等待当前传输结束…")
                    refreshUiState()
                }
            }
        }
        btnRow.addView(btnFlash)
        btnRow.addView(btnCancel)
        flashCard.addView(btnRow)
        root.addView(flashCard)

        // Card 4: 实时刷写日志
        val logCard = makeCard("详细信息")
        logCard.visibility = View.GONE
        logCard.addView(sourceButton)
        svLog = ScrollView(this).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                dp(190)
            )
            background = makeCardBg(COLOR_BORDER, 0xFF070B12.toInt(), 8)
            setPadding(dp(8), dp(6), dp(8), dp(6))
        }
        tvLog = TextView(this).apply {
            setTextColor(0xFFCBD5E1.toInt())
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 11.5f)
            typeface = Typeface.MONOSPACE
            setTextIsSelectable(true)
        }
        svLog.addView(tvLog)
        logCard.addView(svLog)
        root.addView(makeButton("显示详细信息", COLOR_BG, COLOR_SUB).apply {
            setOnClickListener {
                val open = logCard.visibility != View.VISIBLE
                logCard.visibility = if (open) View.VISIBLE else View.GONE
                text = if (open) "收起详细信息" else "显示详细信息"
            }
        })
        root.addView(logCard)

        refreshUiState()
        return outer
    }

    private fun showPractice(show: Boolean) {
        if (show == showingPractice || session.active != null || session.importing) return
        if (show) {
            session.beginScan(emptyList())
            usbMessage = "返回刷写时，请重新检查设备连接。"
        }
        showingPractice = show
        practice.visibility = if (show) View.VISIBLE else View.GONE
        chooser.visibility = if (show) View.GONE else View.VISIBLE
        for ((tab, active) in listOf(firmwareTab to !show, practiceTab to show)) {
            tab.isSelected = active
            (tab.background as GradientDrawable).setColor(if (active) COLOR_OK else COLOR_CARD)
            tab.setTextColor(if (active) COLOR_BG else COLOR_TEXT)
        }
        refreshUiState()
    }

    private fun confirmWrite() {
        val file = session.firmware ?: return
        val device = session.device ?: return
        if (showingPractice || swDryRun.isChecked || reportedMismatch()) return
        val review = session.reviewWrite(permitted(device)) ?: return
        val dialog = AlertDialog.Builder(this)
            .setTitle(review.title)
            .setMessage(review.message)
            .setNegativeButton("取消", null)
            .setPositiveButton(review.action) { _, _ ->
                if (session.device !== device || session.firmware !== file || swDryRun.isChecked ||
                    showingPractice || session.reviewWrite(permitted(device)) != review) {
                    tvStage.text = "设备或固件已经变化，请重新核对。"
                    refreshUiState()
                } else {
                    startFlashing()
                }
            }.create()
        if (review.conflict) {
            dialog.setOnShowListener {
                dialog.getButton(AlertDialog.BUTTON_NEGATIVE).requestFocus()
                dialog.getButton(AlertDialog.BUTTON_POSITIVE).setTextColor(COLOR_BAD)
            }
        }
        dialog.show()
    }

    private fun loadBundledArchive() {
        if (session.active != null || session.importing) return
        session.beginImport()
        importError = null
        pbProgress.progress = 0
        refreshUiState()
        worker.execute {
            try {
                val archive = assets.open(CHANGE_PACK).use { FirmwareArchive.open(it, cacheDir) }
                runOnUiThread {
                    if (isDestroyed || isFinishing) archive.close() else chooseMember(archive)
                }
            } catch (e: Exception) {
                onUi { finishImport(null, importFailure(e)) }
            }
        }
    }

    private fun appendLog(msg: String) = onUi {
        tvLog.append("[${timeFmt.format(Date())}] $msg\n")
        svLog.post { svLog.fullScroll(View.FOCUS_DOWN) }
    }

    private fun connectedDevices() = try {
        usbManager?.deviceList?.values.orEmpty().mapNotNull(GodoxUsbCatalog::classify)
    } catch (_: SecurityException) {
        emptyList()
    }

    private fun permitted(device: GodoxUsbDeviceInfo?) = try {
        device?.usbDevice?.let { usbManager?.hasPermission(it) } == true
    } catch (_: SecurityException) {
        false
    }

    private fun requestUsbPermission(ticket: FlashSession.Scan) {
        val intent = Intent(usbPermissionAction).setPackage(packageName).putExtra(EXTRA_SCAN, ticket.id)
        val pi = PendingIntent.getBroadcast(
            this, ticket.id, intent, PendingIntent.FLAG_ONE_SHOT or PendingIntent.FLAG_IMMUTABLE
        )
        try {
            requireNotNull(usbManager).requestPermission(requireNotNull(ticket.candidate.usbDevice), pi)
        } catch (e: RuntimeException) {
            session.resolve(ticket, null, null, false)
            usbMessage = "无法申请 USB 权限，请重连并重新扫描。"
            appendLog("$usbMessage ${e.message.orEmpty()}")
            refreshUiState()
        }
    }

    private fun scanUsbDevices(requestPermissionIfMissing: Boolean) {
        if (swDryRun.isChecked || showingPractice) return
        if (!hasUsbHost) {
            usbMessage = "这台手机不支持连接升级设备。仍可检查文件或模拟刷写。"
            refreshUiState()
            return
        }
        val devices = connectedDevices()
        val ticket = session.beginScan(devices)
        if (session.active != null) return
        if (ticket == null) {
            usbMessage = if (devices.isEmpty()) "没有找到设备。请检查供电和数据线，并确认设备已进入升级模式。"
                else "发现 ${devices.size} 台升级设备。请只保留本次要刷写的一台，然后重新扫描。"
            appendLog(usbMessage)
            refreshUiState()
            return
        }
        if (permitted(ticket.candidate)) {
            inspectDevice(ticket)
        } else {
            usbMessage = "发现设备。请允许手机访问设备，或重新检查连接。"
            appendLog(usbMessage)
            refreshUiState()
            if (requestPermissionIfMissing) requestUsbPermission(ticket)
        }
    }

    private fun inspectDevice(ticket: FlashSession.Scan) {
        val candidate = ticket.candidate
        if (candidate.protocol != "G3") {
            finishScan(ticket, candidate)
            return
        }
        usbMessage = "正在读取设备型号…"
        refreshUiState()
        worker.execute {
            if (ticket.obsolete) return@execute
            try {
                val (isV2, id) = AndroidHidTransport(requireNotNull(usbManager), requireNotNull(candidate.usbDevice)).use {
                    G3Flasher.probeDevice(it, cancelCheck = { ticket.obsolete })
                }
                onUi { finishScan(ticket, candidate.copy(g3V2 = isV2, g3DeviceId = id)) }
            } catch (e: Exception) {
                onUi { finishScan(ticket, null, e.message) }
            }
        }
    }

    private fun finishScan(ticket: FlashSession.Scan, result: GodoxUsbDeviceInfo?, error: String? = null) {
        if (session.scan !== ticket) return
        val live = connectedDevices().singleOrNull()
        usbMessage = if (session.resolve(ticket, result, live?.identity, permitted(live))) {
            "已识别 ${requireNotNull(result).displayTitle()}"
        } else {
            "识别失败。${error ?: "设备、授权或型号已变化，请重新扫描。"}"
        }
        appendLog(usbMessage)
        refreshUiState()
    }

    private fun queryDisplayName(uri: Uri): String {
        val displayName = contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
            if (c.moveToFirst()) c.getString(0) else null
        }
        val name = displayName?.takeIf { it.isNotBlank() } ?: uri.lastPathSegment?.substringAfterLast('/')
        require(name != null && name.safeDisplayText() && '/' !in name && '\\' !in name) {
            "无法识别文件名或扩展名，请重新选择本地固件。"
        }
        return name
    }

    private fun importFailure(e: Exception) = when (e) {
        is SecurityException -> "无权访问所选文件，请重新选择并授权。"
        is java.net.UnknownHostException, is java.net.SocketTimeoutException -> "网络不可用或超时，请更换固件源或本地导入。"
        is java.io.FileNotFoundException -> "所选文件已不可用，请确认本机文件后重试。"
        is java.util.zip.ZipException -> "ZIP 无法读取，可能已损坏或使用了不支持的压缩格式。"
        is org.json.JSONException -> "整包清单格式不正确，请重新获取固件包。"
        is IllegalArgumentException -> e.message ?: "固件校验失败。"
        else -> "读取固件失败，请确认文件可用和本机剩余空间。"
    }

    private fun loadFirmwareFromUri(uri: Uri) {
        if (session.active != null || session.importing) return
        session.beginImport()
        importError = null
        pbProgress.progress = 0
        tvStage.text = "正在校验本地固件…"
        refreshUiState()
        worker.execute {
            try {
                val filename = queryDisplayName(uri)
                val input = contentResolver.openInputStream(uri) ?: error("无法打开所选文件")
                if (filename.endsWith(".zip", ignoreCase = true)) {
                    val archive = input.use { FirmwareArchive.open(it, cacheDir) }
                    if (archive.members.size == 1 && !archive.hasPanel(archive.members.single())) {
                        val info = archive.use { it.inspect() }
                        onUi { finishImport(info) }
                    } else {
                        runOnUiThread {
                            if (isDestroyed || isFinishing) archive.close() else chooseMember(archive)
                        }
                    }
                } else {
                    val info = FirmwareProbe.inspect(input.use { it.readFirmwareBytes() }, filename)
                    onUi { finishImport(info) }
                }
            } catch (request: LocalInputRequired) {
                onUi { askForLocalInput(request) }
            } catch (e: Exception) {
                onUi { finishImport(null, importFailure(e)) }
            }
        }
    }

    private fun askForLocalInput(request: LocalInputRequired) {
        pendingInput = request
        val spec = request.spec
        val kind = if (spec.baseKind == "baseline") "指定的增强版文件" else "匹配的设备固件"
        tvStage.text = "已核对更新内容，请选择手机里的文件。"
        appendLog("输入文件 ${spec.baseName} · SHA-256 ${spec.baseDigest}")
        fun cancel() {
            pendingInput = null
            finishImport(null, "已取消选择输入文件。")
        }
        memberDialog = AlertDialog.Builder(this)
            .setTitle("选择$kind")
            .setMessage("${request.target.choiceLabel()}\n\n更新包仅包含改动。请选择你有权使用的下列文件，应用只在手机上读取和制作固件。\n\n" + spec.baseName)
            .setPositiveButton("选择文件") { _, _ ->
                try {
                    pickBaseLauncher.launch(arrayOf("*/*"))
                } catch (e: Exception) {
                    pendingInput = null
                    finishImport(null, importFailure(e))
                }
            }
            .setNegativeButton("取消") { _, _ -> cancel() }
            .setOnCancelListener { cancel() }
            .setOnDismissListener { memberDialog = null }
            .show()
    }

    private val network = Executors.newSingleThreadExecutor()
    private val online by lazy { OnlineFirmware(cacheDir) }
    private lateinit var pairingPreset: android.widget.Spinner
    private lateinit var customKey: EditText
    private lateinit var onlineButton: Button
    private lateinit var sourceButton: Button
    private var entries = emptyList<OnlineFirmware.Entry>()
    private var refreshing = false

    private fun source() = getPreferences(MODE_PRIVATE).getString("source", DEFAULT_SOURCE) ?: DEFAULT_SOURCE

    private fun refreshCatalog() {
        val url = source()
        refreshing = true
        entries = emptyList()
        onlineButton.text = "正在获取固件清单…"
        refreshUiState()
        network.execute {
            val result = runCatching { online.catalog(url) }
            onUi {
                refreshing = false
                val catalog = result.getOrNull()
                entries = catalog?.entries.orEmpty()
                onlineButton.text = if (catalog == null) {
                    appendLog("固件清单加载失败：${result.exceptionOrNull()?.message}")
                    "重新联网获取设备列表"
                } else {
                    val prefix = if (catalog.offline) "从已下载列表选择" else "联网选择设备"
                    "$prefix · ${entries.size} 个版本"
                }
                refreshUiState()
            }
        }
    }

    private fun pairingChanged() {
        if (!session.invalidatePairing()) return
        importError = "配对 KEY 已更改，请重新选择固件。"
        tvStage.text = importError
        refreshUiState()
    }

    private fun reportedMismatch(): Boolean {
        val fw = session.firmware ?: return false
        val device = session.device ?: return false
        return fw.target != null && device.g3V2 &&
            (!fw.g3IsV2Container || !FirmwareProbe.g3DeviceIdMatchesFirmware(device.g3DeviceId, fw))
    }

    private fun chooseOnline() {
        if (entries.isEmpty()) {
            if (!refreshing) refreshCatalog()
            return
        }
        val keyText = when (pairingPreset.selectedItemPosition) {
            0 -> Pairing.PUBLIC
            else -> customKey.text.toString().trim()
        }
        val pairingKey = runCatching { Pairing.validate(keyText) }.getOrElse {
            tvStage.text = it.message
            return
        }
        val options = entries.associateBy { it.target.id }
        val device = session.device.takeUnless { swDryRun.isChecked }
        val recommended = recommendedBoards(entries, device)
        val ordered = options.keys.sortedBy { it !in recommended }
        fun label(id: String): String {
            val prefix = if (id in recommended) "自动优选建议 · " else ""
            return prefix + options.getValue(id).target.choiceLabel()
        }
        session.beginImport()
        refreshUiState()
        chooseFirmware(ordered, ::label, { query ->
            val words = query.trim().split(Regex("""\s+"""))
            ordered.filter { id ->
                val row = options.getValue(id)
                row.target.matchesChoice(words, row.filename)
            }
        }, { key -> options.getValue(key).let { it.panel != null || it.linked != null } },
            showAdvice = recommended.isNotEmpty()) { key, panel ->
            online.load(options.getValue(key), panel = panel, pairingKey = pairingKey)
        }
    }

    private fun chooseMember(archive: FirmwareArchive) {
        pendingArchive = archive
        chooseFirmware(archive.members, archive::choiceLabel, archive::search, archive::hasPanel) { selected, panel ->
            archive.use { it.inspect(selected, panel) }
        }
    }

    private fun chooseFirmware(
        names: List<String>, label: (String) -> String, filter: (String) -> List<String>,
        hasPanel: (String) -> Boolean, showAdvice: Boolean = false,
        load: (String, Boolean) -> FirmwareProbe.FirmwareInfo
    ) {
        fun cancelSelection() {
            pendingArchive?.close()
            pendingArchive = null
            finishImport(null, "已取消选择，请重新导入。")
        }
        fun loadSelection(selected: String, panel: Boolean) {
            val executor = if (pendingArchive == null) network else worker
            pendingArchive = null
            tvStage.text = "正在载入并校验所选固件…"
            executor.execute {
                try {
                    val info = load(selected, panel)
                    onUi { finishImport(info) }
                } catch (request: LocalInputRequired) {
                    onUi { askForLocalInput(request) }
                } catch (e: Exception) {
                    onUi { finishImport(null, importFailure(e)) }
                }
            }
        }
        val results = object : ArrayAdapter<String>(this, android.R.layout.simple_list_item_1, names.toMutableList()) {
            override fun getView(position: Int, convertView: View?, parent: ViewGroup): View {
                val row = super.getView(position, convertView, parent) as TextView
                row.text = label(requireNotNull(getItem(position)))
                row.isSingleLine = false
                row.layoutParams = AbsListView.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
                row.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14f)
                row.setPadding(dp(16), dp(10), dp(16), dp(10))
                return row
            }
        }
        val search = EditText(this).apply {
            hint = "搜索型号、卡口或版本"
            isSingleLine = true
        }
        val list = ListView(this).apply { adapter = results }
        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            if (showAdvice) addView(TextView(this@MainActivity).apply {
                setPadding(dp(16), dp(8), dp(16), 0)
                text = "自动优选仅供参考，未识别实物板型。以设备上报和机身标记为准。" +
                    "若刷后异常，请先核对板号，仅在确认匹配后换同型号、同卡口的另一版本重刷。"
            })
            addView(search, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
                .apply { marginStart = dp(16); marginEnd = dp(16) })
            addView(list, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(320)))
        }
        val dialog = AlertDialog.Builder(this)
            .setTitle("按机身型号选择（${names.size} 个版本）")
            .setView(content)
            .setNegativeButton("取消") { d, _ -> d.cancel() }
            .setOnCancelListener { cancelSelection() }
            .setOnDismissListener { if (memberDialog === it) memberDialog = null }
            .create()
        search.doAfterTextChanged { text ->
            val matches = filter(text.toString())
            results.setNotifyOnChange(false)
            results.clear()
            results.addAll(matches)
            results.notifyDataSetChanged()
            dialog.setTitle(if (matches.isEmpty()) "没有匹配的设备" else "选择设备（${matches.size} 个版本）")
        }
        list.setOnItemClickListener { _, _, index, _ ->
            val selected = requireNotNull(results.getItem(index))
            dialog.dismiss()
            if (!hasPanel(selected)) {
                loadSelection(selected, false)
            } else {
                memberDialog = AlertDialog.Builder(this)
                    .setTitle("选择要制作的版本")
                    .setMessage(label(selected) + "\n\n普通版不发送联动操作。联动试用版可发送调光、调色和开关操作。请用 LumaSync 连接引闪器和灯具。实际连接和灯光响应仍待验证。")
                    .setPositiveButton("普通版") { _, _ -> loadSelection(selected, false) }
                    .setNeutralButton("LumaSync 联动试用版") { _, _ -> loadSelection(selected, true) }
                    .setNegativeButton("取消") { d, _ -> d.cancel() }
                    .setOnCancelListener { cancelSelection() }
                    .setOnDismissListener { if (memberDialog === it) memberDialog = null }
                    .show()
            }
        }
        memberDialog = dialog
        dialog.show()
    }

    private fun finishImport(info: FirmwareProbe.FirmwareInfo?, error: String? = null) {
        session.finishImport(info)
        importError = error
        tvStage.text = if (info?.valid == true) "请核对型号、版本和来源" else "尚未载入有效固件"
        when {
            info == null -> appendLog("未载入固件。${error.orEmpty()}")
            !info.valid -> info.errors.forEach { appendLog("校验失败。$it") }
            else -> appendLog("已导入 ${info.protocol} 固件 · ${info.payloadSize} 字节\n${info.filename}\nSHA-256 ${info.sha256}")
        }
        refreshUiState()
    }

    private fun refreshUiState() {
        val dev = session.device
        val hasPermission = permitted(dev)
        val detecting = session.scan != null
        tvUsbBadge.text = when {
            dev != null && hasPermission -> "已连接"
            dev != null || detecting -> "识别中"
            else -> "未连接"
        }
        (tvUsbBadge.background as GradientDrawable).setColor(if (hasPermission) 0xFF065F46.toInt() else 0xFF334155.toInt())
        tvUsbDetail.text = when {
            swDryRun.isChecked -> "模拟刷写不会访问真机。"
            !hasUsbHost -> "本机不支持连接升级设备。仍可选择文件和模拟刷写。"
            dev == null -> usbMessage
            dev.g3DeviceId.isNotBlank() -> "设备报告的型号为 ${dev.g3DeviceId}，请核对机身。"
            else -> "设备已连接，未报告完整型号。请手动核对机身、卡口和版本标记。"
        }

        val fw = session.firmware
        tvFwBadge.text = when {
            session.importing -> "读取中"
            fw?.valid == true && fw.formatId == "G3_RAW_BIN" && !fw.checksumVerified -> "格式通过"
            fw?.valid == true -> "已校验"
            fw != null || importError != null -> "未载入"
            else -> "未选择"
        }
        (tvFwBadge.background as GradientDrawable).setColor(when {
            fw?.valid == true -> 0xFF065F46.toInt()
            fw != null || importError != null -> 0xFF7F1D1D.toInt()
            else -> 0xFF334155.toInt()
        })
        tvFwDetail.text = when {
            session.importing -> "正在读取所选固件，请稍候。"
            fw == null -> importError ?: "按机身型号、卡口和版本标记选择。AD200 Pro 请核对 Version A 贴纸，X2T 请核对 Z01 或 Z02 标记。"
            else -> buildString {
                append(fw.target?.choiceLabel() ?: fw.filename)
                if (fw.checksumVerified) append("\n已核对文件内容，校验通过。")
                if (fw.formatId == "G3_RAW_BIN" && !fw.checksumVerified)
                    append("\n文件本身不含校验信息。请先核对来源及详细信息。")
                if (fw.target?.panel == true)
                    append("\n联动试用版需用 LumaSync 连接引闪器和灯具。实际连接和灯光响应仍待验证。")
                if (fw.target?.id == "x3pron") append("\n此版本会同时改写主控和热靴。")
            }
        }

        val attempt = session.active
        val safety = if (!swDryRun.isChecked && reportedMismatch())
            FlashSession.Safety("设备上报型号或硬件版本与所选固件不符，请重新核对型号和卡口。", conflict = true)
        else session.safety(swDryRun.isChecked, hasPermission)
        tvSafetyBanner.text = when {
            attempt?.detached == true -> "连接中断。请等待传输结束，重连后重新核对设备并完整刷写。"
            attempt?.stopped == true -> "正在停止传输，请稍候。"
            attempt?.dryRun == false -> "正在写入真机，请保持供电，不要拔线。"
            else -> safety.message
        }
        tvSafetyBanner.setTextColor(when {
            attempt?.stopped == true || fw?.valid == false || (attempt == null && safety.conflict) -> COLOR_BAD
            swDryRun.isChecked -> COLOR_ACCENT
            safety.allowed -> COLOR_OK
            else -> COLOR_WARN
        })
        val busy = attempt != null || session.importing
        practiceTab.isEnabled = !busy
        offlineButton.isEnabled = !busy
        cbManualConfirm.isChecked = session.confirmed
        cbManualConfirm.text = if (safety.conflict) {
            "我已对照机身核实这两个型号和版本，确认所选固件适用。"
        } else {
            "我已亲自核对机身、卡口和版本标记，确认所选文件匹配。"
        }
        cbManualConfirm.visibility = if (!busy && safety.manual) View.VISIBLE else View.GONE
        btnScanUsb.isEnabled = hasUsbHost && !busy && !swDryRun.isChecked
        btnPickFw.isEnabled = !busy
        pairingPreset.isEnabled = !busy
        customKey.isEnabled = !busy
        onlineButton.isEnabled = !busy && !refreshing
        sourceButton.isEnabled = !busy && !refreshing
        swVerify.isEnabled = !busy && fw?.protocol != "G3" && !swDryRun.isChecked
        swVerify.visibility = if (fw != null && fw.protocol != "G3" && !swDryRun.isChecked) View.VISIBLE else View.GONE
        swDryRun.isEnabled = !busy
        btnFlash.text = when {
            swDryRun.isChecked -> "开始模拟刷写"
            safety.conflict -> "再次核对型号…"
            else -> "核对并写入真机…"
        }
        btnFlash.isEnabled = !busy && safety.allowed
        btnFlash.alpha = if (btnFlash.isEnabled) 1f else 0.45f
        btnCancel.isEnabled = attempt?.canStop == true
    }

    private fun startFlashing() {
        val dryRun = swDryRun.isChecked
        if (!dryRun && reportedMismatch()) return
        val verify = swVerify.isChecked
        val live = if (dryRun) null else connectedDevices().singleOrNull()
        val attempt = session.beginFlash(dryRun, live?.identity, permitted(live))
        if (attempt == null) {
            if (!dryRun) scanUsbDevices(requestPermissionIfMissing = false)
            return
        }
        pbProgress.progress = 0
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        refreshUiState()
        worker.execute {
            val wakeLock = runCatching {
                val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
                pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "LumaFlash:UsbFlashLock").apply {
                    acquire(5 * 60 * 1000L)
                }
            }.getOrNull()
            var failure: String? = null
            try {
                runFlash(attempt, verify)
            } catch (e: Exception) {
                failure = e.message ?: "USB 传输异常"
            } finally {
                runCatching { if (wakeLock?.isHeld == true) wakeLock.release() }
                onUi { finishFlash(attempt, failure) }
            }
        }
    }

    private fun runFlash(attempt: FlashAttempt, verify: Boolean) {
        val fw = attempt.firmware
        val dev = attempt.device
        fun checkLiveDevice() {
            val live = connectedDevices().singleOrNull()
            if (live == null || live.identity != dev?.identity || !permitted(live)) {
                throw TransportError("设备或 USB 授权已变化，请重新扫描")
            }
        }
        val progress: (String, Int, Int, String) -> Unit = { stage, done, total, msg ->
            attempt.onProgress(stage, ::checkLiveDevice)
            fun fraction(weight: Int) = (done.toLong() * weight / maxOf(1, total)).toInt()
            val pct = when (stage) {
                "init" -> 30
                "erase" -> 50 + fraction(150)
                "write" -> 200 + fraction(if (verify && fw.protocol != "G3" && !attempt.dryRun) 600 else 780)
                "verify" -> 800 + fraction(180)
                "boot", "reset" -> 990
                "done" -> 1000
                else -> 0
            }.coerceIn(0, 1000)
            onUi {
                if (session.active === attempt && !attempt.stopped) {
                    pbProgress.progress = pct
                    tvStage.text = "${friendlyProgress(stage, attempt.dryRun)}（${pct / 10}%）"
                    if (stage == "reset") btnCancel.isEnabled = false
                    if (stage != "write" && stage != "verify" && stage != "done") appendLog(msg)
                }
            }
        }
        if (dev == null) {
            progress("init", 0, fw.payloadSize, "演练 · 仅展示刷写进度")
            progress("erase", 1, 1, "演练 · 模拟擦除")
            for (step in 1..20) {
                Thread.sleep(60)
                progress("write", step, 20, "演练 · 模拟写入")
            }
            progress("done", 1, 1, "演练结束，未写入硬件")
            return
        }
        if (attempt.stopped) throw TransportError("刷写已中止")
        checkLiveDevice()
        val manager = requireNotNull(usbManager)
        val usb = requireNotNull(dev.usbDevice)
        val stop = { attempt.stopped }
        when (fw.protocol) {
            "G3" -> AndroidHidTransport(manager, usb).use { hid ->
                G3Flasher(hid).flash(
                    fw, expectedV2 = dev.g3V2, expectedDeviceId = dev.g3DeviceId, force = attempt.manual,
                    progressCb = progress, cancelCheck = stop
                )
            }
            "G2" -> AndroidDfuTransport(manager, usb).use { dfu ->
                G2Flasher(dfu).flash(fw, verify, progress, stop)
            }
            "G1" -> AndroidDfuTransport(manager, usb).use { dfu ->
                G1Flasher(dfu).flash(fw, verify, progress, stop)
            }
            else -> error("不支持的升级协议")
        }
    }

    private fun finishFlash(attempt: FlashAttempt, failure: String?) {
        if (session.active !== attempt) return
        val rescan = session.finish(attempt)
        window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        val message = when {
            attempt.dryRun -> if (attempt.completed) "演练结束，未向硬件写入数据。" else "演练已中止。"
            attempt.completed && attempt.recovery != null -> "固件传输完成，但恢复记录未能清除。请重启并核对版本，避免重复刷写。"
            attempt.completed -> "固件传输完成。请按设备说明重启并核对版本。"
            attempt.bootStarted -> "数据已传输，设备启动未确认。请先按设备说明重启并核对版本。若仍在升级模式，请重连后重新核对。"
            else -> {
                val reason = when {
                    attempt.detached -> "USB 连接中断"
                    attempt.stopped -> "已中止刷写"
                    else -> failure ?: "传输未完成"
                }
                "$reason。请让原设备重新进入升级模式，重连并授权，核对固件后从头完整刷写。"
            }
        }
        if (!attempt.dryRun) usbMessage = "请重新连接升级设备或点击重新扫描。"
        tvStage.text = message
        appendLog(message)
        refreshUiState()
        if (rescan) scanUsbDevices(requestPermissionIfMissing = true)
    }
}
