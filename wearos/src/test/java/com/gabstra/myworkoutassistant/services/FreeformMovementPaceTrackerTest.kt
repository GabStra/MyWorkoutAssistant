package com.gabstra.myworkoutassistant.services

import com.gabstra.myworkoutassistant.shared.running.GpsFix
import com.gabstra.myworkoutassistant.shared.running.GpsFixRejectionReason
import com.gabstra.myworkoutassistant.shared.running.GpsFixAcceptance
import com.gabstra.myworkoutassistant.shared.running.GpsFixResult
import com.gabstra.myworkoutassistant.shared.running.FreeformGpsDistanceAccumulator
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureMovementSource
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureRunSummary
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.PI
import kotlin.math.cos

/**
 * Deterministic tests for [FreeformMovementPaceTracker]. GPS fixes run through the real
 * [FreeformGpsDistanceAccumulator] so the tests pin the producer -> movement-time -> summary
 * path, not a mock of it. Step timestamps are on the same monotonic millisecond clock as fixes.
 */
class FreeformMovementPaceTrackerTest {

    private val baseLat = 45.0
    private val baseLon = 9.0

    private fun degreesToRadians(degrees: Double) = degrees * (PI / 180.0)

    private fun latDelta(meters: Double) =
        meters / (FreeformGpsDistanceAccumulator.EARTH_RADIUS_METERS * degreesToRadians(1.0))

    private fun lonDelta(meters: Double): Double {
        val meanLatRad = degreesToRadians(baseLat)
        return meters / (FreeformGpsDistanceAccumulator.EARTH_RADIUS_METERS * cos(meanLatRad))
    }

    private fun fix(
        timestampMillis: Long,
        latOffsetMeters: Double = 0.0,
        accuracyMeters: Double? = 5.0,
    ) = GpsFix(
        timestampMillis = timestampMillis,
        latitudeDegrees = baseLat + latDelta(latOffsetMeters),
        longitudeDegrees = baseLon,
        accuracyMeters = accuracyMeters,
    )

    private class Harness {
        val accumulator = FreeformGpsDistanceAccumulator()
        val tracker = FreeformMovementPaceTracker().apply {
            setStepSource(FreeformStepSourceStatus.STEP_DETECTOR)
        }

        fun accept(fix: GpsFix): GpsFixResult {
            val result = accumulator.accept(fix)
            if (result is GpsFixResult.Accepted) tracker.onAcceptedFix(fix, result)
            return result
        }

        /** Moving pace built from the tracker's paired time and distance, as the UI does. */
        fun movingPaceSecondsPerKilometer(): Double? =
            MotionCaptureRunSummary(
                totalDistanceMeters = accumulator.distanceMeters,
                durationMillis = 1_000L,
                movingDurationMillis = tracker.movingDurationMillisOrNull,
                movementSource = tracker.movementSourceId,
                movingDistanceMeters = tracker.supportedDistanceMetersOrNull,
            ).movingPaceSecondsPerKilometer()
    }

    @Test
    fun `rest with valid GPS distance has zero movement time and no moving pace`() {
        val harness = Harness()
        harness.accept(fix(0, 0.0))
        val moved = harness.accept(fix(10_000, 20.0))

        assertTrue(moved is GpsFixResult.Accepted && moved.isMovementSegment)
        assertEquals(20.0, harness.accumulator.distanceMeters, 0.5)
        assertEquals(0L, harness.tracker.movingDurationMillisOrNull ?: -1L)
        val summary = MotionCaptureRunSummary(
            totalDistanceMeters = harness.accumulator.distanceMeters,
            durationMillis = 10_000L,
            movingDurationMillis = harness.tracker.movingDurationMillisOrNull,
            movementSource = harness.tracker.movementSourceId,
        )
        assertNull(summary.movingPaceSecondsPerKilometer())
        assertEquals(MotionCaptureMovementSource.STEP_DETECTOR, summary.movementSource)
    }

    @Test
    fun `delayed step events retroactively classify their GPS segment`() {
        val harness = Harness()
        harness.accept(fix(0, 0.0))
        harness.accept(fix(2_000, 20.0))
        assertEquals(0L, harness.tracker.movingDurationMillisOrNull ?: -1L)

        // The step detector batch arrives after the fix that closed the segment.
        harness.tracker.onStep(1_000)

        assertEquals(2_000L, harness.tracker.movingDurationMillisOrNull ?: -1L)
    }

