package io.github.vailella.lumaflash.flasher

import org.junit.Assert.*
import org.junit.Test
import org.w3c.dom.Element
import java.io.File
import javax.xml.parsers.DocumentBuilderFactory

class InstallIsolationTest {
    private val source = listOf("src/main", "app/src/main", "android_flasher/app/src/main")
        .map(::File).first { it.resolve("AndroidManifest.xml").isFile }

    private fun elements(path: String, tag: String): List<Element> {
        val document = DocumentBuilderFactory.newInstance().newDocumentBuilder().parse(source.resolve(path))
        val elements = document.getElementsByTagName(tag)
        return List(elements.length) { elements.item(it) as Element }
    }

    @Test fun standalonePackageOwnsItsActivityAndUsesNetworkWithoutSharedStorage() {
        assertEquals("io.github.vailella.lumaflash.flasher", BuildConfig.APPLICATION_ID)
        assertEquals(BuildConfig.APPLICATION_ID + ".MainActivity", MainActivity::class.java.name)
        val application = elements("AndroidManifest.xml", "application").single()
        assertEquals("false", application.getAttribute("android:allowBackup"))
        assertEquals("@string/app_name", application.getAttribute("android:label"))
        val label = elements("res/values/strings.xml", "string").single { it.getAttribute("name") == "app_name" }
        assertEquals("LumaFlash Flasher", label.textContent)
        val chinese = elements("res/values-zh/strings.xml", "string").single { it.getAttribute("name") == "app_name" }
        assertEquals("LumaFlash 刷写器", chinese.textContent)
        assertEquals(listOf("android.permission.WAKE_LOCK", "android.permission.INTERNET",
            "android.permission.REQUEST_INSTALL_PACKAGES"), elements("AndroidManifest.xml", "uses-permission")
            .map { it.getAttribute("android:name") })
        val provider = elements("AndroidManifest.xml", "provider").single()
        assertEquals("false", provider.getAttribute("android:exported"))
        assertEquals("true", provider.getAttribute("android:grantUriPermissions"))
        assertEquals("\${applicationId}.updates", provider.getAttribute("android:authorities"))
        val paths = elements("res/xml/app_update_paths.xml", "*").drop(1).single()
        assertEquals("cache-path", paths.tagName)
        assertEquals("app-updates/", paths.getAttribute("path"))
        val activity = elements("AndroidManifest.xml", "activity").single()
        assertEquals("singleTask", activity.getAttribute("android:launchMode"))
        assertEquals(".MainActivity", activity.getAttribute("android:name"))
    }

    @Test fun attachFilterAndRuntimeCatalogAgreeForAllSupportedUsbIds() {
        val entries = elements("res/xml/usb_device_filter.xml", "usb-device").map {
            it.getAttribute("vendor-id").toInt() to it.getAttribute("product-id").toInt()
        }
        val expected = mapOf(
            (0x0483 to 0x572B) to "G3", (0x10C4 to 0x82CD) to "G3",
            (0x0483 to 0xDF11) to "G2", (0x03EB to 0x2FEA) to "G1", (0x03EB to 0x2FED) to "G1"
        )
        assertEquals(expected.size, entries.size)
        assertEquals(expected, entries.associateWith { (vid, pid) -> GodoxUsbCatalog.protocol(vid, pid) })
        assertNull(GodoxUsbCatalog.protocol(0x0483, 0x2FEA))
    }
}
