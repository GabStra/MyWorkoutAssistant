package com.gabstra.myworkoutassistant.data

import android.content.Context
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureJson
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureMovementSource
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureRunSummary
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSensorConfig
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSessionDao
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSessionEntity
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSessionRecord
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSessionStatus
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType
import com.gabstra.myworkoutassistant.repository.MotionSensorRepository
import io.mockk.coEvery
import io.mockk.every
import io.mockk.mockk
import io.mockk.slot
import io.mockk.coVerify
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Job
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.util.UUID

/**
 * Focused regression for [MotionCaptureCoordinator.checkpointFreeformRunSummary].
 *
 * The checkpoint path only reads/writes the active-session field, the session DAO and the pure
 * config JSON codec, so the coordinator's guardrails (freeform-only, no write after
 * finalization, session pinning, metadata preservation) are pinned directly against a mocked
 * database. Locking itself reuses the existing stopMutex/chunkFlushMutex ordering documented on
 * the method; this test proves the decision table around those locks, not mutex internals.
 */
@RunWith(RobolectricTestRunner::class)
@Config(application = android.app.Application::class)
class MotionCaptureRunSummaryCheckpointTest {

    @Test
    fun `stopping or discarding joins the collector before resetting stillness`() = runTest {
        for (discard in listOf(false, true)) {
            val order = mutableListOf<String>()
            val target = MotionCaptureCoordinator(
                context = mockk<Context>(relaxed = true),
                appDatabase = mockk<AppDatabase>(relaxed = true),
                sensorRepository = mockk<MotionSensorRepository>(relaxed = true),
                scope = this,
                activeWorkoutHistoryIdProvider = { null },
                appVersionProvider = { "test" },
                onStillnessChanged = { order += "reset" },
            )
            val captureJob = launch(start = CoroutineStart.UNDISPATCHED) {
                try { awaitCancellation() } finally { order += "collector stopped" }
            }
            MotionCaptureCoordinator::class.java.getDeclaredField("captureJob").apply {
                isAccessible = true
                set(target, captureJob)
            }
            MotionCaptureCoordinator::class.java.getDeclaredField("lastStillness").apply {
                isAccessible = true
                setBoolean(target, false)
            }
            val finished = if (discard) target.discardFreeformCaptureAndAwaitFinalization()
            else target.stopFreeformCaptureAndAwaitFinalization()
            assertTrue(finished)
            assertEquals(listOf("collector stopped", "reset"), order)
        }
    }

    private val sessionDao: MotionCaptureSessionDao = mockk(relaxed = true)

    private val coordinator = MotionCaptureCoordinator(
        context = mockk<Context>(relaxed = true),
        appDatabase = mockk<AppDatabase>(relaxed = true) {
            every { motionCaptureSessionDao() } returns sessionDao
        },
        sensorRepository = mockk<MotionSensorRepository>(relaxed = true),
        scope = CoroutineScope(Job()),
        activeWorkoutHistoryIdProvider = { null },
        appVersionProvider = { "test" },
    )

    private fun freeformSession(
        id: UUID = UUID.randomUUID(),
        sensorConfig: MotionCaptureSensorConfig = MotionCaptureSensorConfig(
            freeform = true,
            observedSensors = listOf(MotionSensorType.HEART_RATE),
            heartRateSources = listOf("WHOOP"),
        ),
    ) = MotionCaptureSessionRecord(
        id = id,
        workoutId = UUID.randomUUID(),
        workoutHistoryId = null,
        status = MotionCaptureSessionStatus.ACTIVE,
        startedAtEpochMs = 1_000L,
        endedAtEpochMs = null,
        deviceManufacturer = "Test",
        deviceModel = "Watch",
        deviceName = "test-device",
        appVersion = "test",
        sessionDirectoryName = id.toString(),
        sensorConfig = sensorConfig,
        exerciseCandidates = emptyList(),
    )

    private fun setActiveSession(session: MotionCaptureSessionRecord?) {
        val field = MotionCaptureCoordinator::class.java.getDeclaredField("activeSession")
        field.isAccessible = true
        field.set(coordinator, session)
    }

    private fun activeSession(): MotionCaptureSessionRecord? {
        val field = MotionCaptureCoordinator::class.java.getDeclaredField("activeSession")
        field.isAccessible = true
        return field.get(coordinator) as MotionCaptureSessionRecord?
    }

    @Test
    fun `interleaved calorie and distance checkpoints preserve the newest values`() = runTest {
        val session = freeformSession()
        setActiveSession(session)
        assertTrue(coordinator.checkpointFreeformRunSummary(1000.0, 300_000L, session.id))
        assertTrue(coordinator.checkpointFreeformCalories(42, session.id))
        assertTrue(coordinator.checkpointFreeformRunSummary(500.0, 200_000L, session.id))
        assertTrue(coordinator.checkpointFreeformCalories(30, session.id))
        assertEquals(MotionCaptureRunSummary(1000.0, 300_000L), activeSession()?.sensorConfig?.runSummary)
        assertEquals(42, activeSession()?.sensorConfig?.freeformCaloriesKcal)
    }