    @Test
    fun `gps loss and reacquisition never count the gap as movement`() {
        val harness = Harness()
        harness.accept(fix(0, 0.0))
        harness.accept(fix(1_000, 10.0))
        harness.tracker.onStep(500)
        val beforeLoss = harness.tracker.movingDurationMillisOrNull!!
        assertTrue(beforeLoss > 0L)

        // Unusable accuracy is rejected entirely.
        val inaccurate = harness.accept(fix(2_000, 20.0, accuracyMeters = 50.0))
        assertEquals(GpsFixRejectionReason.INACCURATE_FIX, (inaccurate as GpsFixResult.Rejected).reason)

        // A relocated stream re-anchors after two mutually plausible jumps; the gap is not time.
        harness.accumulator.accept(fix(3_000, 1_000.0))
        val reanchored = harness.accumulator.accept(fix(4_000, 1_001.0)) as GpsFixResult.Accepted
        assertEquals(GpsFixAcceptance.REANCHORED, reanchored.acceptance)
        if (reanchored.isMovementSegment) harness.tracker.onAcceptedFix(fix(4_000, 1_001.0), reanchored)
        assertEquals(beforeLoss, harness.tracker.movingDurationMillisOrNull ?: -1L)

        harness.accept(fix(5_000, 1_011.0))
        harness.tracker.onStep(4_500)
        assertTrue(harness.tracker.movingDurationMillisOrNull!! > beforeLoss)
    }

    @Test
    fun `walking and running cadences both count without a run threshold`() {
        fun movingTimeForStepInterval(stepIntervalMillis: Long): Long {
            val harness = Harness()
            harness.accept(fix(0, 0.0))
            var distance = 0.0
            var time = 0L
            while (time < 10_000L) {
                time += 1_000L
                distance += 10.0
                harness.accept(fix(time, distance))
            }
            var step = 0L
            while (step <= 10_000L) {
                harness.tracker.onStep(step)
                step += stepIntervalMillis
            }
            return harness.tracker.movingDurationMillisOrNull!!
        }

        val walking = movingTimeForStepInterval(stepIntervalMillis = 1_000L)
        val running = movingTimeForStepInterval(stepIntervalMillis = 333L)

        assertEquals(10_000L, walking)
        assertEquals(10_000L, running)
    }

    @Test
    fun `stationary tail after walking stops spending movement time`() {
        val harness = Harness()
        harness.accept(fix(0, 0.0))
        var distance = 0.0
        var time = 0L
        while (time < 8_000L) {
            time += 1_000L
            distance += 10.0
            harness.accept(fix(time, distance))
        }
        var step = 0L
        while (step <= 4_000L) {
            harness.tracker.onStep(step)
            step += 1_000L
        }

        val moving = harness.tracker.movingDurationMillisOrNull!!
        assertTrue("expected a bounded stop tail, was $moving", moving in 4_000L..6_000L)
        assertTrue(moving < 8_000L)
    }

    @Test
    fun `absent step capability is reported as unknown not as stopped`() {
        val harness = Harness()
        harness.tracker.setStepSource(FreeformStepSourceStatus.SENSOR_UNAVAILABLE)
        harness.accept(fix(0, 0.0))
        harness.accept(fix(1_000, 10.0))
        harness.tracker.onStep(500)

        assertNull(harness.tracker.movingDurationMillisOrNull)
        assertEquals(MotionCaptureMovementSource.UNAVAILABLE, harness.tracker.movementSourceId)
    }

    @Test
    fun `permission denial is reported as unknown`() {
        val harness = Harness()
        harness.tracker.setStepSource(FreeformStepSourceStatus.PERMISSION_DENIED)
        harness.accept(fix(0, 0.0))
        harness.accept(fix(1_000, 10.0))

        assertNull(harness.tracker.movingDurationMillisOrNull)
        assertEquals(MotionCaptureMovementSource.UNAVAILABLE, harness.tracker.movementSourceId)
    }

    @Test
    fun `a long gps outage keeps the step evidence its closing segment needs`() {
        val harness = Harness()
        harness.accept(fix(0, 0.0))

        // The receiver is out for three minutes while the user keeps walking; steps arrive every
        // second and must not be pruned to the last 60 s before the reacquisition fix lands.
        var step = 0L
        while (step <= 180_000L) {
            harness.tracker.onStep(step)
            step += 1_000L
        }
        val reacquired = harness.accept(fix(180_000, 300.0))
        assertTrue(reacquired is GpsFixResult.Accepted && reacquired.isMovementSegment)

        // 300 m over 180 s = 1.67 m/s, so the gap must not be presented as 300 m / 60 s.
        assertEquals(180_000L, harness.tracker.movingDurationMillisOrNull ?: -1L)
        assertEquals(300.0, harness.tracker.supportedDistanceMetersOrNull ?: -1.0, 1.0)
        val pace = harness.movingPaceSecondsPerKilometer() ?: -1.0
        assertTrue("expected roughly 10:00/km for a walk, was $pace", pace in 580.0..620.0)
    }

