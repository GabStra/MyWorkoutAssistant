package com.gabstra.myworkoutassistant.shared.export

import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import com.gabstra.myworkoutassistant.shared.cycling.effectiveCyclingFtpWatts
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryDao
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.cycling.resolvedPowerTarget
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import kotlin.math.roundToInt

/**
 * Target, result and share of readings on target for one timed interval, so a model never has to
 * derive them from session averages. Null for sets with neither a target nor power readings.
 *
 * Power targets given as a percentage of FTP are resolved with [ftpWatts], the current value.
 */
fun intervalEffortSummary(
    workoutHistory: WorkoutHistory,
    exercise: Exercise?,
    setHistory: SetHistory,
    workoutStore: WorkoutStore,
    userAge: Int,
    ftpWatts: Int?,
): String? {
    if (setHistory.skipped ||
        setHistory.setData !is TimedDurationSetData && setHistory.setData !is EnduranceSetData
    ) return null

    val power = workoutHistory.cyclingPowerSamples.filter {
        it.setId == setHistory.setId && it.exerciseId == setHistory.exerciseId
    }
    val heartRateTarget = exercise?.takeIf { userAge > 0 }
        ?.let { targetZoneBpmBounds(it, workoutStore, userAge) }
    val powerTarget = exercise?.resolvedPowerTarget(ftpWatts)
    if (power.isEmpty() && heartRateTarget == null && powerTarget == null) return null

    val heartRates = sliceHeartRateRecords(
        workoutHistory.startTime,
        workoutHistory.heartBeatRecords,
        setHistory.startTime,
        setHistory.endTime,
    ).filter { it > 0 }

    fun share(values: List<Int>, range: IntRange) =
        (values.count { it in range } * 100.0 / values.size).roundToInt()

    val heartRatePart = buildString {
        if (heartRates.isNotEmpty()) {
            append("HR avg ${heartRates.average().roundToInt()} bpm (${heartRates.min()}-${heartRates.max()})")
        }
        heartRateTarget?.let { (low, high) ->
            if (heartRates.isEmpty()) append("HR target $low-$high bpm, no readings")
            else append(", ${share(heartRates, low..high)}% of readings in $low-$high bpm target")
        }
    }
    val powerPart = buildString {
        val watts = power.map { it.watts }
        if (watts.isNotEmpty()) append("power avg ${watts.average().roundToInt()} W")
        powerTarget?.let { target ->
            val range = target.minimumWatts..target.maximumWatts
            if (watts.isEmpty()) append("power target ${range.first}-${range.last} W, no readings")
            else append(", ${share(watts, range)}% of readings in ${range.first}-${range.last} W target")
        }
        power.mapNotNull { it.cadenceRpm }.takeIf { it.isNotEmpty() }
            ?.let { append(", cadence ${it.average().roundToInt()} rpm") }
    }
    return listOf(heartRatePart, powerPart).filter { it.isNotEmpty() }
        .joinToString(" | ")
        .takeIf { it.isNotEmpty() }
}

/** The FTP needed to resolve percentage power targets; histories are read only when one exists. */
suspend fun WorkoutStore.resolveFtpWatts(workoutHistoryDao: WorkoutHistoryDao): Int? {
    val usesPercentTargets = workouts.any { workout ->
        workout.workoutComponents.flatMap {
            when (it) {
                is Exercise -> listOf(it)
                is Superset -> it.exercises
                else -> emptyList()
            }
        }.any { it.cyclingFtpEnabled }
    }
    return effectiveCyclingFtpWatts(if (usesPercentTargets) workoutHistoryDao.getAllWorkoutHistories() else emptyList())
}
