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

/**
 * LumaFlash 刷写器（Android USB-C OTG G1 / G2 / G3 三代合一防变砖刷固件工具）。
 */
class MainActivity : AppCompatActivity() {

    companion object {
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
    private var usbMessage = "请用 OTG 数据线连接已进入升级模式的设备。"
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
        scanUsbDevices(requestPermissionIfMissing = true)
        refreshCatalog()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (intent.action == UsbManager.ACTION_USB_DEVICE_ATTACHED) scanUsbDevices(requestPermissionIfMissing = true)
    }

    override fun onDestroy() {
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
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(14), dp(16), dp(14), dp(24))
        }
        outer.addView(root)

        // Header
        root.addView(TextView(this).apply {
            text = "LumaFlash 刷写器"
            setTextColor(COLOR_TEXT)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 21f)
            setTypeface(Typeface.DEFAULT_BOLD)
        })
        root.addView(TextView(this).apply {
            text = "Godox 闪光灯与引闪器 · G1 / G2 / G3 USB OTG"
            setTextColor(COLOR_SUB)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12.5f)
            setPadding(0, dp(2), 0, dp(14))
        })

        // Card 1: USB OTG 设备
        tvUsbBadge = makePill("未连接", 0xFF334155.toInt(), COLOR_TEXT)
        val usbCard = makeCard("1. USB-C OTG 设备检测", tvUsbBadge)
        tvUsbDetail = TextView(this).apply {
            text = "请用 USB-C OTG 数据线连接已进入升级模式的闪光灯/引闪器（部分设备需拆下电池）。"
            setTextColor(COLOR_SUB)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
            setPadding(0, 0, 0, dp(10))
        }
        usbCard.addView(tvUsbDetail)
        btnScanUsb = makeButton("重新扫描 USB 设备", 0xFF1E293B.toInt(), COLOR_ACCENT).apply {
            setOnClickListener { scanUsbDevices(requestPermissionIfMissing = true) }
        }
        usbCard.addView(btnScanUsb)
        root.addView(usbCard)

        // Card 2: 固件文件
        tvFwBadge = makePill("未选择", 0xFF334155.toInt(), COLOR_TEXT)
        val fwCard = makeCard("2. 固件与校验", tvFwBadge)
        tvFwDetail = TextView(this).apply {
            text = "支持直接导入 .bin / .dfu / .fri 或官方 .zip 压缩包，自动校验 MD5 / CRC32 / ARM 向量表。"
            setTextColor(COLOR_SUB)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
            setTextIsSelectable(true)
            setPadding(0, 0, 0, dp(10))
        }
        onlineButton = makeButton("正在获取固件清单…", COLOR_ACCENT).apply {
            setOnClickListener { chooseOnline() }
        }
        fwCard.addView(onlineButton)
        sourceButton = makeButton("刷新或更换固件源", COLOR_CARD, COLOR_ACCENT).apply {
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
        fwCard.addView(sourceButton)
        fwCard.addView(tvFwDetail)
        btnPickFw = makeButton("选择本地固件或 ZIP 包", 0xFF1E293B.toInt(), COLOR_ACCENT).apply {
            setOnClickListener {
                try {
                    pickFirmwareLauncher.launch(arrayOf("*/*"))
                } catch (_: android.content.ActivityNotFoundException) {
                    appendLog("无法打开系统文件选择器，请检查系统文档应用。")
                }
            }
        }
        fwCard.addView(btnPickFw)
        root.addView(fwCard)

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
            text = "手动选版，按所选固件刷写（允许型号无法匹配）"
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
            text = "G1/G2 回读校验"
            minHeight = dp(44)
            isChecked = true
            setTextColor(COLOR_TEXT)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
        }
        swDryRun = Switch(this).apply {
            text = "模拟演练（不写入设备）"
            minHeight = dp(44)
            isChecked = false
            setTextColor(COLOR_SUB)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
            setOnCheckedChangeListener { _, dryRun ->
                session.confirm(false)
                if (dryRun) {
                    session.beginScan(emptyList())
                    usbMessage = "演练期间暂停 USB 探测。"
                    refreshUiState()
                } else {
                    scanUsbDevices(requestPermissionIfMissing = true)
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
            setOnClickListener { startFlashing() }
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
        val logCard = makeCard("刷写日志")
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
        root.addView(logCard)

        refreshUiState()
        return outer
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
        if (swDryRun.isChecked) return
        if (!hasUsbHost) {
            usbMessage = "本机未提供 USB Host。仍可导入、校验固件和模拟演练。"
            refreshUiState()
            return
        }
        val devices = connectedDevices()
        val ticket = session.beginScan(devices)
        if (session.active != null) return
        if (ticket == null) {
            usbMessage = if (devices.isEmpty()) "未检测到升级设备。请确认 OTG 供电、数据线和升级模式。"
                else "发现 ${devices.size} 台升级设备。请只保留本次要刷写的一台，然后重新扫描。"
            appendLog(usbMessage)
            refreshUiState()
            return
        }
        if (permitted(ticket.candidate)) {
            inspectDevice(ticket)
        } else {
            usbMessage = "发现 ${ticket.candidate.protocol} 设备。请授权 USB 访问或点击重新扫描。"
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
        usbMessage = "正在执行 G3 握手，读取设备型号…"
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
                    if (archive.members.size == 1) {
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
        val kind = if (spec.baseKind == "baseline") "外部基线" else "设备底包"
        tvStage.text = "变更文件已校验，等待本地输入"
        fun cancel() {
            pendingInput = null
            finishImport(null, "已取消选择输入文件。")
        }
        memberDialog = AlertDialog.Builder(this)
            .setTitle("选择本地$kind")
            .setMessage("变更文件已校验。请提供您有权使用的匹配文件，仅在本机读取。\n\n" +
                spec.baseName + "\nSHA-256\n" + spec.baseDigest)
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
                    "清单不可用，请刷新或本地导入"
                } else {
                    val prefix = if (catalog.offline) "缓存清单" else "在线选版"
                    "$prefix · ${entries.first().target.version} · ${entries.size} 款"
                }
                refreshUiState()
            }
        }
    }

    private fun chooseOnline() {
        val options = entries.associateBy { it.toString() }
        session.beginImport()
        refreshUiState()
        chooseFirmware(options.keys.toList(), { it }, { query ->
            val words = query.trim().split(Regex("""\s+"""))
            options.keys.filter { label -> words.all { label.contains(it, ignoreCase = true) } }
        }) { key -> online.load(options.getValue(key)) }
    }

    private fun chooseMember(archive: FirmwareArchive) {
        pendingArchive = archive
        chooseFirmware(archive.members, archive::label, archive::search) { selected ->
            archive.use { it.inspect(selected) }
        }
    }

    private fun chooseFirmware(
        names: List<String>, label: (String) -> String, filter: (String) -> List<String>,
        load: (String) -> FirmwareProbe.FirmwareInfo
    ) {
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
            addView(search, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
                .apply { marginStart = dp(16); marginEnd = dp(16) })
            addView(list, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(320)))
        }
        val dialog = AlertDialog.Builder(this)
            .setTitle("选择固件（共 ${names.size} 个）")
            .setView(content)
            .setNegativeButton("取消") { d, _ -> d.cancel() }
            .setOnCancelListener {
                pendingArchive?.close()
                pendingArchive = null
                finishImport(null, "已取消选择，请重新导入。")
            }
            .setOnDismissListener { memberDialog = null }
            .create()
        search.doAfterTextChanged { text ->
            val matches = filter(text.toString())
            results.setNotifyOnChange(false)
            results.clear()
            results.addAll(matches)
            results.notifyDataSetChanged()
            dialog.setTitle(if (matches.isEmpty()) "未找到匹配固件" else "选择固件（${matches.size} 个）")
        }
        list.setOnItemClickListener { _, _, index, _ ->
            val selected = requireNotNull(results.getItem(index))
            val executor = if (pendingArchive == null) network else worker
            pendingArchive = null
            dialog.dismiss()
            tvStage.text = "正在载入并校验所选固件…"
            executor.execute {
                try {
                    val info = load(selected)
                    onUi { finishImport(info) }
                } catch (request: LocalInputRequired) {
                    onUi { askForLocalInput(request) }
                } catch (e: Exception) {
                    onUi { finishImport(null, importFailure(e)) }
                }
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
            else -> appendLog("已导入 ${info.protocol} 固件 · ${info.payloadSize} 字节")
        }
        refreshUiState()
    }

    private fun refreshUiState() {
        val dev = session.device
        val hasPermission = permitted(dev)
        val detecting = session.scan != null
        tvUsbBadge.text = when {
            dev != null && hasPermission -> dev.protocol
            dev != null || detecting -> "识别中"
            else -> "未连接"
        }
        (tvUsbBadge.background as GradientDrawable).setColor(if (hasPermission) 0xFF065F46.toInt() else 0xFF334155.toInt())
        tvUsbDetail.text = dev?.displayTitle() ?: usbMessage

        val fw = session.firmware
        tvFwBadge.text = when {
            session.importing -> "读取中"
            fw?.valid == true && fw.formatId == "G3_RAW_BIN" && !fw.checksumVerified -> "G3 · 格式通过"
            fw?.valid == true -> "${fw.protocol} · 已校验"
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
            fw == null -> importError ?: "从本机选择 .bin、.dfu、.fri 或 ZIP 包。请核对固件来源、型号和卡口。"
            else -> buildString {
                append(if (fw.fromZip) "ZIP 成员：${fw.zipMember}" else "文件：${fw.filename}")
                fw.target?.let { append("\n${it.label()} · LumaFlash ${it.version}") }
                append("\n${fw.formatId} · 载荷 ${fw.payloadSize} 字节")
                if (fw.modelHint.isNotEmpty()) append("\n型号提示：${fw.modelHint}")
                if (fw.g3ContainerName.isNotEmpty()) append("\n内嵌名：${fw.g3ContainerName}")
                if (fw.targetMcu.isNotEmpty()) append("\n目标芯片：${fw.targetMcu}")
                if (fw.checksumVerified) append("\n已核对清单 SHA-256")
                if (fw.formatId == "G3_RAW_BIN") append("\n裸镜像无内置校验和，请对照来源核对摘要。")
                append("\nSHA-256\n${fw.sha256}")
            }
        }

        val attempt = session.active
        val safety = session.safety(swDryRun.isChecked, hasPermission)
        tvSafetyBanner.text = when {
            attempt?.detached == true -> "连接中断。请等待传输结束，重连后重新核对设备并完整刷写。"
            attempt?.stopped == true -> "正在停止传输，请稍候。"
            attempt?.dryRun == false -> "正在刷写，请保持供电和 OTG 连接。"
            else -> safety.message
        }
        tvSafetyBanner.setTextColor(when {
            attempt?.stopped == true || fw?.valid == false -> COLOR_BAD
            swDryRun.isChecked -> COLOR_ACCENT
            safety.allowed -> COLOR_OK
            else -> COLOR_WARN
        })
        val busy = attempt != null || session.importing
        cbManualConfirm.isChecked = session.confirmed
        cbManualConfirm.visibility = if (!busy && safety.manual) View.VISIBLE else View.GONE
        btnScanUsb.isEnabled = hasUsbHost && !busy && !swDryRun.isChecked
        btnPickFw.isEnabled = !busy
        onlineButton.isEnabled = !busy && entries.isNotEmpty()
        sourceButton.isEnabled = !busy && !refreshing
        swVerify.isEnabled = !busy && fw?.protocol != "G3" && !swDryRun.isChecked
        swDryRun.isEnabled = !busy
        btnFlash.text = if (swDryRun.isChecked) "开始演练" else "开始刷入固件"
        btnFlash.isEnabled = !busy && safety.allowed
        btnFlash.alpha = if (btnFlash.isEnabled) 1f else 0.45f
        btnCancel.isEnabled = attempt?.canStop == true
    }

    private fun startFlashing() {
        val dryRun = swDryRun.isChecked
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
                    tvStage.text = "$msg (${pct / 10}%)"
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
