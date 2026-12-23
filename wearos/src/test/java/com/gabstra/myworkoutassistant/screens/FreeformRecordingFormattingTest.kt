package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.services.FreeformRecordingState
import com.gabstra.myworkoutassistant.services.FreeformRecordingFailure
import com.gabstra.myworkoutassistant.services.FreeformRecordingStatus
import com.gabstra.myworkoutassistant.services.FreeformHeartRateStatus
import com.gabstra.myworkoutassistant.services.FreeformHeartRateSourceState
import com.gabstra.myworkoutassistant.data.FreeformHeartRateSource
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant
import java.time.ZoneOffset
import java.util.Locale

class FreeformRecordingFormattingTest {

    @Test
    fun `source cycling skips disconnected streams and visits every streaming source`() {
        val watch = FreeformHeartRateSource.WATCH_SENSOR
        val polar = FreeformHeartRateSource.POLAR_BLE
        val whoop = FreeformHeartRateSource.WHOOP_BLE
        fun streaming(source: FreeformHeartRateSource) = FreeformHeartRateSourceState(
            source = source,
            collecting = true,
            status = FreeformHeartRateStatus.STREAMING,
        )
        val state = FreeformRecordingState(
            heartRateSource = watch,
            heartRateSources = setOf(watch, polar, whoop),
            heartRateSourceStates = mapOf(
                watch to streaming(watch),
                polar to FreeformHeartRateSourceState(source = polar),
                whoop to streaming(whoop),
            ),
        )

        assertEquals(whoop, nextStreamingFreeformSource(state))
        assertEquals(watch, nextStreamingFreeformSource(state.copy(heartRateSource = whoop)))
        assertNull(nextStreamingFreeformSource(state.copy(
            heartRateSource = watch,
            heartRateSourceStates = mapOf(watch to streaming(watch)),
        )))
    }

    @Test
    fun `elapsed time omits hours below one hour and clamps negative values`() {
        assertEquals("00:00", formatFreeformRecordingElapsed(0L))
        assertEquals("01:05", formatFreeformRecordingElapsed(65_000L))
        assertEquals("59:59", formatFreeformRecordingElapsed(3_599_000L))
        assertEquals("00:00", formatFreeformRecordingElapsed(-5_000L))
    }

    @Test
    fun `elapsed time includes hours once recorded for an hour`() {
        assertEquals("1:00:00", formatFreeformRecordingElapsed(3_600_000L))
        assertEquals("2:03:04", formatFreeformRecordingElapsed(7_384_000L))
    }

    @Test
    fun `start date uses the supplied zone and locale`() {
        val startedAt = Instant.parse("2026-11-18T13:32:00Z").toEpochMilli()

        assertEquals(
            "Wed 18 Nov, 13:32",
            formatFreeformRecordingStart(startedAt, ZoneOffset.UTC, Locale.ENGLISH)
        )
        assertTrue(
            formatFreeformRecordingStart(startedAt, ZoneOffset.UTC, Locale.ITALIAN)
                .contains("nov")
        )
    }

    @Test
    fun `only live recording states are active`() {
        val active = listOf(
            FreeformRecordingStatus.STARTING,
            FreeformRecordingStatus.RECORDING,
            FreeformRecordingStatus.STOPPING,
        )
        val inactive = listOf(
            FreeformRecordingStatus.IDLE,
            FreeformRecordingStatus.SAVED,
            FreeformRecordingStatus.FAILED,
        )

        active.forEach { status ->
            assertTrue(status.name, FreeformRecordingState(status = status).isActive)
        }
        inactive.forEach { status ->
            assertFalse(status.name, FreeformRecordingState(status = status).isActive)
        }
        assertTrue(
            "stop failure remains recoverable",
            FreeformRecordingState(
                status = FreeformRecordingStatus.FAILED,
                failure = FreeformRecordingFailure.STOP_FAILED,
            ).isActive
        )
    }

    @Test
    fun `controls page sits left of recording and recording is the default page`() {
        val pages = FreeformHorizontalPage.entries

        assertEquals(
            listOf(
                FreeformHorizontalPage.CONTROLS,
                FreeformHorizontalPage.RECORDING,
                FreeformHorizontalPage.STOPWATCH,
            ),
            pages,
        )
        // The stopwatch page exists only while a recording is running.
        assertEquals(3, freeformHorizontalPageCount(FreeformRecordingStatus.RECORDING))
        assertEquals(2, freeformHorizontalPageCount(FreeformRecordingStatus.SAVED))
        assertEquals(FreeformHorizontalPage.RECORDING, pages[FreeformHorizontalPage.RECORDING.ordinal])
        assertTrue(FreeformHorizontalPage.CONTROLS.ordinal < FreeformHorizontalPage.RECORDING.ordinal)
    }

    @Test
    fun `heart rate ring is hosted only by the recording page when heart rate is selected`() {
        assertTrue(
            showsFreeformHeartRateOverlay(
                status = FreeformRecordingStatus.RECORDING,
                heartRateSelected = true,
            )
        )
        assertFalse(
            showsFreeformHeartRateOverlay(
                status = FreeformRecordingStatus.RECORDING,
                heartRateSelected = false,
            )
        )
        assertFalse(
            showsFreeformHeartRateOverlay(
                status = FreeformRecordingStatus.STARTING,
                heartRateSelected = true,
            )
        )
        assertFalse(
            showsFreeformHeartRateOverlay(
                status = FreeformRecordingStatus.IDLE,
                heartRateSelected = true,
            )
        )
    }

    @Test
    fun `only a streaming selected source exposes a numeric heart rate`() {
        assertEquals(
            142,
            selectedFreeformHeartRateBpm(
                bpm = 142,
                status = FreeformHeartRateStatus.STREAMING,
                collecting = true,
            ) ?: -1,
        )
        assertNull(
            selectedFreeformHeartRateBpm(
                bpm = 142,
                status = FreeformHeartRateStatus.STREAMING,
                collecting = false,
            )
        )
        assertNull(
            selectedFreeformHeartRateBpm(
                bpm = 142,
                status = FreeformHeartRateStatus.PREPARING,
                collecting = true,
            )
        )
        assertNull(
            selectedFreeformHeartRateBpm(
                bpm = 142,
                status = FreeformHeartRateStatus.DISCONNECTED,
                collecting = true,
            )
        )
        assertNull(
            selectedFreeformHeartRateBpm(
                bpm = null,
                status = FreeformHeartRateStatus.STREAMING,
                collecting = true,
            )
        )
    }
}
