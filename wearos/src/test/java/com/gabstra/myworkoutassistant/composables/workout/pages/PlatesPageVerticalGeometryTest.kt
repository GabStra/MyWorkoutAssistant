package com.gabstra.myworkoutassistant.composables.workout.pages

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class PlatesPageVerticalGeometryTest {
    @Test
    fun `keeps the readable floor when the canvas has room`() {
        val layout = computePlateVerticalLayout(
            canvasHeightPx = 124f,
            labelTextHeightPx = 40f,
            labelVerticalPaddingPx = 2f,
            minPlateHeightPx = 40f,
            maxPlateHeightPx = 128f,
        )

        assertEquals(40f, layout.plateHeightPx, 0f)
        assertEquals(42f, layout.labelReservePx, 0f)
    }

    @Test
    fun `shrinks the plate instead of overlapping its label rows`() {
        val canvasHeightPx = 100f
        val layout = computePlateVerticalLayout(
            canvasHeightPx = canvasHeightPx,
            labelTextHeightPx = 40f,
            labelVerticalPaddingPx = 2f,
            minPlateHeightPx = 40f,
            maxPlateHeightPx = 128f,
        )

        assertTrue(layout.plateHeightPx + (layout.labelReservePx * 2f) <= canvasHeightPx)
        assertEquals(16f, layout.plateHeightPx, 0f)
    }

    @Test
    fun `caps a very tall drawing area`() {
        val layout = computePlateVerticalLayout(
            canvasHeightPx = 400f,
            labelTextHeightPx = 24f,
            labelVerticalPaddingPx = 4f,
            minPlateHeightPx = 40f,
            maxPlateHeightPx = 128f,
        )

        assertEquals(128f, layout.plateHeightPx, 0f)
    }

    @Test
    fun `bar-only drawing uses the whole canvas without a label reserve`() {
        val layout = computePlateVerticalLayout(
            canvasHeightPx = 200f,
            labelTextHeightPx = 0f,
            labelVerticalPaddingPx = 4f,
            minPlateHeightPx = 40f,
            maxPlateHeightPx = 128f,
        )

        assertEquals(0f, layout.labelReservePx, 0f)
        assertEquals(128f, layout.plateHeightPx, 0f)
    }
}
