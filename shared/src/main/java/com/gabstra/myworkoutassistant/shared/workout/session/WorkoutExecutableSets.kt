package com.gabstra.myworkoutassistant.shared.workout.session

import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.Set
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise

/**
 * Single definition of what can contribute executable work to a session.
 *
 * An exercise is executable only when it has a real work set. Rest, warm-up, calibration and
 * rest-pause execution sets do not count on their own: readiness, superset scheduling and
 * progression must all agree on this predicate so an "accepted" workout cannot silently lose
 * its work or crash later. A rest-pause set is an add-on to a preceding work set, so it cannot
 * be the only executable set of an exercise.
 */
object WorkoutExecutableSets {
    fun isExecutableWorkSet(set: Set): Boolean = when (set) {
        is RestSet -> false
        is BodyWeightSet -> isExecutableSubCategory(set.subCategory)
        is WeightSet -> isExecutableSubCategory(set.subCategory)
        else -> true
    }

    private fun isExecutableSubCategory(subCategory: SetSubCategory): Boolean =
        subCategory != SetSubCategory.WarmupSet &&
            subCategory != SetSubCategory.CalibrationSet &&
            subCategory != SetSubCategory.RestPauseSet

    fun hasExecutableWorkSet(exercise: Exercise): Boolean =
        exercise.enabled && exercise.sets.any(::isExecutableWorkSet)
}
