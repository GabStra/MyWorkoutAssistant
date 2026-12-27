package com.gabstra.myworkoutassistant.services

import com.gabstra.myworkoutassistant.shared.running.GpsFix
import com.gabstra.myworkoutassistant.shared.running.GpsFixRejectionReason
import com.gabstra.myworkoutassistant.shared.running.GpsFixAcceptance
import com.gabstra.myworkoutassistant.shared.running.GpsFixResult
import com.gabstra.myworkoutassistant.shared.running.FreeformGpsDistanceCheckpoint
import com.gabstra.myworkoutassistant.shared.running.FreeformGpsDistanceAccumulator
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.PI
import kotlin.math.cos

/**
 * Focused unit tests for [FreeformGpsDistanceAccumulator]. Coordinates are chosen on a
 * single meridian so expected segment lengths are exact on the spherical model:
 * `0.001` degrees of latitude = 6,371,000 * (PI / 180) * 0.001 ~= 111.195 meters.
 */
class FreeformGpsDistanceAccumulatorTest {

    private val baseLat = 45.0
    private val baseLon = 9.0

    private fun degreesToRadians(degrees: Double) = degrees * (PI / 180.0)

    private fun latDelta(meters: Double) =
        meters / (FreeformGpsDistanceAccumulator.EARTH_RADIUS_METERS * degreesToRadians(1.0))

    private fun fix(
        timestampMillis: Long,
        latOffsetMeters: Double = 0.0,
        lonOffsetMeters: Double = 0.0,
        accuracyMeters: Double? = 5.0,
    ) = GpsFix(
        timestampMillis = timestampMillis,
        latitudeDegrees = baseLat + latDelta(latOffsetMeters),
        longitudeDegrees = baseLon + lonDelta(lonOffsetMeters),
        accuracyMeters = accuracyMeters,
    )

    private fun lonDelta(meters: Double): Double {
        val meanLatRad = degreesToRadians(baseLat)
        return meters / (FreeformGpsDistanceAccumulator.EARTH_RADIUS_METERS * cos(meanLatRad))
    }

    @Test
    fun `no fixes keeps the initial distance and a null-anchor checkpoint`() {
        val accumulator = FreeformGpsDistanceAccumulator()
        assertEquals(0.0, accumulator.distanceMeters, 0.0)
        val checkpoint = accumulator.checkpoint()
        assertEquals(0.0, checkpoint.distanceMeters, 0.0)
        assertNull(checkpoint.anchorFix)
        assertNull(checkpoint.lastProcessedTimestampMillis)
    }

    @Test
    fun `first valid fix only seeds the anchor with zero delta`() {
        val accumulator = FreeformGpsDistanceAccumulator()
        val result = accumulator.accept(fix(1_000))
        assertTrue(result is GpsFixResult.Accepted)
        assertEquals(0.0, (result as GpsFixResult.Accepted).deltaMeters, 0.0)
        assertEquals(0.0, accumulator.distanceMeters, 0.0)
    }

    @Test
    fun `plausible running segments accumulate their exact great-circle length`() {
        val accumulator = FreeformGpsDistanceAccumulator()
        accumulator.accept(fix(0, latOffsetMeters = 0.0))
        val second = accumulator.accept(fix(30_000, latOffsetMeters = 111.195))
        assertTrue(second is GpsFixResult.Accepted)
        assertEquals(111.195, (second as GpsFixResult.Accepted).deltaMeters, 0.5)
        val third = accumulator.accept(fix(60_000, latOffsetMeters = 222.39, lonOffsetMeters = 0.0))
        assertEquals(222.39, accumulator.distanceMeters, 1.0)
        assertTrue((third as GpsFixResult.Accepted).totalMeters > second.totalMeters)
    }

    @Test
    fun `sprint speeds under the human ceiling are counted`() {
        // ~12.4 m/s is elite peak human speed; it must not be rejected.
        val accumulator = FreeformGpsDistanceAccumulator()
        accumulator.accept(fix(0, accuracyMeters = 4.0))
        val result = accumulator.accept(fix(2_000, latOffsetMeters = 25.0, accuracyMeters = 4.0))
        assertTrue(result is GpsFixResult.Accepted)
        assertEquals(25.0, (result as GpsFixResult.Accepted).deltaMeters, 0.5)
    }

