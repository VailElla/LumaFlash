package io.github.shengmojiaogexing.openflashtrigger

import android.Manifest
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Typeface
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.MediaStore
import android.provider.Settings
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.widget.Button
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.core.content.ContextCompat

/** LumaFlash workstation. Preserve the live connection and permission indicators. */
class MainActivity : StudioActivity() {

    private lateinit var connDot: View
    private lateinit var tvConnLabel: TextView
    private lateinit var tvDelayReadout: TextView
    private lateinit var tvLightReadout: TextView
    private lateinit var dotOverlay: View
    private lateinit var dotAcc: View
    private lateinit var dotMedia: View

    private val statusListener: (String, Boolean) -> Unit = { msg, ok ->
        runOnUiThread {
            val label = when {
                ok && msg.contains("X3 Pro", ignoreCase = true) ->
                    if (TriggerHub.mirrorActive) "X3PRO 2WAY" else "X3PRO BLE"
                ok && msg.contains("X3", ignoreCase = true) ->
                    if (TriggerHub.mirrorActive) "X3 2WAY" else "X3 USB"
                else -> "OFFLINE"
            }
            tvConnLabel.text = label
            tvConnLabel.setTextColor(uiColor(if (ok) CyberUi.GREEN else CyberUi.SUBTEXT))
            connDot.background = CyberUi.box(this, if (ok) CyberUi.GREEN else CyberUi.MUTED, if (ok) CyberUi.GREEN else CyberUi.MUTED, 99, 0)
        }
    }

    private val lightStateListener: () -> Unit = {
        runOnUiThread { refreshLightReadout() }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        LightSynergyEngine.init(applicationContext)
        buildUi()
        TriggerHub.addListener(statusListener)
        LightSynergyEngine.addListener(lightStateListener)
        BleLightManager.addListener(lightStateListener)
        handleUsbIntent(intent)
        TriggerHub.autoDetectAndConnect(this, force = true)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleUsbIntent(intent)
    }

    override fun onResume() {
        super.onResume()
        TriggerHub.autoDetectAndConnect(this)
        refreshStatus()
    }

    override fun onDestroy() {
        TriggerHub.removeListener(statusListener)
        LightSynergyEngine.removeListener(lightStateListener)
        BleLightManager.removeListener(lightStateListener)
        super.onDestroy()
    }

