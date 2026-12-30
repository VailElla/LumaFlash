package io.github.vailella.lumaflash.flasher

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.IntentFilter
import android.content.res.Configuration
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.OpenableColumns
import android.text.InputFilter
import android.text.InputType
import android.view.WindowManager
import android.widget.EditText
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.view.WindowCompat
import java.net.URI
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

class MainActivity : AppCompatActivity() {

    companion object {
        private const val CHANGE_PACK = "LumaFlash-26.12.29.4.zip"
        private const val PENDING_FLASH = "pendingFlash"
        private const val EXTRA_SCAN = "usbScanId"
    }

    private val usbManager by lazy { getSystemService(Context.USB_SERVICE) as? UsbManager }
    private val hasUsbHost by lazy {
        usbManager != null && packageManager.hasSystemFeature(android.content.pm.PackageManager.FEATURE_USB_HOST)
    }
    private val worker = Executors.newSingleThreadExecutor()
    private val referenceWorker = Executors.newSingleThreadExecutor()
    private var checkingReference = false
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
    private val timeFmt = SimpleDateFormat("HH:mm:ss", Locale.US)

    private val pickFirmwareLauncher = registerForActivityResult(
        object : ActivityResultContracts.OpenDocument() {
            override fun createIntent(context: Context, input: Array<String>): Intent =
                super.createIntent(context, input).putExtra(Intent.EXTRA_LOCAL_ONLY, true)
        }
    ) { uri: Uri? ->
        // Process recreation may deliver a picker result to a fresh Activity.
        if (!session.importing && uri != null) beginSelection("正在打开本机文件…")
        if (uri != null) loadFirmwareFromUri(uri)
        else if (session.importing) finishImport(null, "已取消选择，请重新导入。")
    }

    private val pickReferenceLauncher = registerForActivityResult(
        object : ActivityResultContracts.OpenDocument() {
            override fun createIntent(context: Context, input: Array<String>): Intent =
                super.createIntent(context, input).putExtra(Intent.EXTRA_LOCAL_ONLY, true)
        }
    ) { uri: Uri? -> if (uri != null) showFirmwareReference(uri) }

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
            screen.stage.localizedText = "正在本机合成并核对固件…"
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
                    if (session.active?.detached == true) screen.stage.localizedText = "连接中断，已停止刷写"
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
        delegate.localNightMode = appearance.mode
        super.onCreate(savedInstanceState)
        Language.load(this)
        title = Language.text("LumaFlash 刷写器")
        StudioColors.configure(resources.configuration.uiMode)
        screen = createWorkspace()
        setContentView(screen)
        appUpdates = AppUpdateControl(this, screen.updateButton) {
            session.active != null || session.importing || session.scan != null
        }
        val startup = StartupIndex()
        appUpdates.start(startup)
        library = LibraryControl(this, screen.libraryButton, session, { appUpdates.signer }) {
            screen.referenceAvailable(library.active != null)
            if (source() == DEFAULT_SOURCE) refreshCatalog()
        }
        library.start(startup)
        updateBars()
        onBackPressedDispatcher.addCallback(this, backHandler)

