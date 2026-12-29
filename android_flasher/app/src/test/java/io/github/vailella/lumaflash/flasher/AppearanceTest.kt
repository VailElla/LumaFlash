package io.github.vailella.lumaflash.flasher

import android.content.res.Configuration
import androidx.appcompat.app.AppCompatDelegate
import kotlin.math.pow
import org.junit.Assert.*
import org.junit.Test

class AppearanceTest {
    @Test fun automaticIsDefaultAndManualChoicesAreExplicit() {
        assertEquals(AppCompatDelegate.MODE_NIGHT_FOLLOW_SYSTEM, Appearance.entries.first().mode)
        assertEquals(AppCompatDelegate.MODE_NIGHT_NO, Appearance.LIGHT.mode)
        assertEquals(AppCompatDelegate.MODE_NIGHT_YES, Appearance.DARK.mode)
    }

    private fun luminance(color: Int): Double {
        fun channel(shift: Int): Double {
            val s = (color ushr shift and 255) / 255.0
            return if (s <= 0.04045) s / 12.92 else ((s + 0.055) / 1.055).pow(2.4)
        }
        return 0.2126 * channel(16) + 0.7152 * channel(8) + 0.0722 * channel(0)
    }

    @Test fun existingControlsResolveOnceAndRemainReadable() = with(StudioColors) {
        fun colors() = listOf(ink, muted, paper, soft, canvas, copper, warm, green, mint, danger, blush, primary)
        configure(Configuration.UI_MODE_NIGHT_NO)
        val day = colors()
        for (mode in listOf(Configuration.UI_MODE_NIGHT_YES, Configuration.UI_MODE_NIGHT_NO)) {
            val previous = colors()
            assertTrue(configure(mode or Configuration.UI_MODE_TYPE_NORMAL))
            assertFalse(configure(mode))
            assertEquals(colors(), previous.map(::resolve))
            assertEquals(colors(), colors().map(::resolve))
            for ((text, surface) in listOf(
                ink to paper, muted to paper, muted to canvas, ink to soft,
                copper to soft, copper to warm, green to mint, danger to blush,
                -1 to primary, -1 to confirm, mist to night, onOrange to orange
            )) {
                val a = luminance(text) + 0.05
                val b = luminance(surface) + 0.05
                assertTrue("Contrast for $text on $surface", maxOf(a, b) / minOf(a, b) >= 4.5)
            }
        }
        assertEquals(day, colors())
    }
}
