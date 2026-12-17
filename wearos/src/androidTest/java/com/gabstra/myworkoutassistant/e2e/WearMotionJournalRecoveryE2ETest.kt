package com.gabstra.myworkoutassistant.e2e

import com.gabstra.myworkoutassistant.data.MotionChunkJournal
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureChunkFormat
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureJson
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureLabel
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureLabelKind
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureReviewStatus
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSegmentEntity
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSensorConfig
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSessionEntity
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSessionStatus
import com.gabstra.myworkoutassistant.shared.motion.MotionSampleSource
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorSample
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType
import java.io.File
import java.util.UUID
import java.util.zip.GZIPInputStream
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.Test

class WearMotionJournalRecoveryE2ETest : WearBaseE2ETest() {
    private val sessionId = UUID.randomUUID()
    private val segmentId = UUID.randomUUID()
    private val directory get() = File(context.filesDir, "motion_capture/sessions/$sessionId")
    private val db get() = AppDatabase.getDatabase(context)
    private val readings = List(500) { index ->
        MotionSensorSample(
            MotionSensorType.HEART_RATE, 1000L + index, 1000L + index * 1_000_000L,
            3, 70f + index % 20, Float.NaN, Float.NaN, source = MotionSampleSource.WATCH_SENSOR
        )
    }

    override fun prepareAppStateBeforeLaunch() {
        super.prepareAppStateBeforeLaunch()
        val label = MotionCaptureLabel(MotionCaptureLabelKind.TRANSITION, "Freeform")
        runBlocking {
            db.motionCaptureSessionDao().insert(
                MotionCaptureSessionEntity(
                    sessionId, UUID.randomUUID(), null, MotionCaptureSessionStatus.ACTIVE.name,
                    1000L, null, "test", "test", "test", "test", sessionId.toString(),
                    MotionCaptureJson.sensorConfigToJson(MotionCaptureSensorConfig(freeform = true)), "[]"
                )
            )
            db.motionCaptureSegmentDao().insert(
                MotionCaptureSegmentEntity(
                    segmentId, sessionId, 0, 1000L, null, 1000L, null, label.stateName,
                    MotionCaptureJson.labelToJson(label), null, MotionCaptureReviewStatus.PENDING.name, "[]"
                )
            )
        }
        check(directory.mkdirs())
        MotionChunkJournal.create(directory, segmentId, 1).append(readings)
        // Process death after two bytes of the next frame's length prefix.
        MotionChunkJournal.pending(directory).single().appendBytes(byteArrayOf(0, 0))
    }

    @Test
    fun launchRecoversCheckpointBeforeClassifyingFreeformSessionAsEmpty() = runBlocking {
        withTimeout(20_000) {
            while (db.motionCaptureSessionDao().getById(sessionId)?.status == MotionCaptureSessionStatus.ACTIVE.name) {
                delay(100)
            }
        }
        check(db.motionCaptureSessionDao().getById(sessionId)?.status == MotionCaptureSessionStatus.COMPLETED.name)
        val segment = checkNotNull(db.motionCaptureSegmentDao().getById(segmentId))
        check(segment.endedAtEpochMs != null)
        val chunk = MotionCaptureJson.stringListFromJson(segment.chunkFileNamesJson).single()
        val bytes = GZIPInputStream(directory.resolve(chunk).inputStream()).use { it.readBytes() }
        check(MotionCaptureChunkFormat.decode(bytes) == readings)
        check(MotionChunkJournal.pending(directory).isEmpty())
    }
}
