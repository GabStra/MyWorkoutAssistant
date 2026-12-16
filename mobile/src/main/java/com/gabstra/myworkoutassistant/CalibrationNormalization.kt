package com.gabstra.myworkoutassistant

import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.utils.CalibrationHelper
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Rest
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset

/** The stored template has a pending marker, not a live calibration attempt. */
internal fun normalizeCalibrationSubcategories(exercise: Exercise): Exercise {
    val managed = exercise.requiresLoadCalibration && CalibrationHelper.supportsCalibrationForExercise(exercise)
    fun normalize(category: SetSubCategory): SetSubCategory = when (category) {
        SetSubCategory.CalibrationSet, SetSubCategory.CalibrationPendingSet, SetSubCategory.WorkSet ->
            if (managed) SetSubCategory.CalibrationPendingSet else SetSubCategory.WorkSet
        else -> category
    }

    return exercise.copy(sets = exercise.sets.map { set ->
        when (set) {
            is WeightSet -> set.copy(subCategory = normalize(set.subCategory))
            is BodyWeightSet -> set.copy(subCategory = normalize(set.subCategory))
            else -> set
        }
    })
}

internal fun Workout.withNormalizedCalibration(): Workout = copy(
    workoutComponents = workoutComponents.map { component ->
        when (component) {
            is Exercise -> normalizeCalibrationSubcategories(component)
            is Superset -> component.copy(exercises = component.exercises.map(::normalizeCalibrationSubcategories))
            is Rest -> component
        }
    }
)
