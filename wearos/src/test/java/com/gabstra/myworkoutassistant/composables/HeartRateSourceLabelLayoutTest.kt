package com.gabstra.myworkoutassistant.composables

import androidx.compose.ui.unit.dp
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * Guards the layout budget of the source-name readout. The indicator sits near the bottom of a
 * round Wear screen, so the label must leave room for the heart glyph, the item gap and the
 * circular chord inset; otherwise a localized provider name or a long device name is drawn under
 * the screen mask.
 */
class HeartRateSourceLabelLayoutTest {
    @Test
    fun sideReadoutReservesLabelSpaceInsideRoundChord() {
        val labelWidth = heartRateSourceLabelWidth(
            containerWidth = 120.dp,
            heartSize = 15.dp,
        )

        assertEquals(90.5f, labelWidth.value, 0.01f)
        assertTrue(
            "source row must stay inside the chord inset",
            labelWidth + 15.dp + 2.5.dp <= 120.dp - 12.dp,
        )
    }

    @Test
    fun bottomReadoutGivesTheLabelMoreRoom() {
        val labelWidth = heartRateSourceLabelWidth(
            containerWidth = 150.dp,
            heartSize = 20.dp,
        )

        assertEquals(115.5f, labelWidth.value, 0.01f)
        assertTrue(labelWidth > 100.dp)
    }

    @Test
    fun degenerateContainerNeverYieldsNegativeWidth() {
        assertEquals(1.dp, heartRateSourceLabelWidth(containerWidth = 5.dp, heartSize = 15.dp))
    }

    @Test
    fun customInsetsAndGapAreAppliedExactlyOnce() {
        val labelWidth = heartRateSourceLabelWidth(
            containerWidth = 100.dp,
            heartSize = 10.dp,
            edgeInset = 4.dp,
            itemGap = 1.dp,
        )

        assertEquals(81f, labelWidth.value, 0.01f)
    }
}
