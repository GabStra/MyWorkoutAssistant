package com.gabstra.myworkoutassistant.shared.cycling

import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.workout.model.isNormallyCompleted
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import kotlin.math.roundToInt

/** A field estimate, never a measured threshold. Null power denotes an invalid attempt. */
class FtpAssessment(private val meanPower: Double? = null) {
    val averageWatts: Int? = meanPower?.roundToInt()
    val ftpWatts: Int? = meanPower?.let { (it * 0.95).roundToInt() }
}

private const val SECOND = 1_000_000_000L

/** Only an explicitly marked countdown may produce a result. Never search for a best window. */
fun Workout.ftpAssessment(history: WorkoutHistory?): FtpAssessment? {
    val efforts = workoutComponents.filterIsInstance<Exercise>().filter { it.enabled && it.ftpTest20Min }
    if (efforts.isEmpty() || history == null) return null
    val invalid = FtpAssessment()
    val effort = efforts.singleOrNull() ?: return invalid
    val timer = effort.sets.singleOrNull() as? TimedDurationSet ?: return invalid
    // Library-linked bike exercises can be COUNTUP even when the prescribed set is a countdown.
    if (effort.exerciseType != ExerciseType.COUNTDOWN && effort.exerciseType != ExerciseType.COUNTUP) return invalid
    if (timer.timeInMillis != 1_200_000 ||
        !history.isNormallyCompleted() || history.workoutId != id) return invalid

    val readings = history.cyclingPowerSamples.filter { it.exerciseId == effort.id && it.setId == timer.id }
    val segment = readings.firstOrNull()?.segmentId ?: return invalid
    if (readings.any { it.segmentId != segment || it.elapsedRealtimeNanos == null }) return invalid
    var energy = 0.0
    var duration = 0L
    for (i in 1 until readings.size) {
        val prior = readings[i - 1]
        val gap = readings[i].elapsedRealtimeNanos!! - prior.elapsedRealtimeNanos!!
        if (gap !in 1..5 * SECOND) return invalid
        // Zero watts is coasting. Keep it in the denominator, even at irregular sample rates.
        energy += prior.watts.toDouble() * gap
        duration += gap
    }
    // Notifications need not land exactly on the two timer boundaries.
    if (duration !in 1197 * SECOND..1201 * SECOND || energy <= 0.0) return invalid
    return FtpAssessment(energy / duration)
}