    @Test
    fun `checkpoint persists run summary and preserves newer heart-rate metadata`() = runTest {
        val session = freeformSession()
        setActiveSession(session)
        val inserted = slot<MotionCaptureSessionEntity>()
        coEvery { sessionDao.insert(capture(inserted)) } returns Unit

        val persisted = coordinator.checkpointFreeformRunSummary(
            totalDistanceMeters = 1234.5,
            durationMillis = 600_000L,
            sessionId = session.id,
        )

        assertTrue(persisted)
        val restoredConfig = MotionCaptureJson.sensorConfigFromJson(inserted.captured.sensorConfigJson)
        assertEquals(
            MotionCaptureRunSummary(totalDistanceMeters = 1234.5, durationMillis = 600_000L),
            restoredConfig.runSummary,
        )
        // Heart-rate metadata observed by the capture stream must survive the checkpoint.
        assertEquals(listOf(MotionSensorType.HEART_RATE), restoredConfig.observedSensors)
        assertEquals(listOf("WHOOP"), restoredConfig.heartRateSources)
        assertEquals(true, restoredConfig.freeform)
        // The in-memory session is advanced so stopCapture finalizes with the checkpoint.
        assertEquals(
            MotionCaptureRunSummary(totalDistanceMeters = 1234.5, durationMillis = 600_000L),
            activeSession()?.sensorConfig?.runSummary,
        )
    }

    @Test
    fun `checkpoint persists confirmed movement time and source`() = runTest {
        val session = freeformSession()
        setActiveSession(session)
        val inserted = slot<MotionCaptureSessionEntity>()
        coEvery { sessionDao.insert(capture(inserted)) } returns Unit

        val persisted = coordinator.checkpointFreeformRunSummary(
            totalDistanceMeters = 1_234.5,
            durationMillis = 600_000L,
            sessionId = session.id,
            movingDurationMillis = 480_000L,
            movementSource = MotionCaptureMovementSource.STEP_DETECTOR,
        )

        assertTrue(persisted)
        val summary = MotionCaptureJson.sensorConfigFromJson(inserted.captured.sensorConfigJson).runSummary
        assertEquals(480_000L, summary?.movingDurationMillis ?: -1L)
        assertEquals(MotionCaptureMovementSource.STEP_DETECTOR, summary?.movementSource)
        assertEquals(480_000L, activeSession()?.sensorConfig?.runSummary?.movingDurationMillis)
    }

    @Test
    fun `moving time can advance after the last gps fix`() = runTest {
        val initial = MotionCaptureRunSummary(
            totalDistanceMeters = 42.0,
            durationMillis = 5_000L,
            movingDurationMillis = 1_000L,
            movementSource = MotionCaptureMovementSource.STEP_DETECTOR,
        )
        val session = freeformSession(
            sensorConfig = MotionCaptureSensorConfig(freeform = true, runSummary = initial),
        )
        setActiveSession(session)
        val inserted = slot<MotionCaptureSessionEntity>()
        coEvery { sessionDao.insert(capture(inserted)) } returns Unit

        assertTrue(
            coordinator.checkpointFreeformRunSummary(
                totalDistanceMeters = 42.0,
                durationMillis = 5_000L,
                sessionId = session.id,
                movingDurationMillis = 1_500L,
                movementSource = MotionCaptureMovementSource.STEP_DETECTOR,
            )
        )
        val summary = MotionCaptureJson.sensorConfigFromJson(inserted.captured.sensorConfigJson).runSummary
        assertEquals(1_500L, summary?.movingDurationMillis ?: -1L)
    }

    @Test
    fun `checkpoint after finalization performs no write`() = runTest {
        setActiveSession(null)

        val persisted = coordinator.checkpointFreeformRunSummary(
            totalDistanceMeters = 10.0,
            durationMillis = 1_000L,
        )

        assertFalse(persisted)
        coVerify(exactly = 0) { sessionDao.insert(any()) }
    }

    @Test
    fun `checkpoint for a stale session id is dropped`() = runTest {
        setActiveSession(freeformSession())

        val persisted = coordinator.checkpointFreeformRunSummary(
            totalDistanceMeters = 10.0,
            durationMillis = 1_000L,
            sessionId = UUID.randomUUID(),
        )

        assertFalse(persisted)
        coVerify(exactly = 0) { sessionDao.insert(any()) }
    }

    @Test
    fun `checkpoint never touches workout sessions`() = runTest {
        val workoutSession = freeformSession(
            sensorConfig = MotionCaptureSensorConfig(freeform = null),
        )
        setActiveSession(workoutSession)

        val persisted = coordinator.checkpointFreeformRunSummary(
            totalDistanceMeters = 10.0,
            durationMillis = 1_000L,
            sessionId = workoutSession.id,
        )

        assertFalse(persisted)
        coVerify(exactly = 0) { sessionDao.insert(any()) }
    }

    @Test
    fun `unchanged summary is a no-op success`() = runTest {
        val summary = MotionCaptureRunSummary(totalDistanceMeters = 42.0, durationMillis = 5_000L)
        val session = freeformSession(
            sensorConfig = MotionCaptureSensorConfig(freeform = true, runSummary = summary),
        )
        setActiveSession(session)

        assertTrue(
            coordinator.checkpointFreeformRunSummary(
                totalDistanceMeters = 42.0,
                durationMillis = 5_000L,
                sessionId = session.id,
            )
        )
        coVerify(exactly = 0) { sessionDao.insert(any()) }
    }
}
