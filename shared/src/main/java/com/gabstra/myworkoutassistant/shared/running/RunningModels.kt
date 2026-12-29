package com.gabstra.myworkoutassistant.shared.running

import java.util.Locale

enum class RunningEnvironment { OUTDOOR, TREADMILL }
enum class RunningTargetType { TIME, DISTANCE }
enum class DistanceUnit { KILOMETERS, MILES }

data class RunningPrescription(
    val environment: RunningEnvironment,
    val targetType: RunningTargetType,
    /** Target seconds for TIME, target meters for DISTANCE. */
    val targetValue: Double,
    /** Optional pacing guidance. Only the time or distance goal determines completion. */
    val targetPaceSecondsPerKilometer: Double? = null,
) {
    init {
        require(targetPaceSecondsPerKilometer == null ||
            (targetPaceSecondsPerKilometer.isFinite() && targetPaceSecondsPerKilometer > 0.0)) {
            "Running target pace must be a positive finite number of seconds per kilometer"
        }
    }
}

data class RunningRoutePoint(
    val latitude: Double,
    val longitude: Double,
    val elapsedTimeMillis: Long,
    val altitudeMeters: Double? = null,
)

data class RunningResult(
    val exerciseId: String,
    val elapsedTimeMillis: Long,
    val distanceMeters: Double?,
    val averagePaceSecondsPerKilometer: Double?,
    val averageHeartRateBpm: Int?,
    val minHeartRateBpm: Int?,
    val maxHeartRateBpm: Int?,
    val route: List<RunningRoutePoint> = emptyList(),
)

fun defaultDistanceUnit(locale: Locale = Locale.getDefault()): DistanceUnit =
    if (locale.country.uppercase(Locale.ROOT) in setOf("US", "LR", "MM")) {
        DistanceUnit.MILES
    } else {
        DistanceUnit.KILOMETERS
    }
