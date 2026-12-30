package io.github.vailella.lumaflash.flasher

import android.widget.Button
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import org.json.JSONObject
import java.io.File
import java.security.PublicKey
import java.util.concurrent.Executors

/** The embedded selector is available independently of update service reachability. */
internal class LibraryControl(
    private val activity: AppCompatActivity,
    private val button: Button,
    private val session: FlashSession,
    private val signer: () -> PublicKey,
    private val refresh: () -> Unit
) {
    private val worker = Executors.newSingleThreadExecutor()
    private val root = File(activity.noBackupFilesDir, "libraries-v1")
    private val spec by lazy {
        JSONObject(activity.assets.open("firmware_library.json").use { it.readFirmwareBytes(4096) }.decodeToString())
    }
    private val sourceName get() = "LumaFlash-Sources-" + spec.getString("version") + ".zip"
    private var updates: LibraryUpdates? = null
    private var message = "正在校验内置固件库…"
    private var working = true
    private var retryAt = 0L
    val bundled = activity.assets.list("")?.contains("firmware_library.json") == true
    val active get() = updates?.active
    val loading get() = working && updates == null

    private val export = activity.registerForActivityResult(ActivityResultContracts.CreateDocument("application/zip")) { uri ->
        if (uri == null) return@registerForActivityResult
        worker.execute {
            val result = runCatching {
                val temp = File.createTempFile("source", ".part", root)
                try {
                    val size = spec.getInt("sourceSize")
                    activity.assets.open(sourceName).use { input ->
                        temp.outputStream().use { input.copyBoundedTo(it, size) }
                    }
                    temp.verifyLibraryFile(size, spec.getString("sourceSha256"))
                    requireNotNull(activity.contentResolver.openOutputStream(uri)).use { output ->
                        temp.inputStream().use { it.copyBoundedTo(output, size) }
                    }
                } finally {
                    temp.delete()
                }
            }
            onUi { toast(if (result.isSuccess) "已导出内置版源码。" else "无法保存源码，请检查存储空间。") }
        }
    }

    private fun onUi(block: () -> Unit) = activity.runOnUiThread {
        if (!activity.isFinishing && !activity.isDestroyed) block()
    }

    private fun toast(text: String) = Toast.makeText(activity, Language.text(text), Toast.LENGTH_LONG).show()

    fun start(startup: StartupIndex) {
        button.shown(bundled)
        if (!bundled) return
        button.setOnClickListener { details() }
        worker.execute {
            val loaded = runCatching {
                val seed = FirmwareLibrary.open(root, spec) {
                    activity.assets.open("LumaFlash-Firmware-" + spec.getString("version") + ".zip")
                }
                LibraryUpdates(root, seed, signer())
            }
            onUi {
                updates = loaded.getOrNull()
                working = false
                message = when {
                    updates == null -> "内置固件库校验失败，请重新安装完整应用。"
                    updates?.ready != null -> "增量包已验证，可离线启用。"
                    else -> "可离线选机、设置 KEY 和模拟演练。"
                }
                render()
                refresh()
                if (!BuildConfig.DEBUG && updates != null && updates?.ready == null) check(false, startup)
            }
        }
    }

    fun stop() = worker.shutdownNow()

    private fun render() {
        val active = active
        button.localizedText = when {
            updates?.ready != null -> "固件更新已就绪"
            active != null -> "离线固件库 · " + displayVersion(active.catalog.version)
            else -> message
        }
    }

    private fun details() {
        val store = updates
        val ready = store?.ready
        val info = store?.active?.catalog?.let { it.images.size.toString() + " 份完整固件 · " + displayVersion(it.version) }.orEmpty()
        val next = ready?.let { " → " + displayVersion(it.catalog.version) }.orEmpty()
        val dialog = StudioDialog(activity).setTitle("离线固件库")
            .setMessage("$info$next\n\n$message\n\n切换仅影响之后准备的固件，已选择的文件保持不变。")
            .setNegativeButton("关闭", null)
        if (store != null) {
            dialog.setNeutralButton("内置版源码") { _, _ -> export.launch(sourceName) }
            if (!working) dialog.setPositiveButton(if (ready == null) "检查更新" else "启用新固件库") { _, _ ->
                if (ready == null) check(true) else activate(store)
            }
        }
        dialog.show()
    }

    private fun check(manual: Boolean, startup: StartupIndex = StartupIndex()) {
        val store = updates ?: return
        if (working) return
        if (System.currentTimeMillis() / 1000 < retryAt) {
            if (manual) toast("检查次数已达上限，请稍后再试。")
            return
        }
        working = true
        message = "正在检查固件库更新…"
        if (manual) toast(message)
        worker.execute {
            val result = runCatching { store.check(startup) { text -> onUi { message = text } } }
            onUi {
                working = false
                val error = result.exceptionOrNull()
                if (error is AppQuota) retryAt = error.retryAt
                message = when {
                    error != null -> libraryFailureMessage(error)
                    store.ready != null -> "增量包已验证，可离线启用。"
                    else -> "当前没有适用的新版本。"
                }
                render()
                if (manual) toast(message)
            }
        }
    }

    private fun activate(store: LibraryUpdates) {
        if (working || session.libraryBusy) return toast("请等设备操作结束后再切换。")
        working = true
        message = "正在复核固件库…"
        worker.execute {
            val candidate = runCatching { store.revalidate() }
            onUi {
                val result = runCatching { store.publish(candidate.getOrThrow(), session) }
                working = false
                message = when {
                    result.isSuccess -> "已启用固件库 " + displayVersion(store.active.catalog.version)
                    session.libraryBusy -> "请等设备操作结束后再切换。"
                    else -> "切换失败，当前固件库保持不变。"
                }
                render()
                if (result.isSuccess) {
                    refresh()
                    worker.execute { store.prune() }
                }
                toast(message)
            }
        }
    }
}