        val filter = IntentFilter().apply {
            addAction(usbPermissionAction)
            addAction(UsbManager.ACTION_USB_DEVICE_ATTACHED)
            addAction(UsbManager.ACTION_USB_DEVICE_DETACHED)
        }
        ContextCompat.registerReceiver(this, usbReceiver, filter, ContextCompat.RECEIVER_NOT_EXPORTED)
        appendLog("LumaFlash 刷写器 ${BuildConfig.VERSION_NAME} 已就绪 · 支持 G1、G2、G3")
        if (intent.action == UsbManager.ACTION_USB_DEVICE_ATTACHED) scanUsbDevices(requestPermissionIfMissing = true)
        refreshCatalog()
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        if (::screen.isInitialized && StudioColors.configure(resources.configuration.uiMode)) {
            screen.refreshAppearance()
            updateBars()
        }
    }

    private fun updateBars() {
        window.statusBarColor = StudioColors.canvas
        window.navigationBarColor = StudioColors.paper
        WindowCompat.getInsetsController(window, window.decorView).apply {
            isAppearanceLightStatusBars = !StudioColors.dark
            isAppearanceLightNavigationBars = !StudioColors.dark
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (intent.action == UsbManager.ACTION_USB_DEVICE_ATTACHED) scanUsbDevices(requestPermissionIfMissing = true)
    }

    override fun onDestroy() {
        appUpdates.stop()
        library.stop()
        unregisterReceiver(usbReceiver)
        session.active?.stop()
        session.scan?.obsolete = true
        memberDialog?.dismiss()
        memberDialog = null
        pendingArchive?.close()
        pendingArchive = null
        pendingInput = null
        network.shutdownNow()
        referenceWorker.shutdownNow()
        worker.shutdown()
        super.onDestroy()
    }

    private fun onUi(block: () -> Unit) = runOnUiThread {
        if (!isDestroyed && !isFinishing) block()
    }

    private lateinit var screen: FlashWorkspace
    private lateinit var appUpdates: AppUpdateControl
    private lateinit var library: LibraryControl
    private var showingPractice = false
    private var pairing = Pairing.PUBLIC
    private var lastOutcome: FlashOutcome? = null
    private val messages = ArrayDeque<String>()
    private val backHandler = object : OnBackPressedCallback(false) {
        override fun handleOnBackPressed() {
            when {
                showingPractice -> showPractice(false)
                session.active != null -> cancelAttempt()
                session.importing -> Toast.makeText(this@MainActivity, Language.text("正在校验文件，请稍候。"), Toast.LENGTH_SHORT).show()
            }
        }
    }

    private fun createWorkspace(): FlashWorkspace {
        val events = FlashWorkspace.Events(
            mode = ::showPractice,
            tools = ::tools,
            project = ::openProject,
            chooseOnline = ::chooseOnline,
            chooseFile = ::pickLocalFile,
            lookupReference = ::pickReferenceFile,
            choosePack = ::loadBundledArchive,
            chooseKey = ::choosePairing,
            fileInfo = ::showFile,
            scan = { scanUsbDevices(requestPermissionIfMissing = true) },
            confirm = { session.confirm(it); refreshUiState() },
            rehearse = { startFlashing(dryRun = true) },
            review = ::confirmWrite,
            stop = ::cancelAttempt
        )
        return FlashWorkspace(this, events, assets.list("")?.contains(CHANGE_PACK) == true, BuildConfig.VERSION_NAME)
    }

    private fun showPractice(show: Boolean) {
        if (session.active != null || session.importing || showingPractice == show) return
        // A pending USB grant must not start a probe while the app is being used for practice.
        if (show) {
            session.beginScan(emptyList())
            usbMessage = "从练习返回后，请重新检查设备连接。"
        }
        showingPractice = show
        screen.mode(show)
        refreshUiState()
    }

    private fun chooseFontSize() {
        val labels = fontChoices.map { if (it == 100) "跟随系统 · 100%" else "$it%" }.toTypedArray()
        StudioDialog(this).setTitle("界面字号")
            .setSingleChoiceItems(labels, fontChoices.indexOf(studioFontPercent)) { dialog, index ->
                screen.applyFontPercent(fontChoices[index])
                dialog.dismiss()
            }.setNegativeButton("取消", null).show()
    }

    private fun openProject() = openProjectLink("https://github.com/VailElla/LumaFlash")

    private fun openProjectLink(url: String) {
        if (session.active != null) {
            Toast.makeText(this, "请等待当前任务结束后再打开链接。", Toast.LENGTH_SHORT).show()
            return
        }
        try {
            startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)).apply {
                // Resolve the default HTTPS browser, not the GitHub App Link handler.
                selector = Intent(Intent.ACTION_VIEW, Uri.parse("https://")).addCategory(Intent.CATEGORY_BROWSABLE)
            })
        } catch (_: ActivityNotFoundException) {
            Toast.makeText(this, Language.text("未找到浏览器，请手动访问 $url"), Toast.LENGTH_LONG).show()
        } catch (_: SecurityException) {
            Toast.makeText(this, Language.text("系统不允许打开浏览器，请手动访问 $url"), Toast.LENGTH_LONG).show()
        }
    }

    private fun chooseAppearance() {
        StudioDialog(this).setTitle("外观")
            .setSingleChoiceItems(Appearance.entries.map { it.title }.toTypedArray(), appearance.ordinal) { dialog, index ->
                dialog.dismiss()
                appearance = Appearance.entries[index]
                delegate.localNightMode = appearance.mode
            }.setNegativeButton("取消", null).show()
    }

    private fun tools() {
        val choices = buildList<Pair<String, () -> Unit>> {
            if (!showingPractice) {
                add("设置配对 KEY" to ::choosePairing)
                add("更换下载地址" to ::chooseSource)
                add("刷新固件清单" to { if (!refreshing) refreshCatalog() })
                add("查看操作记录" to {
                    StudioDialog(this@MainActivity).setTitle("本次操作记录")
                        .setMessage(messages.joinToString("\n\n")).setPositiveButton("关闭", null).show()
                })
            }
            add((if (Language.current == "zh") "English" else "中文") to {
                Language.toggle(this@MainActivity)
                title = Language.text("LumaFlash 刷写器")
                screen.refreshLanguage()
            })
            add("外观 · ${appearance.title}" to ::chooseAppearance)
            add("界面字号 · $studioFontPercent%" to ::chooseFontSize)
            add("使用说明" to {
                val instructions = if (showingPractice) {
                    "转动拨盘或拖动滑杆调功率，点 OK 选档。主控闪电键触发所选组。灯具闪电键轻点试闪，长按开关机。\n\n点灯具可修改频道、无线 ID 和接收组。"
                } else {
                    "按型号和卡口选择固件，或导入本机文件。打开文件详情核对版本和摘要，保留可回退的原版。\n\n用数据线和 OTG 连接一台处于升级模式的设备。检查连接后确认写入，保持供电稳定。"
                }
                StudioDialog(this@MainActivity).setTitle(if (showingPractice) "模拟引闪" else "刷写固件")
                    .setMessage(instructions).setPositiveButton("知道了", null).show()
            })
            add("☆  GitHub 项目（可选 Star）" to ::openProject)
            add("问题反馈 / 提建议" to { openProjectLink("https://github.com/VailElla/LumaFlash/issues") })
        }
        StudioDialog(this).setTitle("设置与记录")
            .setItems(choices.map { it.first }.toTypedArray()) { _, index -> choices[index].second() }
            .setNegativeButton("关闭", null).show()
    }

    private fun chooseSource() {
        val editor = EditText(this).apply {
            hint = Language.text("留空恢复默认 HTTPS 地址")
            setText(source())
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
        }
        val form = column().apply { inset(22, 4); slot(editor) }
        val dialog = StudioDialog(this).setTitle("固件下载地址")
            .setMessage("仅使用可信的 HTTPS 固件源。更换地址后将清除当前选择。恢复默认可使用随附的离线固件库。")
            .setView(form).setPositiveButton("保存", null)
            .setNegativeButton("取消", null).setNeutralButton("恢复默认", null).show()
        dialog.getButton(AlertDialog.BUTTON_NEUTRAL).setOnClickListener { editor.setText("") }
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
            val target = editor.text.toString().trim().ifBlank { DEFAULT_SOURCE }
            val url = runCatching { URI(target) }.getOrNull()
            if (url?.scheme != "https" || url.host == null || url.userInfo != null) {
                editor.error = Language.text("请输入有效的 HTTPS 地址。")
                return@setOnClickListener
            }
            dialog.dismiss()
            if (source() != target) {
                selectedSource = target.takeUnless { it == RETIRED_SOURCE } ?: DEFAULT_SOURCE
                getPreferences(MODE_PRIVATE).edit().remove("source").apply()
                if (session.invalidatePairing()) importError = "下载地址已更改，请重新选择固件。"
                lastOutcome = null
                refreshCatalog()
                screen.top()
            }
        }
    }

    private fun choosePairing() {
        if (session.active != null || session.importing) return
        val key = EditText(this).apply {
            hint = Language.text("4 位十六进制")
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD
            filters = arrayOf(InputFilter.AllCaps(), InputFilter.LengthFilter(4))
            setText(if (pairing == Pairing.PUBLIC) "" else pairing)
            isSingleLine = true
            isSaveEnabled = false
        }
        val form = column().apply {
            inset(22, 4)
            slot(label("同组设备使用相同 KEY。只在本机处理，作用于支持配对的完整固件。更改后需重新选择固件。", 14, StudioColors.muted))
            slot(key, top = 9)
        }
        val dialog = StudioDialog(this).setTitle("配对 KEY").setView(form)
            .setPositiveButton("使用自定义", null).setNegativeButton("取消", null)
            .setNeutralButton("默认 ${Pairing.PUBLIC}", null).show()
        fun adopt(value: String) {
            dialog.dismiss()
            if (pairing == value) return
            pairing = value
            pairingChanged()
            refreshUiState()
            screen.top()
        }
        dialog.getButton(AlertDialog.BUTTON_NEUTRAL).setOnClickListener { adopt(Pairing.PUBLIC) }
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
            val value = runCatching { Pairing.validate(key.text.toString().trim()) }
            if (value.isSuccess) adopt(value.getOrThrow()) else key.error = value.exceptionOrNull()?.message?.let(Language::text)
        }
    }

    private fun showFile() {
        val file = session.firmware ?: return
        val info = buildString {
            file.target?.let { target ->
                appendLine(target.displayChoiceLabel())
                appendLine("发行版本 · ${displayVersion(target.version)}")
                appendLine("目标 ID · ${target.id}")
            }
            appendLine(file.filename)
            session.firmwarePairing?.let { appendLine("配对配置 · ${it.label}") }
            if (file.zipMember.isNotBlank()) appendLine("包内路径 · ${file.zipMember}")
            if (file.g3ContainerName.isNotBlank()) appendLine("文件内标注 · ${file.g3ContainerName}")
            if (file.modelHint.isNotBlank()) appendLine("文件名提示 · ${file.modelHint}")
            appendLine("${file.protocol} · ${file.formatId} · ${file.fileSize} 字节")
            appendLine(if (file.checksumVerified) "清单校验已通过" else "请与可信来源逐字核对 SHA-256。")
            appendLine("\nSHA-256\n${file.sha256}")
            appendLine("\nMD5\n${file.md5}")
            for (message in file.warnings + file.errors) appendLine("\n$message")
        }
        StudioDialog(this).setTitle("文件详情").setMessage(info)
            .setNeutralButton("复制 SHA-256") { _, _ ->
                getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText("SHA-256", file.sha256))
            }.setPositiveButton("关闭", null).show()
    }

    private fun confirmWrite() {
        if (showingPractice || reportedMismatch()) return
        val device = session.device ?: return
        val file = session.firmware ?: return
        val review = session.reviewWrite(permitted(device)) ?: return
        val dialog = StudioDialog(this).setTitle(review.title)
            .setMessage(review.message + "\n\nSHA-256\n" + file.sha256)
            .setNegativeButton("取消", null).setPositiveButton(review.action) { _, _ ->
                if (session.device !== device || session.firmware !== file || showingPractice || reportedMismatch() ||
                    session.reviewWrite(permitted(device)) != review) {
                    session.confirm(false)
                    usbMessage = "设备或文件已改变，请重新检查连接。"
                    refreshUiState()
                    return@setPositiveButton
                }
                startFlashing(dryRun = false)
            }.create()
        dialog.show()
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setTextColor(StudioColors.danger)
        dialog.getButton(AlertDialog.BUTTON_NEGATIVE).requestFocus()
    }

    private fun cancelAttempt() {
        val attempt = session.active ?: return
        if (!attempt.canStop) return
        fun stop() {
            if (session.active !== attempt) return
            attempt.stop()
            screen.stage.localizedText = "正在中止，请等待任务结束。"
            refreshUiState()
        }
        if (attempt.dryRun) stop() else StudioDialog(this).setTitle("中止真机写入？")
            .setMessage("设备可能无法正常启动。中止后请按提示重新进入升级模式，核对同一固件后从头刷写。")
            .setNegativeButton("继续写入", null).setPositiveButton("确认中止") { _, _ -> stop() }.show()
    }

    private fun pickReferenceFile() {
        if (checkingReference || showingPractice || session.importing || session.active != null) return
        if (library.active == null) return
        try {
            pickReferenceLauncher.launch(arrayOf("*/*"))
        } catch (_: Exception) {
            Toast.makeText(this, Language.text("无法打开本机文件选择器。"), Toast.LENGTH_SHORT).show()
        }
    }

    private fun showFirmwareReference(uri: Uri) {
        if (checkingReference || showingPractice || session.importing || session.active != null) return
        val catalog = library.active?.catalog ?: run {
            Toast.makeText(this, Language.text("本机固件目录尚未就绪，请稍后再试。"), Toast.LENGTH_SHORT).show()
            return
        }
        checkingReference = true
        screen.referenceLoading(true)
        referenceWorker.execute {
            val text = try {
                if (uri.scheme != "content") throw FirmwareReferenceError("请选择本机文件。")
                val input = contentResolver.openInputStream(uri) ?: throw FirmwareReferenceError("无法读取所选文件。")
                input.use { firmwareReferenceMessage(firmwareReferenceHints(it, catalog.entries)) }
            } catch (e: FirmwareReferenceError) {
                e.message ?: "无法核对所选文件。"
            } catch (_: Exception) {
                "无法读取所选文件，请重试。"
            }
            onUi {
                checkingReference = false
                screen.referenceLoading(false)
                if (!showingPractice && !session.importing && session.active == null && library.active?.catalog === catalog) {
                    StudioDialog(this).setTitle("固件文件线索").setMessage(text)
                        .setPositiveButton("知道了", null).show()
                }
            }
        }
    }

    private fun pickLocalFile() {
        if (session.active != null || session.importing) return
        beginSelection("请从手机中选择固件或 ZIP…")
        try {
            pickFirmwareLauncher.launch(arrayOf("*/*"))
        } catch (e: Exception) {
            finishImport(null, importFailure(e))
        }
    }

    private fun beginSelection(message: String, source: FlashSession.PairingSource = FlashSession.PairingSource.FILE_AS_IS) {
        session.beginImport(source)
        showSelectionProgress(message)
    }

    private fun showSelectionProgress(message: String) {
        importError = null
        lastOutcome = null
        screen.progress.progress = 0
        screen.stage.localizedText = message
        refreshUiState()
        screen.top()
    }

    private fun refreshUiState() {
        val grant = session.device?.let { permitted(it) } == true
        val guide = session.guide(grant, reportedMismatch())
        screen.render(guide, session, grant, hasUsbHost, usbMessage, importError,
            refreshing, pairing != Pairing.PUBLIC, lastOutcome)
        backHandler.isEnabled = showingPractice || !guide.allowSource
    }

    private fun appendLog(msg: String) {
        if (messages.size == 100) messages.removeFirst()
        messages.addLast(timeFmt.format(Date()) + "  " + safeOperationLog(msg))
    }

    private fun confirmPackPairing(onCancel: () -> Unit = {}, action: () -> Unit) {
        StudioDialog(this).setTitle("使用更新包的配对配置？")
            .setMessage("随附更新包使用默认 KEY ${Pairing.PUBLIC}。完整固件的配对选择不应用于更新包。同一套设备需要使用一致的配对配置。")
            .setNegativeButton("取消") { _, _ -> onCancel() }
            .setOnCancelListener { onCancel() }
            .setPositiveButton("沿用更新包配置") { _, _ -> action() }
            .show()
    }

    private fun loadBundledArchive() {
        if (session.active != null || session.importing) return
        confirmPackPairing {
            if (!session.beginReleasePackImport(accepted = true)) return@confirmPackPairing
            showSelectionProgress("正在打开随附更新包…")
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
        if (session.active?.dryRun == true || showingPractice) return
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
        if (session.active != null || !session.importing) return
        screen.stage.localizedText = "正在校验本地固件…"
        refreshUiState()
        worker.execute {
            try {
                val filename = queryDisplayName(uri)
                val input = contentResolver.openInputStream(uri) ?: error("无法打开所选文件")
                if (filename.endsWith(".zip", ignoreCase = true)) {
                    val archive = input.use { FirmwareArchive.open(it, cacheDir) }
                    val single = archive.members.singleOrNull()
                    if (single != null && !archive.hasPanel(single) &&
                        archive.releaseTarget(single)?.needsEdition() != true) {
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
        when (session.packInput()) {
            FlashSession.PackInput.CONFIRMED -> pickLocalPackInput(request)
            FlashSession.PackInput.CONFIRM_IMPORTED_ARCHIVE -> confirmPackPairing(onCancel = {
                if (session.importing) finishImport(null, "已取消使用更新包配置，请重新选择固件。")
            }) {
                if (session.confirmImportedReleasePack(accepted = true)) pickLocalPackInput(request)
            }
            FlashSession.PackInput.UNAVAILABLE -> {
                if (session.importing) finishImport(null, "当前固件来源与更新包不符，请重新选择。")
            }
        }
    }

    private fun pickLocalPackInput(request: LocalInputRequired) {
        pendingInput = request
        val spec = request.spec
        val kind = if (spec.baseKind == "baseline") "指定的增强版文件" else "匹配的设备固件"
        screen.stage.localizedText = "已核对更新内容，请选择手机里的文件。"
        appendLog("请选择$kind，应用将核对文件长度和摘要。")
        fun cancel() {
            pendingInput = null
            finishImport(null, "已取消选择输入文件。")
        }
        memberDialog = StudioDialog(this)
            .setTitle("选择$kind")
            .setMessage("${request.target.displayChoiceLabel()}\n\n更新包仅包含改动。请选择你有权使用的对应版本文件。" +
                "应用将在手机上核对文件长度和内容。\n\n所需长度为 ${spec.baseSize} 字节。")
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
    private var entries = emptyList<OnlineFirmware.Entry>()
    private var displayedLibrary: FirmwareLibrary? = null
    private var refreshing = false
    private var catalogVersion = 0

    // Historical mirrors require an explicit selection in this session.
    private var selectedSource: String? = null
    private fun source() = selectedSource ?: getPreferences(MODE_PRIVATE).getString("source", DEFAULT_SOURCE)
        ?.takeUnless { it == RETIRED_SOURCE } ?: DEFAULT_SOURCE

    private fun refreshCatalog() {
        val url = source()
        val version = ++catalogVersion
        displayedLibrary = null
        if (url == DEFAULT_SOURCE && library.bundled) {
            val snapshot = library.active
            displayedLibrary = snapshot
            entries = snapshot?.catalog?.entries.orEmpty()
            refreshing = library.loading
            screen.catalog(refreshing, entries.size, false, snapshot?.catalog?.version.orEmpty())
            refreshUiState()
            return
        }
        refreshing = true
        entries = emptyList()
        screen.catalog(true, 0, false)
        refreshUiState()
        network.execute {
            val result = runCatching { online.catalog(url) }
            onUi {
                if (version != catalogVersion) return@onUi
                refreshing = false
                val catalog = result.getOrNull()
                if (catalog?.historical == true && selectedSource == null) {
                    getPreferences(MODE_PRIVATE).edit().remove("source").apply()
                    refreshCatalog()
                    return@onUi
                }
                if (url != DEFAULT_SOURCE && catalog != null && !catalog.historical) {
                    getPreferences(MODE_PRIVATE).edit().putString("source", url).apply()
                }
                entries = catalog?.entries.orEmpty()
                if (catalog == null) appendLog("固件清单加载失败 · ${result.exceptionOrNull()?.message}")
                screen.catalog(false, entries.size, catalog?.offline == true)
                refreshUiState()
            }
        }
    }

    private fun pairingChanged() {
        if (!session.invalidatePairing()) return
        lastOutcome = null
        importError = "配对 KEY 已更改，请重新选择固件。"
    }

    private fun reportedMismatch(): Boolean {
        val fw = session.firmware ?: return false
        val device = session.device ?: return false
        return fw.target != null && device.g3V2 &&
            (!fw.g3IsV2Container || !FirmwareProbe.g3DeviceIdMatchesFirmware(device.g3DeviceId, fw))
    }

    private fun chooseOnline() {
        if (session.importing || session.active != null) return
        if (entries.isEmpty()) {
            if (!refreshing) refreshCatalog()
            return
        }
        val key = Pairing.validate(pairing)
        val snapshot = displayedLibrary
        val available = entries
        if (snapshot == null && available.all { it.patch != null }) {
            if (key != Pairing.PUBLIC) {
                Toast.makeText(this, Language.text("自定义配对仅适用于完整固件，请切回完整固件来源。"), Toast.LENGTH_LONG).show()
                return
            }
            confirmPackPairing {
                if (entries !== available || displayedLibrary != null || pairing != key) {
                    Toast.makeText(this, Language.text("固件来源或配对选择已更改，请重新选择。"), Toast.LENGTH_LONG).show()
                    return@confirmPackPairing
                }
                if (!session.beginReleasePackImport(accepted = true)) return@confirmPackPairing
                showSelectionProgress("请选择机身和硬件版本…")
                pickOnlineFirmware(available, null, key)
            }
            return
        }
        val source = when {
            key != Pairing.PUBLIC -> FlashSession.PairingSource.CUSTOM
            snapshot != null -> FlashSession.PairingSource.FULL_DEFAULT
            else -> FlashSession.PairingSource.DOWNLOADED_AS_IS
        }
        beginSelection("请选择机身和硬件版本…", source)
        pickOnlineFirmware(available, snapshot, key)
    }

    private fun pickOnlineFirmware(available: List<OnlineFirmware.Entry>, snapshot: FirmwareLibrary?, key: String) {
        val options = available.associateBy { it.target.id }
        val recommended = recommendedBoards(available, session.device)
        val rows = options.mapValues { it.value.pickerEntry() }
        val ordered = options.keys.sortedWith(compareBy<String> { rows.getValue(it).familyOrder() }
            .thenBy { rows.getValue(it).target.mount }
            .thenBy { it !in recommended })
        fun label(id: String): String {
            val prefix = if (id in recommended) "建议 · " else ""
            return prefix + options.getValue(id).target.displayChoiceLabel()
        }
        // Only the archive metadata selects a historical split image.
        chooseFirmware(ordered, ::label,
            { query -> ordered.filter { id -> rows.getValue(id).matchesSearch(query) } },
            { id -> options.getValue(id).let { it.panel != null || it.linked != null } },
            rows, recommended.isNotEmpty()) { id, panel ->
            snapshot?.select(id, panel, key) ?: online.load(options.getValue(id), panel = panel, pairingKey = key)
        }
    }

    private fun chooseMember(archive: FirmwareArchive) {
        pendingArchive = archive
        val rows = archive.pickerEntries()
        val ordered = if (rows.isEmpty()) archive.members else archive.members.sortedWith(
            compareBy<String> { rows.getValue(it).familyOrder() }.thenBy { rows.getValue(it).target.mount })
        chooseFirmware(ordered, archive::choiceLabel, { query ->
            if (rows.isEmpty()) archive.search(query)
            else ordered.filter { rows.getValue(it).matchesSearch(query) }
        }, archive::hasPanel, rows) { selected, panel ->
            archive.use { it.inspect(selected, panel) }
        }
    }

    private fun chooseFirmware(
        names: List<String>, label: (String) -> String, filter: (String) -> List<String>,
        hasPanel: (String) -> Boolean, options: Map<String, PickerEntry> = emptyMap(),
        advice: Boolean = false, load: (String, Boolean) -> FirmwareProbe.FirmwareInfo
    ) {
        val picker = FirmwarePicker(this, names, label, filter, hasPanel, options, advice, onCancel = {
            pendingArchive?.close()
            pendingArchive = null
            finishImport(null, "已取消选择，请重新导入。")
        }, onChoice = { selected, panel ->
            val executor = if (pendingArchive == null) network else worker
            pendingArchive = null
            screen.stage.localizedText = "正在载入并校验所选固件…"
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
        })
        memberDialog = picker.show().apply {
            setOnDismissListener { if (memberDialog === it) memberDialog = null }
        }
    }

    private fun finishImport(info: FirmwareProbe.FirmwareInfo?, error: String? = null) {
        session.finishImport(info)
        importError = error
        screen.stage.localizedText = when {
            info?.valid != true -> "尚未载入有效固件"
            info.v100Single -> "V100 单触点 · 已核对文件完整性，请确认来源"
            else -> "请核对型号、版本和来源"
        }
        when {
            info == null -> appendLog("未载入固件。${error.orEmpty()}")
            !info.valid -> info.errors.forEach { appendLog("校验失败。$it") }
            else -> appendLog("已导入 ${info.protocol} 固件 · ${info.payloadSize} 字节")
        }
        refreshUiState()
        screen.top()
    }

    private fun startFlashing(dryRun: Boolean) {
        if (session.active != null || showingPractice || session.importing) return
        if (!dryRun && reportedMismatch()) return
        val verify = screen.verify.isChecked
        if (dryRun) {
            session.beginScan(emptyList())
            usbMessage = "演练不操作真机。需要写入时请重新检查连接。"
        }
        val live = if (dryRun) null else connectedDevices().singleOrNull()
        val attempt = session.beginFlash(dryRun, live?.identity, permitted(live))
        if (attempt == null) {
            if (!dryRun) scanUsbDevices(requestPermissionIfMissing = false)
            return
        }
        lastOutcome = null
        screen.stage.localizedText = if (dryRun) "正在准备演练…" else "正在核对真机…"
        screen.top()
        screen.progress.progress = 0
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
            var rehearsalStopped = false
            try {
                runFlash(attempt, verify)
            } catch (_: RehearsalStopped) {
                rehearsalStopped = true
            } catch (e: Exception) {
                failure = e.message ?: if (attempt.dryRun) null else "USB 传输异常"
            } finally {
                runCatching { if (wakeLock?.isHeld == true) wakeLock.release() }
                onUi { finishFlash(attempt, failure, rehearsalStopped) }
            }
        }
    }

    private class RehearsalStopped : RuntimeException()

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
                    screen.progress.progress = pct
                    screen.stage.localizedText = "${friendlyProgress(stage, attempt.dryRun)}（${pct / 10}%）"
                    if (stage == "reset") refreshUiState()
                    if (stage != "write" && stage != "verify" && stage != "done") appendLog(msg)
                }
            }
        }
        if (dev == null) {
            fun rehearsalProgress(stage: String, done: Int, total: Int, message: String) {
                try {
                    progress(stage, done, total, message)
                } catch (error: TransportError) {
                    // In the simulated progress path, an explicitly stopped attempt has no USB operation to fail.
                    if (attempt.stopped && !attempt.detached) throw RehearsalStopped()
                    throw error
                }
            }
            rehearsalProgress("init", 0, fw.payloadSize, "演练 · 仅展示刷写进度")
            rehearsalProgress("erase", 1, 1, "演练 · 模拟擦除")
            for (step in 1..20) {
                Thread.sleep(60)
                rehearsalProgress("write", step, 20, "演练 · 模拟写入")
            }
            rehearsalProgress("done", 1, 1, "演练结束，未写入硬件")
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

    private fun finishFlash(attempt: FlashAttempt, failure: String?, rehearsalStopped: Boolean) {
        if (session.active !== attempt) return
        val rescan = session.finish(attempt)
        window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        val rehearsalResult = if (attempt.dryRun) RehearsalResult.from(attempt.completed, rehearsalStopped) else null
        val message = when {
            rehearsalResult != null -> rehearsalResult.message(failure)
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
        lastOutcome = FlashOutcome(
            message, attempt.dryRun, attempt.completed && (attempt.dryRun || attempt.recovery == null), rehearsalResult
        )
        screen.stage.localizedText = message
        appendLog(message)
        refreshUiState()
        if (rescan && !attempt.dryRun) scanUsbDevices(requestPermissionIfMissing = true)
    }
}

private val privateLocation = Regex("""(?i)(?:[a-z]:[\\/]|\\\\|/[^/\s]+/|%2f[^\s]+%2f|(?:https?|content|file)://)""")

internal fun safeOperationLog(message: String): String =
    if (privateLocation.containsMatchIn(message)) "本机操作失败，请核对文件和访问权限。" else message
