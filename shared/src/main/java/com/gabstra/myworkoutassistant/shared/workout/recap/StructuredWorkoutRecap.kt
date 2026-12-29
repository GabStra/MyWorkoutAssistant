package com.gabstra.myworkoutassistant.shared.workout.recap

import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.getEffectiveMaxHeartRate
import com.gabstra.myworkoutassistant.shared.running.DistanceUnit
import com.gabstra.myworkoutassistant.shared.utils.averageValidHeartRateOrNull
import com.gabstra.myworkoutassistant.shared.utils.estimateCaloriesKcal
import com.gabstra.myworkoutassistant.shared.workout.history.knownDurationSecondsOrNull
import java.time.Duration
import java.time.LocalDateTime
import java.util.Locale
import kotlin.math.roundToInt

/**
 * End-of-workout recap for a completed structured session.
 *
 * Every field is derived from data the completion persistence actually stores
 * (session duration, heart-rate stream, running/endurance results) or from the
 * published calorie estimate; unavailable values stay null so the UI can omit
 * them instead of inventing numbers.
 */
data class StructuredWorkoutRecap(
    val elapsedSeconds: Int,
    val estimatedKcal: Int?,
    val totalDistanceMeters: Double?,
    val averageHeartRateBpm: Int?,
    val totalSessionKcal: Int? = null,
    val ftpAssessment: com.gabstra.myworkoutassistant.shared.cycling.FtpAssessment? = null,
)

/**
 * Builds the recap from the persisted session history.
 *
 * @param history the completed [WorkoutHistory] for this session, or null when the
 *   row could not be located (only the wall-clock duration is then reported).
 * @param startWorkoutTime session start carried by `WorkoutState.Completed`.
 * @param weightKg profile body weight, feeds the calorie estimate.
 * @param ageYears profile age in years, feeds the calorie estimate.
 * @param female sex for the Keytel coefficients; null averages both.
 * @param vo2MaxMlKgMin user/estimated VO2max; enables the VO2max-aware engine.
 * @param now end anchor for the duration fallback; defaults to wall clock.
 */
fun buildStructuredWorkoutRecap(
    history: WorkoutHistory?,
    startWorkoutTime: LocalDateTime,
    weightKg: Double,
    ageYears: Int,
    female: Boolean? = null,
    vo2MaxMlKgMin: Double? = null,
    now: LocalDateTime = LocalDateTime.now(),
    measuredMaxHeartRate: Int? = null,
    restingHeartRate: Int? = null,
): StructuredWorkoutRecap {
    val elapsedSeconds = history?.knownDurationSecondsOrNull()
        ?.coerceAtLeast(0)
        ?: Duration.between(startWorkoutTime, now).seconds.coerceAtLeast(0L).toInt()

    val averageHeartRateBpm = history?.heartBeatRecords?.averageValidHeartRateOrNull()?.roundToInt()

    val estimatedKcal = if (
        averageHeartRateBpm != null &&
        elapsedSeconds > 0 &&
        ageYears in 1..120 &&
        weightKg.isFinite() && weightKg > 0.0
    ) {
        estimateCaloriesKcal(
            heartRateBpm = averageHeartRateBpm,
            durationMillis = elapsedSeconds * 1_000L,
            weightKg = weightKg,
            ageYears = ageYears,
            female = female,
            vo2MaxMlKgMin = vo2MaxMlKgMin,
            maxHeartRateBpm = getEffectiveMaxHeartRate(ageYears, measuredMaxHeartRate),
            restingHeartRateBpm = restingHeartRate,
        )
    } else {
        null
    }

    val totalDistanceMeters = history?.runningResults
        ?.sumOf { it.distanceMeters?.takeIf { meters -> meters.isFinite() && meters > 0.0 } ?: 0.0 }
        ?.takeIf { it > 0.0 }

    return StructuredWorkoutRecap(
        elapsedSeconds = elapsedSeconds,
        estimatedKcal = estimatedKcal,
        totalDistanceMeters = totalDistanceMeters,
        averageHeartRateBpm = averageHeartRateBpm,
    )
}

/** "h:mm:ss" above an hour, "mm:ss" below it. */
fun formatRecapElapsedSeconds(totalSeconds: Int, locale: Locale = Locale.getDefault()): String {
    val seconds = totalSeconds.coerceAtLeast(0)
    val hours = seconds / 3_600
    val minutes = (seconds % 3_600) / 60
    val remainder = seconds % 60
    return if (hours > 0) {
        String.format(locale, "%d:%02d:%02d", hours, minutes, remainder)
    } else {
        String.format(locale, "%02d:%02d", minutes, remainder)
    }
}

/** Distance in the profile unit with two decimals, e.g. "4.30 km" / "2.67 mi". */
fun formatRecapDistance(meters: Double, unit: DistanceUnit, locale: Locale = Locale.getDefault()): String {
    return "${formatRecapDistanceValue(meters, unit, locale)} ${unit.recapAbbreviation()}"
}

fun formatRecapDistanceValue(meters: Double, unit: DistanceUnit, locale: Locale = Locale.getDefault()): String =
    String.format(locale, "%.2f", meters / unit.metersPerUnit())

private fun DistanceUnit.metersPerUnit(): Double = when (this) {
    DistanceUnit.KILOMETERS -> 1_000.0
    DistanceUnit.MILES -> 1_609.344
}

fun DistanceUnit.recapAbbreviation(): String = when (this) {
    DistanceUnit.KILOMETERS -> "km"
    DistanceUnit.MILES -> "mi"
}
