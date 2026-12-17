package com.gabstra.myworkoutassistant.data

import android.app.Application
import com.gabstra.myworkoutassistant.shared.workout.recovery.RecoveryStateType
import com.gabstra.myworkoutassistant.shared.workout.recovery.WorkoutRecoveryCheckpoint
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import java.util.UUID

@RunWith(RobolectricTestRunner::class)
@Config(application = Application::class)
class RecoveryActivityTest {
    @Test
    fun timerActivitySurvivesReopeningButNeverOverridesNewHistoryOrForcedCheckpoint() {
        val context = RuntimeEnvironment.getApplication()
        val store = WorkoutRecoveryCheckpointStore(context)
        val base = WorkoutRecoveryCheckpoint(
            workoutId = UUID.randomUUID(), workoutHistoryId = UUID.randomUUID(),
            stateType = RecoveryStateType.REST, exerciseId = UUID.randomUUID(),
            setId = UUID.randomUUID(), setIndex = null, restOrder = 2u,
            setStartEpochMs = null, updatedAtEpochMs = 100L
        )
        store.save(base, synchronous = true)
        store.saveRuntimeSnapshotJson("snapshot", synchronous = true)
        val tick = base.copy(updatedAtEpochMs = 1100L)
        store.saveTimerTick(tick)
        val reopened = WorkoutRecoveryCheckpointStore(context)
        assertEquals(tick, reopened.load())
        assertEquals("snapshot", reopened.loadRuntimeSnapshotJson())

        val forced = base.copy(updatedAtEpochMs = 1200L)
        reopened.save(forced, synchronous = true)
        assertEquals(forced, reopened.load())
        val another = base.copy(workoutHistoryId = UUID.randomUUID())
        reopened.saveTimerTick(another)
        assertEquals(another, reopened.load())
        reopened.clear(synchronous = true)
        assertNull(store.load())
        assertNull(store.loadRuntimeSnapshotJson())
    }
}
