package com.gabstra.myworkoutassistant.data

import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureChunkFormat
import com.gabstra.myworkoutassistant.shared.motion.MotionSampleSource
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorSample
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.io.RandomAccessFile
import java.util.UUID
import java.util.zip.GZIPInputStream

class MotionChunkJournalTest {
    @get:Rule val folder = TemporaryFolder()

    private val segment = UUID.randomUUID()
    private fun samples(start: Int) = List(500) { offset ->
        val i = start + offset
        MotionSensorSample(
            sensorType = if (i % 2 == 0) MotionSensorType.ROTATION_VECTOR else MotionSensorType.HEART_RATE,
            epochTimeMs = 1_700_000_000_000L + i * 10L,
            elapsedRealtimeNanos = 123_456_789L + i * 10_000_000L - (i % 3) * 16_000_000L,
            accuracy = i % 4,
            x = i * 0.1f, y = -0.0f, z = -i.toFloat(), w = if (i % 2 == 0) 0.7f else null,
            source = if (i % 2 == 0) MotionSampleSource.UNSPECIFIED else MotionSampleSource.POLAR_BLE
        )
    }

    private fun contents(journal: MotionChunkJournal): ByteArray =
        GZIPInputStream(File(folder.root, journal.chunkName).inputStream()).use { it.readBytes() }

    @Test
    fun fullRecordingAndCrashReplayPublishTheSameLosslessChunk() {
        val journal = MotionChunkJournal.create(folder.root, segment, 1)
        val expected = (0 until 8).flatMap { samples(it * 500).also(journal::append) }
        assertTrue(journal.full)
        journal.publish()
        val published = contents(journal)
        assertEquals(expected, MotionCaptureChunkFormat.decode(published))

        // Process death after rename but before the reference was committed.
        val replay = MotionChunkJournal.recover(MotionChunkJournal.pending(folder.root).single())
        assertEquals(segment, replay.segmentId)
        assertEquals(journal.chunkName, replay.chunkName)
        replay.publish()
        assertArrayEquals(published, contents(replay))
        replay.retire()
        assertTrue(MotionChunkJournal.pending(folder.root).isEmpty())
    }

    @Test
    fun tornFinalAppendKeepsAllPreviouslyCommittedSamples() {
        val journal = MotionChunkJournal.create(folder.root, segment, 2)
        val first = samples(0)
        journal.append(first)
        val file = MotionChunkJournal.pending(folder.root).single()
        val boundary = file.length()
        journal.append(samples(500))
        for (size in listOf(file.length() - 1, boundary + 4, boundary + 2, boundary)) {
            RandomAccessFile(file, "rw").use { it.setLength(size) }
            val recovered = MotionChunkJournal.recover(file)
            recovered.publish()
            assertEquals(first, MotionCaptureChunkFormat.decode(contents(recovered)))
        }
    }

    @Test
    fun failedPublicationLeavesTheJournalForRetry() {
        val journal = MotionChunkJournal.create(folder.root, segment, 3)
        val expected = samples(0)
        journal.append(expected)
        val blocked = File(folder.root, journal.chunkName)
        assertTrue(blocked.mkdir())
        assertTrue(runCatching { journal.publish() }.isFailure)
        assertFalse(blocked.isFile)
        assertTrue(blocked.delete())
        val recovered = MotionChunkJournal.recover(MotionChunkJournal.pending(folder.root).single())
        recovered.publish()
        assertEquals(expected, MotionCaptureChunkFormat.decode(contents(recovered)))
    }
}