    @Test
    fun `non-finite and out-of-range coordinates are rejected without state change`() {
        val accumulator = FreeformGpsDistanceAccumulator()
        accumulator.accept(fix(0))
        val total = accumulator.distanceMeters
        assertRejected(GpsFixRejectionReason.INVALID_COORDINATES, accumulator.accept(fix(1_000, accuracyMeters = Double.NaN).copy(latitudeDegrees = Double.NaN)))
        assertRejected(GpsFixRejectionReason.INVALID_COORDINATES, accumulator.accept(fix(2_000).copy(latitudeDegrees = 91.0)))
        assertRejected(GpsFixRejectionReason.INVALID_COORDINATES, accumulator.accept(fix(3_000).copy(longitudeDegrees = -180.5)))
        assertEquals(total, accumulator.distanceMeters, 0.0)
    }

    @Test
    fun `non-finite or non-positive accuracy is rejected`() {
        val accumulator = FreeformGpsDistanceAccumulator()
        assertRejected(GpsFixRejectionReason.INVALID_ACCURACY, accumulator.accept(fix(0, accuracyMeters = -1.0)))
        assertRejected(GpsFixRejectionReason.INVALID_ACCURACY, accumulator.accept(fix(1_000, accuracyMeters = Double.POSITIVE_INFINITY)))
    }

    @Test
    fun `duplicate and backwards timestamps are rejected`() {
        val accumulator = FreeformGpsDistanceAccumulator()
        accumulator.accept(fix(10_000))
        assertRejected(GpsFixRejectionReason.NON_MONOTONIC_TIMESTAMP, accumulator.accept(fix(10_000)))
        assertRejected(GpsFixRejectionReason.NON_MONOTONIC_TIMESTAMP, accumulator.accept(fix(9_000)))
    }

    @Test
    fun `fixes older than the staleness window relative to now are dropped`() {
        val accumulator = FreeformGpsDistanceAccumulator()
        assertRejected(GpsFixRejectionReason.STALE_FIX, accumulator.accept(fix(0), nowMillis = 6_000))
        // Exactly at the window boundary is still accepted and seeds the anchor.
        assertTrue(accumulator.accept(fix(10_000), nowMillis = 15_000) is GpsFixResult.Accepted)
    }

    @Test
    fun `inaccurate fixes are dropped but still consume their timestamp`() {
        val accumulator = FreeformGpsDistanceAccumulator()
        accumulator.accept(fix(0, accuracyMeters = 5.0))
        assertRejected(GpsFixRejectionReason.INACCURATE_FIX, accumulator.accept(fix(5_000, latOffsetMeters = 50.0, accuracyMeters = 45.0)))
        // Replaying the inaccurate fix's timestamp now fails monotonicity, so it cannot be counted later.
        assertRejected(GpsFixRejectionReason.NON_MONOTONIC_TIMESTAMP, accumulator.accept(fix(5_000, latOffsetMeters = 50.0, accuracyMeters = 5.0)))
        assertEquals(0.0, accumulator.distanceMeters, 0.0)
    }

    @Test
    fun `jitter below the noise floor is held at the anchor and counted once when it leaves the band`() {
        val accumulator = FreeformGpsDistanceAccumulator()
        accumulator.accept(fix(0, accuracyMeters = 2.0))
        assertRejected(GpsFixRejectionReason.JITTER, accumulator.accept(fix(1_000, latOffsetMeters = 1.5, accuracyMeters = 2.0)))
        assertEquals(0.0, accumulator.distanceMeters, 0.0)
        // Cumulative displacement from the (held) anchor leaves the noise band: the whole
        // 6 m leg is counted, so slow movement is never lost.
        val result = accumulator.accept(fix(5_000, latOffsetMeters = 6.0, accuracyMeters = 2.0))
        assertTrue(result is GpsFixResult.Accepted)
        assertEquals(6.0, (result as GpsFixResult.Accepted).deltaMeters, 0.3)
    }

