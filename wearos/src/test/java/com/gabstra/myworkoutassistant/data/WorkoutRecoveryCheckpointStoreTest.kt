package com.gabstra.myworkoutassistant.data

import android.content.Context
import android.content.SharedPreferences
import com.gabstra.myworkoutassistant.shared.workout.recovery.RecoveryStateType
import com.gabstra.myworkoutassistant.shared.workout.recovery.WorkoutRecoveryCheckpoint
import io.mockk.every
import io.mockk.mockk
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.UUID

class WorkoutRecoveryCheckpointStoreTest {
    @Test
    fun `synchronous snapshot save reports commit failure`() {
        val context = mockk<Context>()
        val preferences = mockk<SharedPreferences>()
        val editor = mockk<SharedPreferences.Editor>()
        every { context.getSharedPreferences(any(), Context.MODE_PRIVATE) } returns preferences
        every { preferences.edit() } returns editor
        every { editor.putString(any(), any()) } returns editor
        every { editor.commit() } returns false

        val store = WorkoutRecoveryCheckpointStore(context)

        assertFalse(store.saveRuntimeSnapshotJson("snapshot", synchronous = true))
    }

    @Test
    fun `synchronous checkpoint save reports commit failure`() {
        val (store, editor) = createStore()
        every { editor.commit() } returns false

        assertFalse(
            store.save(
                WorkoutRecoveryCheckpoint(
                    workoutId = UUID.randomUUID(),
                    workoutHistoryId = null,
                    stateType = RecoveryStateType.UNKNOWN,
                    exerciseId = null,
                    setId = null,
                    setIndex = null,
                    restOrder = null,
                    setStartEpochMs = null,
                    updatedAtEpochMs = 1L
                ),
                synchronous = true
            )
        )
    }

    @Test
    fun `synchronous snapshot clear reports commit failure`() {
        val (store, editor) = createStore()
        every { editor.commit() } returns false

        assertFalse(store.clearRuntimeSnapshot(synchronous = true))
    }

    @Test
    fun `asynchronous snapshot save schedules apply and succeeds`() {
        val (store, editor) = createStore()
        every { editor.apply() } returns Unit

        assertTrue(store.saveRuntimeSnapshotJson("snapshot"))
    }

    private fun createStore(): Pair<WorkoutRecoveryCheckpointStore, SharedPreferences.Editor> {
        val context = mockk<Context>()
        val preferences = mockk<SharedPreferences>()
        val editor = mockk<SharedPreferences.Editor>()
        every { context.getSharedPreferences(any(), Context.MODE_PRIVATE) } returns preferences
        every { preferences.edit() } returns editor
        every { editor.putString(any(), any()) } returns editor
        every { editor.putBoolean(any(), any()) } returns editor
        every { editor.putInt(any(), any()) } returns editor
        every { editor.putLong(any(), any()) } returns editor
        every { editor.remove(any()) } returns editor
        return WorkoutRecoveryCheckpointStore(context) to editor
    }
}