    @Test
    fun `stationary gps drift adds neither movement time nor moving distance`() {
        val harness = Harness()
        harness.accept(fix(0, 0.0))
        var distance = 0.0
        var time = 0L
        while (time < 300_000L) {
            time += 1_000L
            distance += 1000.0 / 300.0
            harness.accept(fix(time, distance))
            harness.tracker.onStep(time)
        }

        // Standing still for 90 s while the wrist receiver wanders past the jitter floor. Each
        // drift fix is accepted as a GPS segment, but no step supports it.
        var drift = distance
        var driftTime = time
        val driftMeters = listOf(10.0, 12.0, 9.0, 14.0, 8.0, 12.0)
        for (meters in driftMeters) {
            drift += meters
            driftTime += 15_000L
            harness.accept(fix(driftTime, drift))
        }

        val moving = harness.tracker.movingDurationMillisOrNull ?: -1L
        val supported = harness.tracker.supportedDistanceMetersOrNull ?: -1.0
        assertTrue("movement time grew during a stationary tail: $moving", moving in 300_000L..302_000L)
        assertTrue("drift distance leaked into the pace numerator: $supported", supported in 995.0..1010.0)
        val pace = harness.movingPaceSecondsPerKilometer() ?: -1.0
        assertTrue("expected roughly 5:00/km, was $pace", pace in 290.0..310.0)
    }

    @Test
    fun `batched step counter delta covers its callback span instead of one fixed window`() {
        val harness = Harness()
        harness.tracker.setStepSource(FreeformStepSourceStatus.STEP_COUNTER)
        harness.accept(fix(0, 0.0))
        var time = 0L
        var distance = 0.0
        while (time < 10_000L) {
            time += 1_000L
            distance += 10.0
            harness.accept(fix(time, distance))
        }

        // A periodic counter delivers eight steps every five seconds. Treating each callback as a
        // single step lost 40% of the walking time to the fixed 3 s evidence window.
        harness.tracker.onSteps(startMillis = 0L, endMillis = 5_000L, count = 8)
        harness.tracker.onSteps(startMillis = 5_000L, endMillis = 10_000L, count = 8)

        assertEquals(10_000L, harness.tracker.movingDurationMillisOrNull ?: -1L)
        assertEquals(100.0, harness.tracker.supportedDistanceMetersOrNull ?: -1.0, 0.5)
    }

    @Test
    fun `a single batched step never asserts an unobserved minute of movement`() {
        val harness = Harness()
        harness.tracker.setStepSource(FreeformStepSourceStatus.STEP_COUNTER)
        harness.accept(fix(0, 0.0))
        harness.accept(fix(60_000, 60.0))

        // One step reported after 60 s cannot justify the whole unobserved span.
        harness.tracker.onSteps(startMillis = 0L, endMillis = 60_000L, count = 1)

        val moving = harness.tracker.movingDurationMillisOrNull ?: -1L
        assertTrue("one step must not claim a minute of movement, was $moving", moving in 1L..4_000L)
        val supported = harness.tracker.supportedDistanceMetersOrNull ?: -1.0
        assertTrue("supported distance must follow the bounded window, was $supported", supported < 10.0)
    }

    @Test
    fun `granting the step permission mid-session recovers prior unsupported segments`() {
        val harness = Harness()
        harness.tracker.setStepSource(FreeformStepSourceStatus.PERMISSION_DENIED)
        harness.accept(fix(0, 0.0))
        harness.accept(fix(10_000, 20.0))
        harness.tracker.onStep(5_000)
        assertNull(harness.tracker.movingDurationMillisOrNull)
        assertNull(harness.tracker.supportedDistanceMetersOrNull)

        // The user grants ACTIVITY_RECOGNITION while recording: the service re-registers steps and
        // the still-open segment is classified by the arriving evidence.
        harness.tracker.setStepSource(FreeformStepSourceStatus.STEP_DETECTOR)
        harness.tracker.onStep(5_000)

        assertEquals(3_000L, harness.tracker.movingDurationMillisOrNull ?: -1L)
        assertEquals(6.0, harness.tracker.supportedDistanceMetersOrNull ?: -1.0, 0.5)
    }
}
