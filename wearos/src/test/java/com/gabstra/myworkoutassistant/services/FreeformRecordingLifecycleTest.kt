package com.gabstra.myworkoutassistant.services

import com.gabstra.myworkoutassistant.data.FreeformHeartRateSource
import com.gabstra.myworkoutassistant.data.resolveDiscardTargetSessionId
import com.gabstra.myworkoutassistant.repository.MeasureMessageSensor
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorSample
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.UUID

/**
 * Regression coverage for the start/stop ownership decisions the recording service performs under
 * its state-transition lock. The functions are pure so the losing side of a race is explicit.
 */
class FreeformRecordingLifecycleTest {

    @Test
    fun `recording transition only applies while still starting`() {
        val startedAt = 1_700_000_000_000L
        val recorded = FreeformRecordingState(
            status = FreeformRecordingStatus.STARTING,
            heartRateSelected = true,
        ).startingToRecording(
            startedAtEpochMs = startedAt,
            nowEpochMs = 1_700_000_009_000L,
        )

        assertNotNull(recorded)
        assertEquals(FreeformRecordingStatus.RECORDING, recorded?.status)
        assertEquals(startedAt, recorded?.startedAtEpochMs)
        assertTrue(recorded?.heartRateSelected == true)

        val fallback = FreeformRecordingState(
            status = FreeformRecordingStatus.STARTING,
        ).startingToRecording(startedAtEpochMs = null, nowEpochMs = 123L)
        assertEquals(123L, fallback?.startedAtEpochMs)
    }

    @Test
    fun `stop that wins during starting cannot be revived by a late capture`() {
        val stopping = FreeformRecordingState(
            status = FreeformRecordingStatus.STARTING,
        ).toStopping(knownStartedAtEpochMs = null)

        assertNotNull(stopping)
        assertEquals(FreeformRecordingStatus.STOPPING, stopping?.status)
        assertNull(
            "the late start attempt must not overwrite STOPPING",
            stopping?.startingToRecording(
                startedAtEpochMs = 42L,
                nowEpochMs = 100L,
            )
        )
        assertNull(
            stopping?.copy(status = FreeformRecordingStatus.SAVED)?.startingToRecording(
                startedAtEpochMs = 42L,
                nowEpochMs = 100L,
            )
        )
    }

    @Test
    fun `stopping preserves a known start timestamp for the saved confirmation`() {
        val knownStart = 1_700_000_000_000L
        val stopping = FreeformRecordingState(
            status = FreeformRecordingStatus.STARTING,
        ).toStopping(knownStartedAtEpochMs = knownStart)

        assertEquals(knownStart, stopping?.startedAtEpochMs)

        val alreadyTimed = FreeformRecordingState(
            status = FreeformRecordingStatus.RECORDING,
            startedAtEpochMs = knownStart,
        ).toStopping(knownStartedAtEpochMs = null)

        assertEquals(knownStart, alreadyTimed?.startedAtEpochMs)
    }

    @Test
    fun `inactive states cannot begin a stop but a failed stop can retry`() {
        assertNull(FreeformRecordingState().toStopping(null))
        assertNull(
            FreeformRecordingState(status = FreeformRecordingStatus.SAVED).toStopping(null)
        )
        assertNull(
            FreeformRecordingState(
                status = FreeformRecordingStatus.FAILED,
                failure = FreeformRecordingFailure.START_FAILED,
            ).toStopping(null)
        )

        val retry = FreeformRecordingState(
            status = FreeformRecordingStatus.FAILED,
            failure = FreeformRecordingFailure.STOP_FAILED,
        ).toStopping(knownStartedAtEpochMs = 7L)

        assertEquals(FreeformRecordingStatus.STOPPING, retry?.status)
        assertNull(retry?.failure)
        assertEquals(7L, retry?.startedAtEpochMs)
    }

    @Test
    fun `live indicator keeps an explicit available source and never averages sources`() {
        val enabled = setOf(
            FreeformHeartRateSource.WATCH_SENSOR,
            FreeformHeartRateSource.POLAR_BLE,
        )
        val available = enabled

        assertEquals(
            FreeformHeartRateSource.POLAR_BLE,
            chooseActiveHeartRateSource(
                enabled = enabled,
                available = available,
                preferred = FreeformHeartRateSource.POLAR_BLE,
            ),
        )
    }