    @Test
    fun `noise that stays inside the accuracy band is not counted`() {
        val accumulator = FreeformGpsDistanceAccumulator()
        accumulator.accept(fix(0, accuracyMeters = 10.0))
        // accuracy 10 m with factor 1.0 -> 10 m floor; +-4 m wobble stays inside the band.
        var timestamp = 1_000L
        var wobble = true
        repeat(20) {
            accumulator.accept(fix(timestamp, latOffsetMeters = if (wobble) 4.0 else -4.0, accuracyMeters = 10.0))
            timestamp += 1_000L
            wobble = !wobble
        }
        assertEquals(0.0, accumulator.distanceMeters, 0.0)
    }

    @Test
    fun `accuracy-scaled floor rejects displacement a poor fix cannot distinguish from noise`() {
        val accumulator = FreeformGpsDistanceAccumulator(ConfigForTests.defaults.copy(minDisplacementMeters = 1.0))
        accumulator.accept(fix(0, accuracyMeters = 10.0))
        // 3 m of displacement with a 10 m accuracy radius is indistinguishable from noise.
        assertRejected(GpsFixRejectionReason.JITTER, accumulator.accept(fix(1_000, latOffsetMeters = 3.0, accuracyMeters = 10.0)))
    }

    @Test
    fun `single implausible jump is rejected and the anchor is kept`() {
        val accumulator = FreeformGpsDistanceAccumulator()
        accumulator.accept(fix(0, latOffsetMeters = 0.0))
        assertRejected(
            GpsFixRejectionReason.IMPROBABLE_JUMP,
            accumulator.accept(fix(1_000, latOffsetMeters = 400.0, accuracyMeters = 5.0)),
        )
        assertEquals(0.0, accumulator.distanceMeters, 0.0)
        // The glitch did not move the anchor: normal running continues to accumulate from it.
        val resumed = accumulator.accept(fix(61_000, latOffsetMeters = 120.0, accuracyMeters = 5.0))
        assertTrue(resumed is GpsFixResult.Accepted)
        assertEquals(120.0, (resumed as GpsFixResult.Accepted).deltaMeters, 0.6)
    }

    @Test
    fun `sustained plausible displaced stream re-anchors without counting the discontinuity`() {
        val accumulator = FreeformGpsDistanceAccumulator()
        accumulator.accept(fix(0, latOffsetMeters = 0.0))
        assertRejected(GpsFixRejectionReason.IMPROBABLE_JUMP, accumulator.accept(fix(1_000, latOffsetMeters = 300.0)))
        // Second fix near the first rejected one: mutually plausible, so re-anchor for free.
        val reanchored = accumulator.accept(fix(2_000, latOffsetMeters = 310.0))
        assertTrue(reanchored is GpsFixResult.Accepted)
        assertEquals(0.0, (reanchored as GpsFixResult.Accepted).deltaMeters, 0.0)
        // From here on the new anchor is the reference point.
        val next = accumulator.accept(fix(6_000, latOffsetMeters = 320.0))
        assertTrue(next is GpsFixResult.Accepted)
        assertEquals(10.0, (next as GpsFixResult.Accepted).deltaMeters, 0.6)
        assertEquals(10.0, accumulator.distanceMeters, 0.6)
    }

    @Test
    fun `checkpoint restore replays stale prior fixes without overcount`() {
        val accumulator = FreeformGpsDistanceAccumulator()
        accumulator.accept(fix(0, latOffsetMeters = 0.0))
        accumulator.accept(fix(30_000, latOffsetMeters = 111.195))
        val checkpoint = accumulator.checkpoint()
        val expectedTotal = accumulator.distanceMeters
        assertTrue(expectedTotal > 0.0)

        val restored = FreeformGpsDistanceAccumulator.restored(checkpoint)
        assertEquals(expectedTotal, restored.distanceMeters, 0.0)
        // Replay of the whole prior stream cannot add anything.
        assertRejected(GpsFixRejectionReason.NON_MONOTONIC_TIMESTAMP, restored.accept(fix(0, latOffsetMeters = 0.0)))
        assertRejected(GpsFixRejectionReason.NON_MONOTONIC_TIMESTAMP, restored.accept(fix(30_000, latOffsetMeters = 111.195)))
        assertEquals(expectedTotal, restored.distanceMeters, 0.0)
        // A genuinely new fix continues from the restored anchor exactly once.
        val continued = restored.accept(fix(60_000, latOffsetMeters = 222.39))
        assertTrue(continued is GpsFixResult.Accepted)
        assertEquals(expectedTotal + 111.195, restored.distanceMeters, 1.0)
        assertRejected(GpsFixRejectionReason.NON_MONOTONIC_TIMESTAMP, restored.accept(fix(60_000, latOffsetMeters = 222.39)))
        assertEquals(expectedTotal + 111.195, restored.distanceMeters, 1.0)
    }

