package com.gabstra.myworkoutassistant.shared.cycling

import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import kotlin.math.roundToInt

/** A percentage prescription is shared across profiles. Its wattage is personal. */
data class CyclingFtpTarget(val minimumPercent: Int, val maximumPercent: Int) {
    init {
        require(minimumPercent in 0..maximumPercent && maximumPercent <= 100)
    }

    fun toWatts(ftpWatts: Int): CyclingPowerTarget {
        require(ftpWatts > 0)
        fun watts(percent: Int) = (ftpWatts.toDouble() * percent / 100).roundToInt()
        return CyclingPowerTarget(watts(minimumPercent), watts(maximumPercent))
    }
}

/** Only the arc saturates at 100%. The readout still shows above-threshold efforts. */
fun ftpPercent(watts: Int, ftpWatts: Int?): Int? =
    ftpWatts?.takeIf { it > 0 }?.let { (watts * 100.0 / it).roundToInt() }

fun Exercise.hasPowerIndicator(workoutEnabled: Boolean, meterAssociated: Boolean, ftpWatts: Int?): Boolean =
    ftpWatts != null && ftpWatts > 0 && workoutEnabled && meterAssociated && enabled &&
        (exerciseType == ExerciseType.COUNTUP || exerciseType == ExerciseType.COUNTDOWN) &&
        (cyclingFtpEnabled || cyclingPowerTarget != null || ftpTest20Min)

fun Exercise.resolvedPowerTarget(ftpWatts: Int?): CyclingPowerTarget? =
    if (cyclingFtpEnabled && cyclingFtpTarget != null) {
        ftpWatts?.takeIf { it > 0 }?.let(cyclingFtpTarget::toWatts)
    } else cyclingPowerTarget

/** Caller supplies histories from the active profile only. Incomplete tests never replace a result. */
fun WorkoutStore.effectiveCyclingFtpWatts(histories: List<WorkoutHistory>): Int? {
    cyclingFtpWatts?.takeIf { it > 0 }?.let { return it }
    val templates = workouts.associateBy { it.id }
    return histories.sortedByDescending { it.startTime }.firstNotNullOfOrNull { history ->
        templates[history.workoutId]?.ftpAssessment(history)?.ftpWatts?.takeIf { it > 0 }
    }
}