    @Test
    fun `live indicator falls back to an available enabled source when the preferred is missing`() {
        val enabled = setOf(
            FreeformHeartRateSource.POLAR_BLE,
            FreeformHeartRateSource.WATCH_SENSOR,
        )

        assertEquals(
            FreeformHeartRateSource.WATCH_SENSOR,
            chooseActiveHeartRateSource(
                enabled = enabled,
                available = setOf(FreeformHeartRateSource.WATCH_SENSOR),
                preferred = FreeformHeartRateSource.POLAR_BLE,
            ),
        )
    }

    @Test
    fun `live indicator keeps an enabled source visible when none are available`() {
        assertEquals(
            FreeformHeartRateSource.WATCH_SENSOR,
            chooseActiveHeartRateSource(
                enabled = setOf(FreeformHeartRateSource.WATCH_SENSOR),
                available = emptySet(),
                preferred = null,
            ),
        )
        assertNull(
            chooseActiveHeartRateSource(
                enabled = emptySet(),
                available = emptySet(),
                preferred = null,
            )
        )
    }

    @Test
    fun `warm-up sample is clamped so it never predates the session start`() {
        val sessionStart = 1_700_000_100_000L
        val warmUp = MotionSensorSample(
            sensorType = MotionSensorType.HEART_RATE,
            epochTimeMs = sessionStart - 2_000L,
            elapsedRealtimeNanos = 5_000L,
            accuracy = 0,
            x = 70f,
            y = 0f,
            z = 0f,
        )

        val clamped = clampWarmUpSampleToSessionStart(
            sample = warmUp,
            sessionStartEpochMs = sessionStart,
            nowElapsedNanos = 9_000L,
        )

        assertEquals(sessionStart, clamped.epochTimeMs)
        assertEquals(9_000L, clamped.elapsedRealtimeNanos)
        assertEquals(70f, clamped.x)
    }

    @Test
    fun `in-session sample keeps its own timestamps`() {
        val sample = MotionSensorSample(
            sensorType = MotionSensorType.HEART_RATE,
            epochTimeMs = 1_700_000_200_000L,
            elapsedRealtimeNanos = 12_000L,
            accuracy = 0,
            x = 72f,
            y = 0f,
            z = 0f,
        )

        assertEquals(
            sample,
            clampWarmUpSampleToSessionStart(
                sample = sample,
                sessionStartEpochMs = 1_700_000_100_000L,
                nowElapsedNanos = 20_000L,
            ),
        )
    }

    @Test
    fun `selecting the live source publishes its label status and bpm without dropping others`() {
        val watch = FreeformHeartRateSource.WATCH_SENSOR
        val polar = FreeformHeartRateSource.POLAR_BLE
        val state = FreeformRecordingState(
            status = FreeformRecordingStatus.RECORDING,
            heartRateSelected = true,
            heartRateSource = watch,
            heartRateSources = setOf(watch, polar),
            heartRateSourceStates = mapOf(
                watch to FreeformHeartRateSourceState(
                    source = watch,
                    available = true,
                    collecting = true,
                    status = FreeformHeartRateStatus.STREAMING,
                    bpm = 128,
                ),
                polar to FreeformHeartRateSourceState(
                    source = polar,
                    available = true,
                    collecting = true,
                    status = FreeformHeartRateStatus.CONNECTING,
                    message = "Polar H10 connecting",
                ),
            ),
            heartRateBpmBySource = mapOf(watch to 128, polar to 91),
        )

        val selected = state.withSelectedLiveHeartRateSource(
            source = polar,
            bpmBySource = mapOf(watch to 128, polar to 91),
        )

        assertNotNull(selected)
        assertEquals(polar, selected?.heartRateSource)
        assertEquals(FreeformHeartRateStatus.CONNECTING, selected?.heartRateStatus)
        assertEquals("Polar H10 connecting", selected?.heartRateStatusMessage)
        assertEquals(91, selected?.heartRateBpmBySource?.get(polar))
        assertEquals(
            "selecting one live stream must not drop the other source's signal",
            128,
            selected?.heartRateBpmBySource?.get(watch),
        )
    }

