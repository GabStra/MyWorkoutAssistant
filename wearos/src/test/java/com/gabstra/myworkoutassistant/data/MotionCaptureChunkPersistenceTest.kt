package com.gabstra.myworkoutassistant.data

import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSessionStatus
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorSample
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * Regression coverage for the freeform chunk writer and crash recovery. The coordinator itself is
 * Android-bound, so the ownership and recovery decisions are pinned through their pure helpers.
 */
class MotionCaptureChunkPersistenceTest {

    private fun heartRateSample(
        epochTimeMs: Long,
        elapsedRealtimeNanos: Long,
        bpm: Float = 70f,
    ) = MotionSensorSample(
        sensorType = MotionSensorType.HEART_RATE,
        epochTimeMs = epochTimeMs,
        elapsedRealtimeNanos = elapsedRealtimeNanos,
        accuracy = 1,
        x = bpm,
        y = 0f,
        z = 0f,
    )

    @Test
    fun `samples appended during a flush stay buffered for the next chunk`() {
        val buffer = PendingSampleBuffer()
        val first = heartRateSample(epochTimeMs = 1_000L, elapsedRealtimeNanos = 1_000_000L)
        val second = heartRateSample(epochTimeMs = 2_000L, elapsedRealtimeNanos = 2_000_000L)
        buffer.add(first)
        buffer.add(second)

        val inFlightSnapshot = buffer.snapshot()
        val appendedDuringWrite =
            heartRateSample(epochTimeMs = 3_000L, elapsedRealtimeNanos = 3_000_000L)
        buffer.add(appendedDuringWrite)

        assertTrue(buffer.commit(inFlightSnapshot))
        assertEquals(1, buffer.size)
        assertEquals(listOf(appendedDuringWrite), buffer.snapshot())
    }

    @Test
    fun `a stale snapshot cannot erase newer buffered samples`() {
        val buffer = PendingSampleBuffer()
        buffer.add(heartRateSample(epochTimeMs = 1_000L, elapsedRealtimeNanos = 1_000_000L))
        val staleSnapshot = buffer.snapshot()

        buffer.clear()
        val replacement = heartRateSample(epochTimeMs = 2_000L, elapsedRealtimeNanos = 2_000_000L)
        buffer.add(replacement)

        assertFalse(buffer.commit(staleSnapshot))
        assertEquals(listOf(replacement), buffer.snapshot())
    }

    @Test
    fun `heart rate only buffer checkpoints on elapsed time and preserves samples`() {
        val buffer = PendingSampleBuffer()
        val samples = (0..30).map { index ->
            heartRateSample(
                epochTimeMs = 1_700_000_000_000L + index * 1_000L,
                // One heart-rate sample per second: 1 s == 1_000_000_000 ns.
                elapsedRealtimeNanos = 5_000_000_000L + index * 1_000_000_000L,
                bpm = 70f + index,
            )
        }

        samples.forEachIndexed { index, sample ->
            buffer.add(sample)
            val reachedThirtySeconds = index == samples.lastIndex
            assertEquals(
                "checkpoint at index $index",
                reachedThirtySeconds,
                buffer.shouldCheckpoint(chunkSampleCount = 500),
            )
        }
        assertEquals(samples, buffer.snapshot())
    }

    @Test
    fun `sample count threshold still checkpoints immediately`() {
        val buffer = PendingSampleBuffer()
        buffer.add(heartRateSample(epochTimeMs = 1_000L, elapsedRealtimeNanos = 1_000_000L))

        assertTrue(buffer.shouldCheckpoint(chunkSampleCount = 1))
    }

    @Test
    fun `recovery abandons an interrupted freeform session with no persisted chunk`() {
        assertEquals(
            MotionCaptureSessionStatus.ABANDONED,
            interruptedFreeformRecoveryStatus(hasPersistedChunks = false),
        )
        assertEquals(
            MotionCaptureSessionStatus.COMPLETED,
            interruptedFreeformRecoveryStatus(hasPersistedChunks = true),
        )
    }

    @Test
    fun `chunk data detection ignores partial writes and event files`() {
        assertTrue(isChunkDataFile("chunk_00001.bin"))
        assertTrue(isChunkDataFile("chunk_00001.bin.gz"))
        // Legacy v1 chunks are still recognized so recovery does not abandon their sessions.
        assertTrue(isChunkDataFile("chunk_00001.csv"))
        assertTrue(isChunkDataFile("chunk_00001.csv.gz"))
        assertFalse(isChunkDataFile("chunk_00001.bin.tmp"))
        assertFalse(isChunkDataFile("events.csv"))
    }
}