    @Test
    fun `explicit distance initial state without an anchor seeds instead of guessing`() {
        val checkpoint = FreeformGpsDistanceCheckpoint(
            distanceMeters = 1_234.5,
            anchorFix = null,
            lastProcessedTimestampMillis = null,
        )
        val accumulator = FreeformGpsDistanceAccumulator.restored(checkpoint)
        assertEquals(1_234.5, accumulator.distanceMeters, 0.0)
        val seeded = accumulator.accept(fix(0))
        assertTrue(seeded is GpsFixResult.Accepted)
        assertEquals(0.0, (seeded as GpsFixResult.Accepted).deltaMeters, 0.0)
        assertEquals(1_234.5, accumulator.distanceMeters, 0.0)
        accumulator.accept(fix(30_000, latOffsetMeters = 111.195))
        assertEquals(1_345.695, accumulator.distanceMeters, 1.0)
    }

    @Test
    fun `restore rejects corrupt checkpoints`() {
        val accumulator = FreeformGpsDistanceAccumulator()
        assertTrue(
            runCatching { accumulator.restore(FreeformGpsDistanceCheckpoint(Double.NaN, null, null)) }.isFailure,
        )
        assertTrue(
            runCatching { accumulator.restore(FreeformGpsDistanceCheckpoint(-1.0, null, null)) }.isFailure,
        )
        assertTrue(
            runCatching {
                accumulator.restore(
                    FreeformGpsDistanceCheckpoint(10.0, GpsFix(5_000, Double.NaN, 9.0), 5_000),
                )
            }.isFailure,
        )
        // A failed restore leaves the accumulator untouched.
        assertEquals(0.0, accumulator.distanceMeters, 0.0)
    }

    @Test
    fun `accepted result distinguishes seed move and reanchor for movement time`() {
        val accumulator = FreeformGpsDistanceAccumulator()
        val seed = accumulator.accept(fix(0)) as GpsFixResult.Accepted
        assertEquals(GpsFixAcceptance.SEEDED, seed.acceptance)
        assertFalse(seed.isMovementSegment)

        val moved = accumulator.accept(fix(1_000, latOffsetMeters = 10.0)) as GpsFixResult.Accepted
        assertEquals(GpsFixAcceptance.MOVED, moved.acceptance)
        assertEquals(1_000L, moved.deltaMillis)
        assertTrue(moved.isMovementSegment)
    }

    @Test
    fun `identical coordinates measure zero and are rejected as jitter`() {
        val accumulator = FreeformGpsDistanceAccumulator()
        val first = fix(0)
        accumulator.accept(first)
        assertSame(GpsFixRejectionReason.JITTER, (accumulator.accept(first.copy(timestampMillis = 1_000)) as GpsFixResult.Rejected).reason)
    }

    @Test
    fun `haversine is symmetric exact on a meridian and zero for identical points`() {
        val a = fix(0, latOffsetMeters = 0.0)
        val b = fix(0, latOffsetMeters = 111.195)
        assertEquals(0.0, FreeformGpsDistanceAccumulator.distanceMetersBetween(a, a), 1e-9)
        val forward = FreeformGpsDistanceAccumulator.distanceMetersBetween(a, b)
        val backward = FreeformGpsDistanceAccumulator.distanceMetersBetween(b, a)
        assertEquals(forward, backward, 1e-9)
        assertEquals(111.195, forward, 0.01)
    }

    private object ConfigForTests {
        val defaults get() = FreeformGpsDistanceAccumulator.Config()
    }

    private fun assertRejected(expected: GpsFixRejectionReason, result: GpsFixResult) {
        assertTrue("expected $expected but was $result", result is GpsFixResult.Rejected && result.reason == expected)
    }
}