    @Test
    fun `selecting a source outside the session snapshot is rejected`() {
        val state = FreeformRecordingState(
            status = FreeformRecordingStatus.RECORDING,
            heartRateSources = setOf(FreeformHeartRateSource.WATCH_SENSOR),
        )

        assertNull(
            state.withSelectedLiveHeartRateSource(
                source = FreeformHeartRateSource.POLAR_BLE,
                bpmBySource = emptyMap(),
            )
        )
    }

    @Test
    fun selectedStrapResumesAfterDropWhileWatchKeepsStreaming() {
        val watch = FreeformHeartRateSource.WATCH_SENSOR
        val strap = FreeformHeartRateSource.POLAR_BLE
        val sources = setOf(watch, strap)
        var state = FreeformRecordingState(
            status = FreeformRecordingStatus.RECORDING,
            heartRateSource = strap,
            heartRateSources = sources,
            heartRateSourceStates = sources.associateWith {
                FreeformHeartRateSourceState(
                    source = it, available = true, collecting = true,
                    status = FreeformHeartRateStatus.STREAMING,
                )
            },
        )
        fun update(status: FreeformHeartRateStatus, bpm: Int) {
            state = state.withHeartRateSourceStateUpdate(
                strap, mapOf(watch to 92, strap to bpm), state.heartRateSource,
            ) { it.copy(status = status) }!!
            assertEquals(strap, state.heartRateSource)
        }
        update(FreeformHeartRateStatus.DISCONNECTED, 120)
        assertEquals(0, state.freeformIndicatorBpm())
        update(FreeformHeartRateStatus.CONNECTING, 120)
        assertEquals(0, state.freeformIndicatorBpm())
        update(FreeformHeartRateStatus.STREAMING, 132)
        assertEquals(132, state.freeformIndicatorBpm())
    }

    @Test
    fun `calorie section is only live when the selected source is streaming`() {
        val watch = FreeformHeartRateSource.WATCH_SENSOR
        val polar = FreeformHeartRateSource.POLAR_BLE
        val recording = FreeformRecordingState(
            status = FreeformRecordingStatus.RECORDING,
            heartRateSource = polar,
            heartRateSources = setOf(watch, polar),
            calorieEstimateAvailable = true,
            heartRateSourceStates = mapOf(
                watch to FreeformHeartRateSourceState(
                    source = watch,
                    available = true,
                    collecting = true,
                    status = FreeformHeartRateStatus.STREAMING,
                ),
                polar to FreeformHeartRateSourceState(
                    source = polar,
                    available = true,
                    collecting = true,
                    status = FreeformHeartRateStatus.CONNECTING,
                ),
            ),
        )

        assertEquals(
            "another source streaming must not unlock the selected source's calories",
            false,
            recording.isCalorieSourceStreaming(),
        )
        assertTrue(
            recording.copy(
                heartRateSourceStates = recording.heartRateSourceStates +
                    (polar to recording.heartRateSourceStates.getValue(polar).copy(
                        status = FreeformHeartRateStatus.STREAMING,
                    )),
            ).isCalorieSourceStreaming(),
        )
        assertEquals(
            "a validated profile is still required",
            false,
            recording.copy(calorieEstimateAvailable = false)
                .copy(
                    heartRateSourceStates = recording.heartRateSourceStates +
                        (polar to recording.heartRateSourceStates.getValue(polar).copy(
                            status = FreeformHeartRateStatus.STREAMING,
                        )),
                )
                .let { it.isCalorieSourceStreaming() && it.calorieEstimateAvailable },
        )
    }

