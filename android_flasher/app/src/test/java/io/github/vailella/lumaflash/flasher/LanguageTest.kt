package io.github.vailella.lumaflash.flasher

import java.io.File
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Test

class LanguageTest {
    @Test fun firstRunAndOverride() {
        for (tag in listOf("zh", "zh-CN", "zh-Hant-TW", "ZH_HK", null, "")) {
            assertEquals("zh", Language.resolve(null, tag))
            assertEquals("en", Language.resolve("en", tag))
        }
        for (tag in listOf("en", "en-GB", "ja", "ko", "fr", "de", "xx")) {
            assertEquals("en", Language.resolve(null, tag))
            assertEquals("zh", Language.resolve("zh", tag))
        }
    }

    @Test fun sharedCatalog() {
        val json = JSONObject(File("../../studio/static/messages.json").readText())
        val messages = Messages(json.keys().asSequence().associateWith { json.getString(it) })
        assertEquals("Flash firmware", messages.english("刷写固件"))
        assertEquals("Default KEY · D789", messages.english("默认 KEY · D789"))
        assertEquals("Settings and log", messages.english("设置与记录"))
        assertEquals("1 version · 21 versions", messages.english("1 个版本 · 21 个版本"))
        assertEquals("刷写固件.bin", messages.english("刷写固件.bin"))
        assertEquals("G3_2026.12.31.bin", messages.english("G3_2026.12.31.bin"))
    }
}
