package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.SetType
import com.gabstra.myworkoutassistant.shared.equipments.CardioMachine
import com.gabstra.myworkoutassistant.shared.equipments.WeightLoadedEquipment
import com.gabstra.myworkoutassistant.shared.equipments.isCompatibleWith
import com.gabstra.myworkoutassistant.shared.getSetTypeFromSet
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.Set
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.sets.WeightedEffortSet
import com.gabstra.myworkoutassistant.shared.utils.CalibrationHelper
import com.gabstra.myworkoutassistant.shared.workout.progression.durationProgressionSet
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.LoadHistoryPolicy

internal class SetFormCapabilities(
    private val exercise: Exercise,
    private val original: Set?,
    equipment: WeightLoadedEquipment?,
) {
    val type = when (exercise.exerciseType) {
        ExerciseType.WEIGHT -> SetType.WEIGHT_SET
        ExerciseType.BODY_WEIGHT -> SetType.BODY_WEIGHT_SET
        ExerciseType.COUNTUP -> SetType.COUNTUP_SET
        ExerciseType.COUNTDOWN -> SetType.COUNTDOWN_SET
        ExerciseType.RUNNING -> SetType.RUNNING_SET
    }
    val loadEquipment = equipment?.takeIf {
        it.isCompatibleWith(exercise.exerciseType) && it !is CardioMachine
    }
    val canAddRest = exercise.sets.count { it !is RestSet } >= 2
    val notesOnly = original is WeightedEffortSet && type == SetType.COUNTUP_SET
    val unavailableReason = when {
        type == SetType.RUNNING_SET -> R.string.loc_scr_running_sets_managed
        original is RestSet || (original != null && !notesOnly && getSetTypeFromSet(original) != type) ->
            R.string.set_form_incompatible
        type == SetType.WEIGHT_SET && loadEquipment == null -> R.string.loc_scr_add_equipment_before_weight_set
        else -> null
    }

    val canAddSet = unavailableReason == null
    val inheritCue = !exercise.shortCue.isNullOrBlank()
    val inheritNote = (exercise.placementNotes ?: exercise.notes).isNotBlank()
    val autoStop = type == SetType.COUNTUP_SET && !notesOnly
    fun canAutoStop(millis: Int): Boolean = autoStop && millis > 0

    private val prescribed = exercise.loadHistoryPolicy == LoadHistoryPolicy.PRESCRIBED_WEIGHT
    val calibration = !prescribed && exercise.requiresLoadCalibration &&
        CalibrationHelper.supportsCalibrationForExercise(exercise) && loadEquipment != null
    private val category = when (original) {
        is WeightSet -> original.subCategory
        is BodyWeightSet -> original.subCategory
        else -> null
    }
    val lockLoad = !prescribed && loadEquipment != null && when (category) {
        SetSubCategory.CalibrationPendingSet, SetSubCategory.CalibrationSet -> true
        null, SetSubCategory.WorkSet -> calibration
        else -> false
    }
    val savedCategory = category ?: if (calibration) SetSubCategory.CalibrationPendingSet else SetSubCategory.WorkSet

    // A linked exercise gets its load from the track, not from individual set history.
    private val supportsHistory = !notesOnly && unavailableReason == null && !prescribed &&
        exercise.recurringExerciseId == null && category != SetSubCategory.CalibrationSet &&
        category != SetSubCategory.RestPauseSet

    private fun durationProgresses(draft: TimedDurationSet): Boolean {
        if (exercise.durationProgression == null) return false
        val sets = if (original == null) exercise.sets + draft else exercise.sets.map {
            if (it.id == original.id) draft else it
        }
        return exercise.copy(sets = sets).durationProgressionSet()?.id == draft.id
    }

    fun showHistory(countdown: TimedDurationSet? = null): Boolean =
        supportsHistory && (countdown == null || !durationProgresses(countdown))

    fun historyForSave(requested: Boolean, countdown: TimedDurationSet? = null): Boolean =
        if (showHistory(countdown)) requested else original?.shouldReapplyHistoryToSet ?: false
}
