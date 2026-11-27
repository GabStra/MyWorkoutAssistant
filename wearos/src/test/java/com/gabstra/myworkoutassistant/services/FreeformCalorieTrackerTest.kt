package com.gabstra.myworkoutassistant.services

import com.gabstra.myworkoutassistant.data.FreeformHeartRateSource
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class FreeformCalorieTrackerTest {

    private val profile = FreeformCalorieProfile(
        weightKg = 75.0,
        ageYears = 35,
        female = false,
        vo2MaxMlKgMin = null,
        measuredMaxHeartRate = null,
        restingHeartRate = 60,
    )

    @Test
    fun `first sample baselines without charging and reports the current rate`() {
        val tracker = FreeformCalorieTracker()
        tracker.reset(profile)
        tracker.onSelectionChanged(FreeformHeartRateSource.WATCH_SENSOR, isStreaming = true)

        tracker.onSample(FreeformHeartRateSource.WATCH_SENSOR, heartRateBpm = 150, elapsedMillis = 0)

        assertEquals(0, tracker.caloriesKcal)
        assertTrue(tracker.caloriesPerMinute > 0)
    }

    @Test
    fun `disconnect preserves total and reconnect does not charge the gap`() {
        val tracker = FreeformCalorieTracker()
        tracker.reset(profile)
        tracker.onSelectionChanged(FreeformHeartRateSource.WATCH_SENSOR, isStreaming = true)
        tracker.onSample(FreeformHeartRateSource.WATCH_SENSOR, 150, 0)
        tracker.onSample(FreeformHeartRateSource.WATCH_SENSOR, 150, 10_000)
        val totalBeforeDisconnect = tracker.caloriesKcal
        assertTrue(totalBeforeDisconnect > 0)

        tracker.onSelectionChanged(FreeformHeartRateSource.WATCH_SENSOR, isStreaming = false)
        assertEquals(totalBeforeDisconnect, tracker.caloriesKcal)
        assertEquals(0, tracker.caloriesPerMinute)
        // Readings that still arrive while the link is not streaming are never charged.
        tracker.onSample(FreeformHeartRateSource.WATCH_SENSOR, 150, 20_000)
        assertEquals(totalBeforeDisconnect, tracker.caloriesKcal)

        tracker.onSelectionChanged(FreeformHeartRateSource.WATCH_SENSOR, isStreaming = true)
        // Ten minutes later: the first sample after reconnect only seeds a new baseline.
        tracker.onSample(FreeformHeartRateSource.WATCH_SENSOR, 150, 660_000)
        assertEquals(totalBeforeDisconnect, tracker.caloriesKcal)

        tracker.onSample(FreeformHeartRateSource.WATCH_SENSOR, 150, 670_000)
        assertTrue(tracker.caloriesKcal > totalBeforeDisconnect)
    }

    @Test
    fun `source switch preserves total and ignores the previous stream`() {
        val tracker = FreeformCalorieTracker()
        tracker.reset(profile)
        tracker.onSelectionChanged(FreeformHeartRateSource.WATCH_SENSOR, isStreaming = true)
        tracker.onSample(FreeformHeartRateSource.WATCH_SENSOR, 150, 0)
        tracker.onSample(FreeformHeartRateSource.WATCH_SENSOR, 150, 10_000)
        val totalBeforeSwitch = tracker.caloriesKcal
        assertTrue(totalBeforeSwitch > 0)

        tracker.onSelectionChanged(FreeformHeartRateSource.POLAR_BLE, isStreaming = true)
        // A late sample from the old stream must never be charged into the new interval.
        tracker.onSample(FreeformHeartRateSource.WATCH_SENSOR, 180, 20_000)
        assertEquals(totalBeforeSwitch, tracker.caloriesKcal)

        // The new source's first sample is only a baseline, regardless of the elapsed gap.
        tracker.onSample(FreeformHeartRateSource.POLAR_BLE, 160, 30_000)
        assertEquals(totalBeforeSwitch, tracker.caloriesKcal)

        tracker.onSample(FreeformHeartRateSource.POLAR_BLE, 160, 40_000)
        assertTrue(tracker.caloriesKcal > totalBeforeSwitch)
    }

    @Test
    fun `missing profile inputs report zero without inventing values`() {
        val tracker = FreeformCalorieTracker()
        tracker.reset(profile = null)
        tracker.onSelectionChanged(FreeformHeartRateSource.WATCH_SENSOR, isStreaming = true)

        tracker.onSample(FreeformHeartRateSource.WATCH_SENSOR, 150, 0)
        tracker.onSample(FreeformHeartRateSource.WATCH_SENSOR, 150, 60_000)

        assertEquals(0, tracker.caloriesKcal)
        assertEquals(0, tracker.caloriesPerMinute)
    }

    @Test
    fun `reset starts a new recording at zero`() {
        val tracker = FreeformCalorieTracker()
        tracker.reset(profile)
        tracker.onSelectionChanged(FreeformHeartRateSource.WATCH_SENSOR, isStreaming = true)
        tracker.onSample(FreeformHeartRateSource.WATCH_SENSOR, 150, 0)
        tracker.onSample(FreeformHeartRateSource.WATCH_SENSOR, 150, 10_000)
        assertTrue(tracker.caloriesKcal > 0)

        tracker.reset(profile)
        assertEquals(0, tracker.caloriesKcal)
        assertEquals(0, tracker.caloriesPerMinute)
        tracker.onSelectionChanged(FreeformHeartRateSource.WATCH_SENSOR, isStreaming = true)
        tracker.onSample(FreeformHeartRateSource.WATCH_SENSOR, 150, 10_000)

        assertEquals(0, tracker.caloriesKcal)
    }

    @Test
    fun `a silent gap is not charged at the previous rate`() {
        val tracker = FreeformCalorieTracker()
        tracker.reset(profile)
        tracker.onSelectionChanged(FreeformHeartRateSource.WATCH_SENSOR, isStreaming = true)
        tracker.onSample(FreeformHeartRateSource.WATCH_SENSOR, 150, 0)
        tracker.onSample(FreeformHeartRateSource.WATCH_SENSOR, 150, 10_000)
        val totalBeforeGap = tracker.caloriesKcal
        assertTrue(totalBeforeGap > 0)

        // The source stayed "streaming" but sent nothing for 40 seconds: unbounded charging would
        // add ~10 kcal at the old rate.
        tracker.onSample(FreeformHeartRateSource.WATCH_SENSOR, 150, 50_000)
        assertEquals(totalBeforeGap, tracker.caloriesKcal)

        tracker.onSample(FreeformHeartRateSource.WATCH_SENSOR, 150, 60_000)
        assertTrue(tracker.caloriesKcal > totalBeforeGap)
    }

    @Test
    fun `selection change zeroes the displayed rate immediately`() {
        val tracker = FreeformCalorieTracker()
        tracker.reset(profile)
        tracker.onSelectionChanged(FreeformHeartRateSource.WATCH_SENSOR, isStreaming = true)
        tracker.onSample(FreeformHeartRateSource.WATCH_SENSOR, 150, 0)
        tracker.onSample(FreeformHeartRateSource.WATCH_SENSOR, 150, 10_000)
        val totalBeforeSwitch = tracker.caloriesKcal
        assertTrue(tracker.caloriesPerMinute > 0)

        tracker.onSelectionChanged(FreeformHeartRateSource.POLAR_BLE, isStreaming = true)

        assertEquals(0, tracker.caloriesPerMinute)
        assertEquals(totalBeforeSwitch, tracker.caloriesKcal)
    }

    @Test
    fun `unset birth year cannot produce a calorie estimate`() {
        assertNull(
            buildFreeformCalorieProfile(
                weightKg = 75.0,
                birthDateYear = 0,
                currentYear = 2026,
                female = false,
                vo2MaxMlKgMin = null,
                measuredMaxHeartRate = null,
                restingHeartRate = 60,
            ),
        )
    }

    @Test
    fun `future or implausibly old birth year is rejected`() {
        assertNull(
            buildFreeformCalorieProfile(
                weightKg = 75.0,
                birthDateYear = 2027,
                currentYear = 2026,
                female = false,
                vo2MaxMlKgMin = null,
                measuredMaxHeartRate = null,
                restingHeartRate = 60,
            ),
        )
        assertNull(
            buildFreeformCalorieProfile(
                weightKg = 75.0,
                birthDateYear = 1890,
                currentYear = 2026,
                female = false,
                vo2MaxMlKgMin = null,
                measuredMaxHeartRate = null,
                restingHeartRate = 60,
            ),
        )
    }

    @Test
    fun `valid birth year yields the expected age`() {
        val built = buildFreeformCalorieProfile(
            weightKg = 75.0,
            birthDateYear = 1991,
            currentYear = 2026,
            female = true,
            vo2MaxMlKgMin = 45.0,
            measuredMaxHeartRate = 190,
            restingHeartRate = 55,
        )

        assertNotNull(built)
        assertEquals(35, built?.ageYears)
        assertEquals(75.0, built?.weightKg)
    }
}
