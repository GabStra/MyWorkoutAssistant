package com.gabstra.myworkoutassistant.composables.workout.pages

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Test

class PlatesPageLoadedConfigurationLabelTest {
    @Test
    fun `groups repeated plates into a compact single-line label`() {
        assertEquals(
            "20\u00D74 \u200B\u00B7\u00A010\u00D72 \u200B\u00B7\u00A02.5",
            formatPlateConfigurationLabel(
                listOf(2.5, 20.0, 10.0, 20.0, 10.0, 20.0, 20.0),
                barOnlyLabel = "Bar only",
            ),
        )
    }

    @Test
    fun `labels an empty configuration as bar only`() {
        assertEquals("Bar only", formatPlateConfigurationLabel(emptyList(), barOnlyLabel = "Bar only"))
    }

    @Test
    fun `only break before a separator so it never dangles at a line end`() {
        val label = formatPlateConfigurationLabel(
            listOf(20.0, 20.0, 10.0, 5.0, 2.5),
            barOnlyLabel = "Bar only",
        )
        assertEquals(3, Regex(" \u200B\u00B7\u00A0").findAll(label).count())
        assertFalse("A separator followed by a breakable space dangles at the line end: $label", label.contains("\u00B7 "))
    }
}
