package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.shared.running.DistanceUnit
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Before
import org.junit.Test
import java.util.Locale

/**
 * Covers the pure distance/pace formatters behind [FreeformDistancePace]: the running set
 * screen's two-decimal unit distance, mm:ss pace, half-unit guard and em-dash placeholders for
 * invalid measurements. The formatters follow the running screen in using the default locale for
 * decimal formatting, so the tests pin the locale around each assertion instead of changing the
 * production behavior.
 */
class FreeformDistancePaceTest {

    private lateinit var savedLocale: Locale

    @Before
    fun pinLocale() {
        savedLocale = Locale.getDefault()
        Locale.setDefault(Locale.ROOT)
    }

    @After
    fun restoreLocale() {
        Locale.setDefault(savedLocale)
    }

    @Test
    fun `formats distance in kilometers with two decimals`() {
        assertEquals("1.08", formatFreeformDistanceValue(1_080.0, DistanceUnit.KILOMETERS))
        assertEquals("1.00", formatFreeformDistanceValue(1_000.0, DistanceUnit.KILOMETERS))
        assertEquals("12.30", formatFreeformDistanceValue(12_300.0, DistanceUnit.KILOMETERS))
    }

    @Test
    fun `formats distance in miles using meters per mile`() {
        assertEquals("1.00", formatFreeformDistanceValue(1_609.344, DistanceUnit.MILES))
        assertEquals("0.50", formatFreeformDistanceValue(804.672, DistanceUnit.MILES))
    }

    @Test
    fun `missing or invalid distance renders the placeholder without inventing a value`() {
        listOf(0.0, -5.0, Double.NaN, Double.POSITIVE_INFINITY, Double.NEGATIVE_INFINITY).forEach { meters ->
            assertEquals("—", formatFreeformDistanceValue(meters, DistanceUnit.KILOMETERS))
        }
    }

    @Test
    fun `formats average pace in minutes and seconds per kilometer`() {
        assertEquals("05:00", formatFreeformAveragePaceValue(600_000L, 2_000.0, DistanceUnit.KILOMETERS))
        assertEquals("02:00", formatFreeformAveragePaceValue(30_000L, 250.0, DistanceUnit.KILOMETERS))
    }

    @Test
    fun `pace units follow the selected distance unit`() {
        // The same session is 10:00/mi but 06:13/km; both cells always share the unit.
        assertEquals("10:00", formatFreeformAveragePaceValue(600_000L, 1_609.344, DistanceUnit.MILES))
        assertEquals("06:13", formatFreeformAveragePaceValue(600_000L, 1_609.344, DistanceUnit.KILOMETERS))
    }

    @Test
    fun `pace needs at least half a unit's guard distance`() {
        // 5 m is the inclusive kilometer guard (1000/200); anything below is unavailable.
        assertEquals("200:00", formatFreeformAveragePaceValue(60_000L, 5.0, DistanceUnit.KILOMETERS))
        assertEquals("—:—", formatFreeformAveragePaceValue(60_000L, 4.999, DistanceUnit.KILOMETERS))
        // The mile guard is 1609.344/200 ~= 8.05 m, so 8 m is still unavailable.
        assertEquals("—:—", formatFreeformAveragePaceValue(60_000L, 8.0, DistanceUnit.MILES))
    }

    @Test
    fun `pace is unavailable for missing or invalid distance`() {
        listOf(0.0, -5.0, Double.NaN, Double.POSITIVE_INFINITY).forEach { meters ->
            assertEquals("—:—", formatFreeformAveragePaceValue(600_000L, meters, DistanceUnit.KILOMETERS))
        }
    }

    @Test
    fun `zero or negative elapsed time means movement was not measured`() {
        // Zero would format as an infinitely fast 00:00 pace; the honest value is unavailable.
        assertEquals("—:—", formatFreeformAveragePaceValue(0L, 1_000.0, DistanceUnit.KILOMETERS))
        assertEquals("—:—", formatFreeformAveragePaceValue(-10_000L, 1_000.0, DistanceUnit.KILOMETERS))
    }
}
