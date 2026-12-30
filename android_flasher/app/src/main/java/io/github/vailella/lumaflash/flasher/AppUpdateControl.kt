package io.github.vailella.lumaflash.flasher

import android.content.Intent
import android.content.pm.PackageInfo
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import android.widget.Button
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.FileProvider
import androidx.lifecycle.Lifecycle
import java.io.File
import java.security.cert.CertificateFactory
import java.util.concurrent.Executors

class AppUpdateProvider : FileProvider()

@Suppress("DEPRECATION")
private fun PackageInfo.certificate(): ByteArray {
    val signers = if (Build.VERSION.SDK_INT >= 28) signingInfo?.apkContentsSigners else signatures
    return requireNotNull(signers?.singleOrNull()).toByteArray()
}

@Suppress("DEPRECATION")
private fun PackageInfo.identity() = AppIdentity(
    packageName, requireNotNull(versionName),
    if (Build.VERSION.SDK_INT >= 28) longVersionCode else versionCode.toLong(),
    FirmwareProbe.sha256Hex(certificate())
)

/** The only hand-off to Android is a read-only URI for an already verified APK. */
internal class AppUpdateControl(
    private val activity: AppCompatActivity,
    private val button: Button,
    private val busy: () -> Boolean
) {
    private val worker = Executors.newSingleThreadExecutor()
    private val pm = activity.packageManager
    @Suppress("DEPRECATION")
    private val flags = if (Build.VERSION.SDK_INT >= 28) PackageManager.GET_SIGNING_CERTIFICATES
        else PackageManager.GET_SIGNATURES
    @Suppress("DEPRECATION")
    private val installed by lazy { pm.getPackageInfo(activity.packageName, flags) }
    internal val signer by lazy {
        CertificateFactory.getInstance("X.509")
            .generateCertificate(installed.certificate().inputStream()).publicKey
    }
    private val updates by lazy {
        AppUpdates(File(activity.cacheDir, "app-updates"), BuildConfig.VERSION_NAME, signer)
    }
    private var ready: AppUpdate? = null
    private var retryAt = 0L
    private var retried = false
    private val retry = Runnable {
        if (button.isEnabled && ready == null && !activity.isDestroyed && !activity.isFinishing) {
            check(automatic = true)
        }
    }

    fun start(startup: StartupIndex) {
        button.setOnClickListener {
            val prepared = ready
            when {
                BuildConfig.DEBUG -> message("调试版不接收正式应用更新。")
                prepared == null -> check(automatic = false)
                busy() -> message("请等设备操作完成后再安装。")
                else -> confirm(prepared)
            }
        }
        if (!BuildConfig.DEBUG) check(automatic = true, startup = startup)
    }

    fun stop() {
        button.removeCallbacks(retry)
        worker.shutdownNow()
    }

    private fun message(text: String) = Toast.makeText(activity, Language.text(text), Toast.LENGTH_LONG).show()

    private fun run(background: () -> AppUpdate?, complete: (Result<AppUpdate?>) -> Unit) {
        button.isEnabled = false
        worker.execute {
            val result = runCatching(background)
            activity.runOnUiThread {
                if (activity.isDestroyed || activity.isFinishing) return@runOnUiThread
                button.isEnabled = true
                complete(result)
            }
        }
    }

    @Suppress("DEPRECATION")
    private fun validate(update: AppUpdate): File {
        val file = updates.file(update)
        update.checkFile(file)
        val candidate = requireNotNull(pm.getPackageArchiveInfo(file.absolutePath, flags))
        update.checkIdentity(installed.identity(), candidate.identity())
        return file
    }

    private fun check(automatic: Boolean, startup: StartupIndex = StartupIndex()) {
        val quotaMessage = "GitHub 暂时限制了检查次数，请稍后再试。"
        if (System.currentTimeMillis() / 1000 < retryAt) {
            if (!automatic) message(quotaMessage)
            return
        }
        if (!automatic) button.localizedText = "检查中…"
        run({ updates.prepare(startup)?.also { validate(it) } }) { result ->
            ready = result.getOrNull()
            button.localizedText = if (ready != null) "新版已就绪" else "应用更新"
            val quota = result.exceptionOrNull() as? AppQuota
            if (quota != null) {
                retryAt = quota.retryAt
                if (!retried) {
                    retried = true
                    button.postDelayed(retry, (retryAt * 1000 - System.currentTimeMillis()).coerceAtLeast(1))
                }
                if (!automatic) message(quotaMessage)
            } else if (!automatic && ready == null) {
                message(if (result.isFailure) "无法获取或验证新版，当前应用可继续使用。" else "当前没有适用的新版本。")
            }
        }
    }

    private fun confirm(update: AppUpdate) {
        val allowed = pm.canRequestPackageInstalls()
        StudioDialog(activity)
            .setTitle("更新 LumaFlash 至 " + displayVersion(update.version))
            .setMessage("当前版本 " + BuildConfig.VERSION_NAME + "。安装包已验证，更新应用不会刷写设备。\n\n" +
                if (allowed) "继续后请在系统安装界面确认。"
                else "系统尚未允许 LumaFlash 请求安装。请在设置中允许后返回，再点「新版已就绪」。")
            .setNegativeButton("稍后", null)
            .setPositiveButton(if (allowed) "系统安装" else "打开设置") { _, _ ->
                if (busy()) message("请等设备操作完成后再安装。")
                else if (allowed) install(update)
                else launch(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                    Uri.parse("package:" + activity.packageName)))
            }.show()
    }

    private fun install(update: AppUpdate) {
        // Settings, USB callbacks and cache eviction may have intervened since download.
        run({ validate(update); update }) { result ->
            if (result.isFailure) {
                ready = null
                button.localizedText = "应用更新"
                message("安装包已变化或失效，请重新检查更新。")
            } else if (activity.lifecycle.currentState == Lifecycle.State.RESUMED) {
                if (busy() || !pm.canRequestPackageInstalls()) {
                    message("当前无法安装，请等设备操作完成并核对系统安装权限。")
                } else {
                    val uri = FileProvider.getUriForFile(activity, activity.packageName + ".updates", updates.file(update))
                    launch(Intent(Intent.ACTION_VIEW).setDataAndType(uri, "application/vnd.android.package-archive")
                        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION))
                }
            }
        }
    }

    private fun launch(intent: Intent) {
        try {
            activity.startActivity(intent)
        } catch (_: RuntimeException) {
            message("无法打开系统安装界面，请检查设备管理策略。")
        }
    }
}