    private fun handleUsbIntent(intent: Intent?) {
        if (intent?.action == android.hardware.usb.UsbManager.ACTION_USB_DEVICE_ATTACHED) {
            @Suppress("DEPRECATION")
            val dev = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                intent.getParcelableExtra(android.hardware.usb.UsbManager.EXTRA_DEVICE, android.hardware.usb.UsbDevice::class.java)
            } else {
                intent.getParcelableExtra(android.hardware.usb.UsbManager.EXTRA_DEVICE)
            }
            val info = dev?.let { GodoxUsbCatalog.classify(it) }
            if (info != null && (info.protocol == "G1" || info.protocol == "G2")) {
                startActivity(Intent(this, FlashStudioActivity::class.java))
                return
            }
            Prefs.setMode(this, DeviceMode.X3_USB)
            TriggerHub.switchTo(X3UsbTransport(applicationContext))
        }
    }

    private fun buildUi() {
        val scroll = ScrollView(this).apply {
            setBackgroundColor(uiColor(CyberUi.BG))
            isFillViewport = true
        }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(CyberUi.dp(18), CyberUi.dp(20), CyberUi.dp(18), CyberUi.dp(24))
        }

        // ==================== 顶栏 ====================
        val topBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, 0, 0, CyberUi.dp(20))
        }
        topBar.addView(ImageView(this).apply {
            setImageResource(R.mipmap.ic_launcher)
        }, LinearLayout.LayoutParams(CyberUi.dp(38), CyberUi.dp(38)).apply { marginEnd = CyberUi.dp(9) })
        val brandCol = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        brandCol.addView(TextView(this).apply {
            text = "LumaFlash"
            textSize = 21f
            maxLines = 1
            setAutoSizeTextTypeUniformWithConfiguration(12, 21, 1, TypedValue.COMPLEX_UNIT_SP)
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(uiColor(CyberUi.TEXT))
        })
        brandCol.addView(TextView(this).apply {
            text = "全能工作站"
            textSize = 11f
            setTextColor(uiColor(CyberUi.SUBTEXT))
        })

        val connPill = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = CyberUi.box(this@MainActivity, CyberUi.SURFACE, CyberUi.BORDER, 99)
            setPadding(CyberUi.dp(12), CyberUi.dp(7), CyberUi.dp(12), CyberUi.dp(7))
            setOnClickListener { startActivity(Intent(this@MainActivity, TriggerManageActivity::class.java)) }
        }
        connDot = CyberUi.statusDot(this, CyberUi.MUTED, 8).apply {
            (layoutParams as LinearLayout.LayoutParams).marginEnd = CyberUi.dp(7)
        }
        tvConnLabel = TextView(this).apply {
            text = "OFFLINE"
            textSize = 11.5f
            typeface = Typeface.MONOSPACE
            setTextColor(uiColor(CyberUi.SUBTEXT))
        }
        connPill.addView(connDot)
        connPill.addView(tvConnLabel)

        topBar.addView(brandCol, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        topBar.addView(CyberUi.chip(this, "外观", onClick = ::chooseAppearance).apply {
            minimumHeight = CyberUi.dp(44)
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT).apply { marginEnd = CyberUi.dp(8) }
        })
        topBar.addView(connPill)
        root.addView(topBar)

        // ==================== 主卡 1：FIRMWARE STUDIO / 刷固件与定制 ====================
        val flashCard = buildHeroCard(
            eyebrow = "FIRMWARE STUDIO",
            title = "制作与刷写增强固件",
            iconRes = R.drawable.ic_cyber_usb,
            cardStart = "#362121",
            cardEnd = CyberUi.SURFACE,
            strokeHex = CyberUi.BORDER,
            iconStart = CyberUi.GOLD,
            iconEnd = CyberUi.ORANGE,
            iconTint = CyberUi.BG,
            eyebrowColor = CyberUi.ORANGE
        ) { startActivity(Intent(this@MainActivity, FlashStudioActivity::class.java)) }
        flashCard.second.text = "闪光灯、引闪器和接收器 · USB OTG"
        root.addView(flashCard.first)

        // ==================== 主卡 2：SHOOT / 引闪拍摄 ====================
        val shootCard = buildHeroCard(
            eyebrow = "SHOOT & TRIGGER",
            title = "引闪拍摄",
            iconRes = R.drawable.ic_cyber_camera,
            cardStart = "#341C2D",
            cardEnd = CyberUi.SURFACE,
            strokeHex = CyberUi.BORDER,
            iconStart = CyberUi.PEACH,
            iconEnd = CyberUi.ROSE,
            iconTint = CyberUi.BG,
            eyebrowColor = CyberUi.PEACH
        ) { openCameraWithFloatingTrigger() }
        tvDelayReadout = shootCard.second
        tvDelayReadout.text = "SYNC 120ms"
        root.addView(shootCard.first)

        // ==================== 主卡 3：AI 修图 ====================
        val aiCard = buildHeroCard(
            eyebrow = "QUICK EDIT",
            title = "AI 快速修图",
            iconRes = R.drawable.ic_cyber_spark,
            cardStart = "#241925",
            cardEnd = CyberUi.SURFACE,
            strokeHex = CyberUi.BORDER,
            iconStart = CyberUi.MAGENTA,
            iconEnd = CyberUi.VIOLET,
            iconTint = CyberUi.BG,
            eyebrowColor = CyberUi.MAGENTA
        ) { startActivity(Intent(this@MainActivity, AiRetouchActivity::class.java)) }
        aiCard.second.text = "5 渠道 · 38 快修 · 69 预设"
        root.addView(aiCard.first)

        // ==================== 主卡 4：灯光协同 ====================
        val lightCard = buildHeroCard(
            eyebrow = "LIGHT SYNERGY",
            title = "五品牌灯光协同",
            iconRes = R.drawable.ic_cyber_layers,
            cardStart = "#14222B",
            cardEnd = CyberUi.SURFACE,
            strokeHex = CyberUi.BORDER,
            iconStart = CyberUi.CYAN,
            iconEnd = CyberUi.ACCENT,
            iconTint = CyberUi.BG,
            eyebrowColor = CyberUi.CYAN
        ) { startActivity(Intent(this@MainActivity, LightStudioActivity::class.java)) }
        tvLightReadout = lightCard.second
        root.addView(lightCard.first)

        // ==================== 底卡 4：TRIGGER / 引闪器管理 ====================
        val trigCard = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = CyberUi.box(this@MainActivity, CyberUi.SURFACE, CyberUi.BORDER, 16)
            setPadding(CyberUi.dp(16), CyberUi.dp(15), CyberUi.dp(16), CyberUi.dp(15))
            setOnClickListener { startActivity(Intent(this@MainActivity, TriggerManageActivity::class.java)) }
        }
        val trigIcon = CyberUi.icon(this, R.drawable.ic_cyber_bolt, 20, CyberUi.CYAN).apply {
            (layoutParams as LinearLayout.LayoutParams).marginEnd = CyberUi.dp(12)
        }
        val trigTitle = TextView(this).apply {
            text = "引闪器管理"
            textSize = 15f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(uiColor(CyberUi.TEXT))
        }
        val permDots = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        dotOverlay = CyberUi.statusDot(this, CyberUi.MUTED, 7).apply {
            (layoutParams as LinearLayout.LayoutParams).marginEnd = CyberUi.dp(5)
        }
        dotAcc = CyberUi.statusDot(this, CyberUi.MUTED, 7).apply {
            (layoutParams as LinearLayout.LayoutParams).marginEnd = CyberUi.dp(5)
        }
        dotMedia = CyberUi.statusDot(this, CyberUi.MUTED, 7)
        permDots.addView(dotOverlay)
        permDots.addView(dotAcc)
        permDots.addView(dotMedia)

        trigCard.addView(trigIcon)
        trigCard.addView(trigTitle, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        trigCard.addView(permDots)
        root.addView(trigCard)

        val projectLinks = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(0, CyberUi.dp(10), 0, 0)
            addView(projectLink("问题反馈 / 提建议", "https://github.com/VailElla/LumaFlash/issues"))
            addView(projectLink("GitHub 项目 · Star", "https://github.com/VailElla/LumaFlash"))
        }
        root.addView(projectLinks)

        scroll.addView(root)
        setContentView(scroll)
    }

    private fun projectLink(label: String, url: String) = Button(this).apply {
        text = label
        isAllCaps = false
        textSize = 14f
        setTextColor(uiColor(CyberUi.SUBTEXT))
        minimumWidth = 0
        minWidth = 0
        minimumHeight = CyberUi.dp(48)
        val selectable = TypedValue()
        if (theme.resolveAttribute(android.R.attr.selectableItemBackground, selectable, true))
            setBackgroundResource(selectable.resourceId)
        layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
        setOnClickListener {
            try {
                startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)).apply {
                    // Resolve the default HTTPS browser, not the GitHub App Link handler.
                    selector = Intent(Intent.ACTION_VIEW, Uri.parse("https://")).addCategory(Intent.CATEGORY_BROWSABLE)
                })
            } catch (_: ActivityNotFoundException) {
                Toast.makeText(this@MainActivity, "未找到浏览器，请手动访问 $url", Toast.LENGTH_LONG).show()
            } catch (_: SecurityException) {
                Toast.makeText(this@MainActivity, "系统不允许打开浏览器，请手动访问 $url", Toast.LENGTH_LONG).show()
            }
        }
    }

    private fun buildHeroCard(
        eyebrow: String,
        title: String,
        iconRes: Int,
        cardStart: String,
        cardEnd: String,
        strokeHex: String,
        iconStart: String,
        iconEnd: String,
        iconTint: String,
        eyebrowColor: String,
        onClick: () -> Unit
    ): Pair<LinearLayout, TextView> {
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = CyberUi.gradientBox(this@MainActivity, cardStart, cardEnd, 18, strokeHex)
            setPadding(CyberUi.dp(18), CyberUi.dp(22), CyberUi.dp(18), CyberUi.dp(22))
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = CyberUi.dp(12) }
            setOnClickListener { onClick() }
        }
        val iconWrap = LinearLayout(this).apply {
            gravity = Gravity.CENTER
            background = CyberUi.gradientBox(this@MainActivity, iconStart, iconEnd, 14)
            val s = CyberUi.dp(52)
            layoutParams = LinearLayout.LayoutParams(s, s).apply { marginEnd = CyberUi.dp(16) }
            addView(CyberUi.icon(this@MainActivity, iconRes, 25, iconTint))
        }
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        col.addView(TextView(this).apply {
            text = eyebrow
            textSize = 10.5f
            letterSpacing = 0.14f
            typeface = Typeface.MONOSPACE
            setTextColor(uiColor(eyebrowColor))
        })
        col.addView(TextView(this).apply {
            text = title
            textSize = 21f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(uiColor(CyberUi.TEXT))
        })
        val readout = TextView(this).apply {
            textSize = 11.5f
            typeface = Typeface.MONOSPACE
            setTextColor(uiColor(CyberUi.SUBTEXT))
            setPadding(0, CyberUi.dp(4), 0, 0)
        }
        col.addView(readout)
        card.addView(iconWrap)
        card.addView(col, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        return Pair(card, readout)
    }

    private fun refreshLightReadout() {
        val bound = LightSynergyEngine.getBoundLights().size
        val online = BleLightManager.getConnectedCount()
        val syncTag = if (LightSynergyEngine.synergyEnabled) "A-F SYNC" else "SOLO"
        tvLightReadout.text = "$syncTag · BLE $online/$bound"
    }

    private fun refreshStatus() {
        tvDelayReadout.text = "SYNC ${Prefs.getDelayMs(this)}ms"
        refreshLightReadout()
        val ov = Settings.canDrawOverlays(this)
        val ac = ShutterAccessibilityService.isRunning()
        val perm = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            Manifest.permission.READ_MEDIA_IMAGES
        } else Manifest.permission.READ_EXTERNAL_STORAGE
        val md = ContextCompat.checkSelfPermission(this, perm) == PackageManager.PERMISSION_GRANTED

        fun setDot(v: View, ok: Boolean) {
            v.background = CyberUi.box(this, if (ok) CyberUi.GREEN else CyberUi.RED, if (ok) CyberUi.GREEN else CyberUi.RED, 99, 0)
        }
        setDot(dotOverlay, ov)
        setDot(dotAcc, ac)
        setDot(dotMedia, md)
    }

    private fun openCameraWithFloatingTrigger() {
        if (!Settings.canDrawOverlays(this)) {
            Toast.makeText(this, "需开启悬浮窗权限", Toast.LENGTH_SHORT).show()
            startActivity(Intent(this, TriggerManageActivity::class.java))
            return
        }
        TriggerHub.autoDetectAndConnect(this)
        ContextCompat.startForegroundService(this, Intent(this, FloatingTriggerService::class.java))
        runCatching { startActivity(Intent(MediaStore.INTENT_ACTION_STILL_IMAGE_CAMERA)) }
    }
}
