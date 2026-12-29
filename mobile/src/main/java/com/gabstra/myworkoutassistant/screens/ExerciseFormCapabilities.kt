package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.ProgressionMode
import com.gabstra.myworkoutassistant.shared.workoutcomponents.LoadHistoryPolicy

internal val ExerciseType.usesReps: Boolean
    get() = when (this) {
        ExerciseType.WEIGHT, ExerciseType.BODY_WEIGHT -> true
        ExerciseType.COUNTUP, ExerciseType.COUNTDOWN, ExerciseType.RUNNING -> false
    }

/** Recomputed from the current draft. Hidden controls must not validate or submit their drafts. */
internal class ExerciseFormCapabilities(
    type: ExerciseType,
    hasEquipment: Boolean,
    recurring: Boolean = false,
    cyclingPowerEnabled: Boolean = false,
    loadPolicy: LoadHistoryPolicy = LoadHistoryPolicy.NONE,
    progressionMode: ProgressionMode = ProgressionMode.OFF,
    paired: Boolean = false,
    fromLibrary: Boolean = false,
    nativeWeeklyTrack: Boolean = false,
) {
    val reps = type.usesReps
    val bodyWeight = type == ExerciseType.BODY_WEIGHT
    val equipmentRequired = type == ExerciseType.WEIGHT
    val timer = type.isSideTimer
    val running = type == ExerciseType.RUNNING
    val equipment = reps || timer
    val heartRate = timer || running
    val timedCues = timer || running
    val cyclingPower = timer && cyclingPowerEnabled
    val durationProgression = type == ExerciseType.COUNTDOWN && !recurring
    val pairedSides = type.supportsPairedSides
    val perSideReps = reps && !paired

    val load = reps && hasEquipment
    val weightHistory = recurring && load
    val warmup = load
    val progression = reps && (!recurring || (nativeWeeklyTrack && loadPolicy == LoadHistoryPolicy.LAST_WORKING_LOAD))
    val progressionActive = progression && progressionMode != ProgressionMode.OFF
    val deload = progressionActive
    val loadIncrements = progressionActive && load
    val calibration = load && !(weightHistory && loadPolicy == LoadHistoryPolicy.PRESCRIBED_WEIGHT)
    val advanced = deload || calibration

    // A new library prescription takes definition fields from materializeDefinition.
    // Editing an existing prescription can instead create a variation.
    val editEquipment = equipment && !fromLibrary
    val editMuscles = !fromLibrary
    val editCategory = warmup && !fromLibrary
    val editBodyWeight = bodyWeight && !fromLibrary
}
