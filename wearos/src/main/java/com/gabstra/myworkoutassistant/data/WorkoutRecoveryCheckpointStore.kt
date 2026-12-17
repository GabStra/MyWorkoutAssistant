package com.gabstra.myworkoutassistant.data

import android.content.Context
import android.content.SharedPreferences
import androidx.core.content.edit
import com.gabstra.myworkoutassistant.shared.workout.recovery.RecoveryStateType
import com.gabstra.myworkoutassistant.shared.workout.recovery.WorkoutRecoveryCheckpoint
import java.util.UUID

internal class WorkoutRecoveryCheckpointStore(context: Context) {
    private val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    // Timer-only ticks refresh the recovery prompt's activity cutoff. Keep this tiny
    // write separate from the (potentially large) serialized state machine.
    private val activity = context.getSharedPreferences("workout_recovery_activity", Context.MODE_PRIVATE)

    // A dismissal belongs to a history, not to the single replaceable checkpoint.
    fun isDismissed(profile: String, historyId: UUID): Boolean =
        prefs.getBoolean("dismissed:$profile:$historyId", false)

    fun setDismissed(profile: String, historyId: UUID, dismissed: Boolean) {
        val key = "dismissed:$profile:$historyId"
        prefs.edit {
            if (dismissed) putBoolean(key, true) else remove(key)
        }
    }

    fun save(checkpoint: WorkoutRecoveryCheckpoint, synchronous: Boolean = false): Boolean {
        return persist(synchronous) {
            putString(KEY_WORKOUT_ID, checkpoint.workoutId.toString())
            putString(KEY_WORKOUT_HISTORY_ID, checkpoint.workoutHistoryId?.toString())
            putString(KEY_STATE_TYPE, checkpoint.stateType.name)
            putBoolean(KEY_IS_CALIBRATION_SET_EXECUTION, checkpoint.isCalibrationSetExecution)
            putString(KEY_EXERCISE_ID, checkpoint.exerciseId?.toString())
            putString(KEY_SET_ID, checkpoint.setId?.toString())
            putInt(KEY_SET_INDEX, checkpoint.setIndex?.toInt() ?: -1)
            putInt(KEY_REST_ORDER, checkpoint.restOrder?.toInt() ?: -1)
            putLong(KEY_SET_START_EPOCH_MS, checkpoint.setStartEpochMs ?: -1L)
            putLong(KEY_UPDATED_AT, checkpoint.updatedAtEpochMs)
        }
    }

    fun saveTimerTick(checkpoint: WorkoutRecoveryCheckpoint) {
        val base = loadBase()
        if (base == null || base.copy(updatedAtEpochMs = checkpoint.updatedAtEpochMs) != checkpoint) {
            save(checkpoint)
            return
        }
        activity.edit {
            putString(KEY_BASE, base.activityKey())
            putLong(KEY_UPDATED_AT, checkpoint.updatedAtEpochMs)
        }
    }

    // A stale or interrupted sidecar write must never refresh a different checkpoint.
    private fun WorkoutRecoveryCheckpoint.activityKey(): String =
        "$workoutId:$workoutHistoryId:$updatedAtEpochMs"

    fun load(): WorkoutRecoveryCheckpoint? {
        val base = loadBase() ?: return null
        val tick = activity.all
        if (tick[KEY_BASE] != base.activityKey()) return base
        val updatedAt = tick[KEY_UPDATED_AT] as? Long ?: return base
        return base.copy(updatedAtEpochMs = updatedAt)
    }

