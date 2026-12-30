package com.gabstra.myworkoutassistant.shared

import com.gabstra.myworkoutassistant.shared.equipments.AccessoryEquipment
import com.gabstra.myworkoutassistant.shared.equipments.WeightLoadedEquipment
import java.util.UUID
import com.gabstra.myworkoutassistant.shared.running.DistanceUnit
import com.gabstra.myworkoutassistant.shared.running.defaultDistanceUnit
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSampleRate

data class WorkoutStore(
    val schemaVersion: Int = CURRENT_SCHEMA_VERSION,
    val exerciseDefinitions: List<ExerciseDefinition> = emptyList(),
    val workouts: List<Workout> = emptyList(),
    val equipments: List<WeightLoadedEquipment> = emptyList(), // List of available equipment
    val accessoryEquipments: List<AccessoryEquipment> = emptyList(), // List of accessory equipment
    val workoutPlans: List<WorkoutPlan> = emptyList(),
    val weeklyProgressOverrides: List<WeeklyProgressOverride> = emptyList(),
    val externalHeartRateConfigs: List<ExternalHeartRateConfig> = emptyList(),
    val birthDateYear: Int,
    val weightKg: Double,
    val heightCm: Int? = null,
    val progressionPercentageAmount: Double,
    val measuredMaxHeartRate: Int? = null,
    val restingHeartRate: Int? = null,
    val sex: Boolean? = null,
    // TrackerUserProfile convention: 0 = male, 1 = female; null = unset
    val gender: Int? = null,
    val estimatedVo2MaxMlKgMin: Double? = null,
    val vo2MaxSource: String? = null,
    val vo2MaxEstimatedAtEpochDay: Long? = null,
    val deloadConfig: DeloadConfig = DeloadConfig(),
    val distanceUnit: DistanceUnit = defaultDistanceUnit(),
    /**
     * Plans this profile does. Null means every plan; a list limits what the paired watch offers
     * as "workouts to do". Personal, so each profile controls its own watch.
     */
    val visibleWorkoutPlanIds: List<UUID>? = null,
    /**
     * Individual workouts this profile offers on its paired watch. Null means every workout
     * (the legacy default); an empty list means none. This is combined with
     * [visibleWorkoutPlanIds], so a workout must be selected itself and belong to a visible plan
     * (or be ungrouped) to be shown. Personal, so each profile controls its own watch.
     */
    val visibleWorkoutIds: List<UUID>? = null,
    val motionCaptureSampleRate: MotionCaptureSampleRate = MotionCaptureSampleRate.HZ_50,
    // Null means a legacy profile; an empty string explicitly clears the selection.
    val cyclingPowerDeviceName: String? = null,
    val cyclingPowerDisplayMode: com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerDisplayMode = com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerDisplayMode.THREE_SECOND,
    /** Null inherits legacy shared rules; an explicit empty list resets this profile to defaults. */
    val profileWeeklyProgressOverrides: List<WeeklyProgressOverride>? = null,
    /** Optional personal override. A missing value uses the latest valid assessment. */
    val cyclingFtpWatts: Int? = null,
    /** Personal goal per plan id; see [PlanGoal]. */
    val planGoals: Map<String, PlanGoal>? = null,
) {
    val effectiveWeeklyProgressOverrides: List<WeeklyProgressOverride>
        get() = profileWeeklyProgressOverrides ?: weeklyProgressOverrides

    companion object {
        const val CURRENT_SCHEMA_VERSION = 4
    }
}

fun WorkoutStore.linkedSupportName(id: UUID): String? =
    accessoryEquipments.firstOrNull { it.id == id }?.name
        ?: equipments.firstOrNull { it.id == id }?.name