    @Test
    fun `terminal outcome cannot overwrite a discarded recording`() {
        val recording = FreeformRecordingState(status = FreeformRecordingStatus.RECORDING)
        assertTrue(recording.canPublishTerminalOutcome(discardRequested = false))
        assertTrue(
            "a discard intent must win over a concurrent stop's terminal publish",
            !recording.canPublishTerminalOutcome(discardRequested = true),
        )
        assertTrue(
            !recording.copy(discardInProgress = true)
                .canPublishTerminalOutcome(discardRequested = false),
        )
        assertTrue(
            !FreeformRecordingState(status = FreeformRecordingStatus.IDLE, discarded = true)
                .canPublishTerminalOutcome(discardRequested = false),
        )
    }

    @Test
    fun `discard after a racing stop targets the finalized session`() {
        val finalized = UUID.randomUUID()

        assertEquals(
            finalized,
            resolveDiscardTargetSessionId(
                observedSessionId = null,
                lastFinalizedFreeformSessionId = finalized,
            ),
        )
        val observed = UUID.randomUUID()
        assertEquals(
            observed,
            resolveDiscardTargetSessionId(
                observedSessionId = observed,
                lastFinalizedFreeformSessionId = finalized,
            ),
        )
        assertNull(
            resolveDiscardTargetSessionId(
                observedSessionId = null,
                lastFinalizedFreeformSessionId = null,
            )
        )
    }

    @Test
    fun `simulated sensor readings drive the state-owned freeform indicator`() {
        val watch = FreeformHeartRateSource.WATCH_SENSOR
        var state = FreeformRecordingState(
            status = FreeformRecordingStatus.RECORDING,
            heartRateSelected = true,
            heartRateSource = watch,
            heartRateSources = setOf(watch),
            heartRateCollecting = true,
            heartRateSourceStates = mapOf(
                watch to FreeformHeartRateSourceState(
                    source = watch,
                    available = true,
                    collecting = true,
                    status = FreeformHeartRateStatus.PREPARING,
                ),
            ),
        )
        assertEquals("preparing must not expose a numeric rate", 0, state.freeformIndicatorBpm())

        // The producer accepts a deterministic reading and records it on the state snapshot the
        // same way the live collector does.
        val reading = MeasureMessageSensor.MeasureData(bpm = 142)
        assertTrue(FreeformHeartRateSampleMapper.isUsableReading(reading))
        val mapped = FreeformHeartRateSampleMapper.toSample(
            sample = reading,
            source = watch,
            timeBase = HeartRateTimeBase(
                epochAtAnchorMs = 1_700_000_000_000L,
                elapsedAtAnchorNanos = 5_000_000_000L,
            ),
            arrivalEpochMs = 1_700_000_010_000L,
            arrivalElapsedNanos = 15_000_000_000L,
            previousElapsedNanos = null,
        )
        assertEquals(142f, mapped?.x)

        state = state.withHeartRateSourceStateUpdate(
            source = watch,
            bpmBySource = state.heartRateBpmBySource + (watch to reading.bpm),
            preferredSource = watch,
        ) { current ->
            current.copy(
                available = true,
                collecting = true,
                status = FreeformHeartRateStatus.STREAMING,
                bpm = reading.bpm,
                hasProducedSample = true,
            )
        }!!
        assertEquals(FreeformHeartRateStatus.STREAMING, state.heartRateStatus)
        assertEquals(142, state.heartRateBpmBySource[watch])
        assertEquals(142, state.selectedFreeformHeartRateBpm())
        assertEquals(142, state.freeformIndicatorBpm())

        // The service retains the last numeric value across a drop, but the ring must return to
        // its disconnected state rather than display the stale reading.
        state = state.withHeartRateSourceStateUpdate(
            source = watch,
            bpmBySource = state.heartRateBpmBySource,
            preferredSource = watch,
        ) { current -> current.copy(status = FreeformHeartRateStatus.DISCONNECTED) }!!
        assertEquals(142, state.heartRateBpmBySource[watch])
        assertNull(state.selectedFreeformHeartRateBpm())
        assertEquals(0, state.freeformIndicatorBpm())

        // An implausible reading never reaches the state reducer.
        assertTrue(!FreeformHeartRateSampleMapper.isUsableReading(MeasureMessageSensor.MeasureData(bpm = 0)))
    }

}