    private fun loadBase(): WorkoutRecoveryCheckpoint? {
        val workoutId = prefs.getString(KEY_WORKOUT_ID, null)?.toUuidOrNull() ?: return null
        val historyId = prefs.getString(KEY_WORKOUT_HISTORY_ID, null)?.toUuidOrNull()
        val stateType = prefs.getString(KEY_STATE_TYPE, null)
            ?.let { runCatching { RecoveryStateType.valueOf(it) }.getOrNull() }
            ?: RecoveryStateType.UNKNOWN
        val isCalibrationSetExecution = prefs.getBoolean(KEY_IS_CALIBRATION_SET_EXECUTION, false)
        val exerciseId = prefs.getString(KEY_EXERCISE_ID, null)?.toUuidOrNull()
        val setId = prefs.getString(KEY_SET_ID, null)?.toUuidOrNull()
        val setIndex = prefs.getInt(KEY_SET_INDEX, -1).takeIf { it >= 0 }?.toUInt()
        val restOrder = prefs.getInt(KEY_REST_ORDER, -1).takeIf { it >= 0 }?.toUInt()
        val setStartEpochMs = prefs.getLong(KEY_SET_START_EPOCH_MS, -1L).takeIf { it >= 0L }
        val updatedAt = prefs.getLong(KEY_UPDATED_AT, 0L)

        return WorkoutRecoveryCheckpoint(
            workoutId = workoutId,
            workoutHistoryId = historyId,
            stateType = stateType,
            isCalibrationSetExecution = isCalibrationSetExecution,
            exerciseId = exerciseId,
            setId = setId,
            setIndex = setIndex,
            restOrder = restOrder,
            setStartEpochMs = setStartEpochMs,
            updatedAtEpochMs = updatedAt
        )
    }

    fun clear(synchronous: Boolean = false) {
        prefs.edit(commit = synchronous) {
            remove(KEY_WORKOUT_ID)
            remove(KEY_WORKOUT_HISTORY_ID)
            remove(KEY_STATE_TYPE)
            remove(KEY_IS_CALIBRATION_SET_EXECUTION)
            remove(KEY_EXERCISE_ID)
            remove(KEY_SET_ID)
            remove(KEY_SET_INDEX)
            remove(KEY_REST_ORDER)
            remove(KEY_SET_START_EPOCH_MS)
            remove(KEY_UPDATED_AT)
            remove(KEY_RUNTIME_SNAPSHOT_JSON)
        }
        activity.edit(commit = synchronous) { clear() }
    }

    fun saveRuntimeSnapshotJson(snapshotJson: String, synchronous: Boolean = false): Boolean {
        return persist(synchronous) {
            putString(KEY_RUNTIME_SNAPSHOT_JSON, snapshotJson)
        }
    }

    fun loadRuntimeSnapshotJson(): String? {
        return prefs.getString(KEY_RUNTIME_SNAPSHOT_JSON, null)
    }

    fun clearRuntimeSnapshot(synchronous: Boolean = false): Boolean {
        return persist(synchronous) {
            remove(KEY_RUNTIME_SNAPSHOT_JSON)
        }
    }

    private inline fun persist(
        synchronous: Boolean,
        action: SharedPreferences.Editor.() -> Unit
    ): Boolean {
        val editor = prefs.edit()
        editor.action()
        return if (synchronous) editor.commit() else {
            editor.apply()
            true
        }
    }

    private fun String.toUuidOrNull(): UUID? = runCatching { UUID.fromString(this) }.getOrNull()

    private companion object {
        const val PREFS_NAME = "workout_recovery_checkpoint"
        const val KEY_WORKOUT_ID = "workoutId"
        const val KEY_WORKOUT_HISTORY_ID = "workoutHistoryId"
        const val KEY_STATE_TYPE = "stateType"
        const val KEY_IS_CALIBRATION_SET_EXECUTION = "isCalibrationSetExecution"
        const val KEY_EXERCISE_ID = "exerciseId"
        const val KEY_SET_ID = "setId"
        const val KEY_SET_INDEX = "setIndex"
        const val KEY_REST_ORDER = "restOrder"
        const val KEY_SET_START_EPOCH_MS = "setStartEpochMs"
        const val KEY_BASE = "base"
        const val KEY_UPDATED_AT = "updatedAt"
        const val KEY_RUNTIME_SNAPSHOT_JSON = "runtimeSnapshotJson"
    }
}
