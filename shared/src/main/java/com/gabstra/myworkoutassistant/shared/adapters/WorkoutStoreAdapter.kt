package com.gabstra.myworkoutassistant.shared.adapters

import com.gabstra.myworkoutassistant.shared.PlanGoal
import com.gabstra.myworkoutassistant.shared.WorkoutPlan
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WeeklyProgressOverride
import com.gabstra.myworkoutassistant.shared.ExternalHeartRateConfig
import com.gabstra.myworkoutassistant.shared.DeloadConfig
import com.gabstra.myworkoutassistant.shared.running.DistanceUnit
import com.gabstra.myworkoutassistant.shared.running.defaultDistanceUnit
import com.gabstra.myworkoutassistant.shared.ExerciseDefinition
import com.gabstra.myworkoutassistant.shared.migrateExerciseLibrary
import com.gabstra.myworkoutassistant.shared.PolarHeartRateConfig
import com.gabstra.myworkoutassistant.shared.equipments.AccessoryEquipment
import com.gabstra.myworkoutassistant.shared.equipments.WeightLoadedEquipment
import com.google.gson.*
import com.google.gson.reflect.TypeToken
import java.lang.reflect.Type

/**
 * Custom Gson adapter for WorkoutStore that ensures all list fields are never null.
 * This handles cases where Gson deserializes missing JSON fields as null instead of
 * using Kotlin default values.
 */
class WorkoutStoreAdapter : JsonDeserializer<WorkoutStore> {
    override fun deserialize(
        json: JsonElement,
        typeOfT: Type,
        context: JsonDeserializationContext
    ): WorkoutStore {
        val jsonObject = json.asJsonObject
        
        // Define TypeTokens for proper generic type deserialization
        val workoutsType = object : TypeToken<List<Workout>>() {}.type
        val equipmentsType = object : TypeToken<List<WeightLoadedEquipment>>() {}.type
        val accessoryEquipmentsType = object : TypeToken<List<AccessoryEquipment>>() {}.type
        val workoutPlans = jsonObject.get("workoutPlans")?.let { element ->
            if (element.isJsonNull) emptyList() else element.asJsonArray.mapNotNull { planElement ->
                if (planElement.isJsonNull) null else {
                    val plan = context.deserialize<WorkoutPlan>(planElement, WorkoutPlan::class.java)
                    if (planElement.asJsonObject.has("suggestNextPrescription")) plan
                    else plan.copy(suggestNextPrescription = true)
                }
            }
        } ?: emptyList()
        val weeklyProgressOverridesType = object : TypeToken<List<WeeklyProgressOverride>>() {}.type
        val externalHeartRateConfigsType = object : TypeToken<List<ExternalHeartRateConfig>>() {}.type
        val visibleWorkoutPlanIdsType = object : TypeToken<List<java.util.UUID>>() {}.type
        val visibleWorkoutIdsType = object : TypeToken<List<java.util.UUID>>() {}.type
        val exerciseDefinitionsType = object : TypeToken<List<ExerciseDefinition>>() {}.type
        
        // Safely get list fields, defaulting to empty lists if null or missing
        val workouts = jsonObject.get("workouts")?.let {
            if (it.isJsonNull) emptyList<Workout>() else context.deserialize(it, workoutsType)
        } ?: emptyList()
        
        val equipments = jsonObject.get("equipments")?.let {
            if (it.isJsonNull) emptyList<WeightLoadedEquipment>() else context.deserialize(it, equipmentsType)
        } ?: emptyList()
        
        val accessoryEquipments = jsonObject.get("accessoryEquipments")?.let {
            if (it.isJsonNull) emptyList<AccessoryEquipment>() else context.deserialize(it, accessoryEquipmentsType)
        } ?: emptyList()
        
        val weeklyProgressOverrides = jsonObject.get("weeklyProgressOverrides")?.let {
            if (it.isJsonNull) {
                emptyList<WeeklyProgressOverride>()
            } else {
                context.deserialize(it, weeklyProgressOverridesType)
            }
        } ?: emptyList()
        
        val externalHeartRateConfigs = jsonObject.get("externalHeartRateConfigs")?.let {
            if (it.isJsonNull) emptyList<ExternalHeartRateConfig>()
            else context.deserialize(it, externalHeartRateConfigsType)
        } ?: emptyList()
        val exerciseDefinitions = jsonObject.get("exerciseDefinitions")?.let {
            if (it.isJsonNull) emptyList<ExerciseDefinition>()
            else context.deserialize(it, exerciseDefinitionsType)
        } ?: emptyList()
        val schemaVersion = jsonObject.get("schemaVersion")?.let {
            if (it.isJsonNull) 1 else it.asInt
        } ?: 1
        val legacyPolarDeviceId = jsonObject.get("polarDeviceId")?.let {
            if (it.isJsonNull) null else it.asString
        }
        val migratedExternalConfigs = if (
            legacyPolarDeviceId != null &&
            externalHeartRateConfigs.none { config -> config is PolarHeartRateConfig }
        ) {
            externalHeartRateConfigs + PolarHeartRateConfig(deviceId = legacyPolarDeviceId)
        } else {
            externalHeartRateConfigs
        }
        
        val birthDateYear = jsonObject.get("birthDateYear")?.asInt ?: 0
        val weightKg = jsonObject.get("weightKg")?.asDouble ?: 0.0
        val heightCm = jsonObject.get("heightCm")?.let {
            if (it.isJsonNull) null else it.asInt
        }
        val progressionPercentageAmount = jsonObject.get("progressionPercentageAmount")?.asDouble ?: 0.0
        val deloadConfig = jsonObject.get("deloadConfig")?.let { element ->
            if (element.isJsonNull) {
                DeloadConfig()
            } else {
                val deloadObject = element.asJsonObject
                DeloadConfig(
                    failedSessionsThreshold = deloadObject.get("failedSessionsThreshold")?.let {
                        if (it.isJsonNull) null else it.asInt
                    } ?: DeloadConfig.DEFAULT_FAILED_SESSIONS_THRESHOLD,
                    completedSessionsInterval = deloadObject.get("completedSessionsInterval")?.let {
                        if (it.isJsonNull) null else it.asInt
                    } ?: DeloadConfig.DEFAULT_COMPLETED_SESSIONS_INTERVAL,
                    weightFactor = deloadObject.get("weightFactor")?.let {
                        if (it.isJsonNull) DeloadConfig.DEFAULT_WEIGHT_FACTOR else it.asDouble
                    } ?: DeloadConfig.DEFAULT_WEIGHT_FACTOR,
                    repsDrop = deloadObject.get("repsDrop")?.let {
                        if (it.isJsonNull) DeloadConfig.DEFAULT_REPS_DROP else it.asInt
                    } ?: DeloadConfig.DEFAULT_REPS_DROP,
                    cutSetsTo = deloadObject.get("cutSetsTo")?.let {
                        if (it.isJsonNull) null else it.asInt
                    } ?: DeloadConfig.DEFAULT_CUT_SETS_TO
                )
            }
        } ?: DeloadConfig()
        val measuredMaxHeartRate = jsonObject.get("measuredMaxHeartRate")?.let {
            if (it.isJsonNull) null else it.asInt
        }
        val restingHeartRate = jsonObject.get("restingHeartRate")?.let {
            if (it.isJsonNull) null else it.asInt
        }
        val sex = jsonObject.get("sex")?.takeUnless { it.isJsonNull }?.asBoolean
        val gender = jsonObject.get("gender")?.takeUnless { it.isJsonNull }?.asInt
        val estimatedVo2MaxMlKgMin = jsonObject.get("estimatedVo2MaxMlKgMin")?.takeUnless { it.isJsonNull }?.asDouble
        val vo2MaxSource = jsonObject.get("vo2MaxSource")?.takeUnless { it.isJsonNull }?.asString
        val vo2MaxEstimatedAtEpochDay = jsonObject.get("vo2MaxEstimatedAtEpochDay")?.takeUnless { it.isJsonNull }?.asLong
        val visibleWorkoutPlanIds: List<java.util.UUID>? = jsonObject.get("visibleWorkoutPlanIds")?.let {
            if (it.isJsonNull) null else context.deserialize(it, visibleWorkoutPlanIdsType)
        }
        // Null means every workout (legacy default); an explicit empty array means none, so the
        // two cases must not collapse into the same value.
        val visibleWorkoutIds: List<java.util.UUID>? = jsonObject.get("visibleWorkoutIds")?.let {
            if (it.isJsonNull) null else context.deserialize(it, visibleWorkoutIdsType)
        }

        return WorkoutStore(
            schemaVersion = schemaVersion,
            exerciseDefinitions = exerciseDefinitions,
            workouts = workouts,
            equipments = equipments,
            accessoryEquipments = accessoryEquipments,
            workoutPlans = workoutPlans,
            weeklyProgressOverrides = weeklyProgressOverrides,
            profileWeeklyProgressOverrides = jsonObject.get("profileWeeklyProgressOverrides")
                ?.takeUnless { it.isJsonNull }
                ?.let { context.deserialize<List<WeeklyProgressOverride>>(it, weeklyProgressOverridesType) },
            externalHeartRateConfigs = migratedExternalConfigs,
            planGoals = jsonObject.get("planGoals")?.takeUnless { it.isJsonNull }?.let {
                context.deserialize<Map<String, PlanGoal>>(it, object : TypeToken<Map<String, PlanGoal>>() {}.type)
            },
            cyclingFtpWatts = jsonObject.get("cyclingFtpWatts")
                ?.takeIf { it.isJsonPrimitive && it.asJsonPrimitive.isNumber }
                ?.asString?.toIntOrNull()?.takeIf { it > 0 },
            cyclingPowerDeviceName = jsonObject.get("cyclingPowerDeviceName")
                ?.takeUnless { it.isJsonNull }?.asString,
            birthDateYear = birthDateYear,
            weightKg = weightKg,
            heightCm = heightCm,
            progressionPercentageAmount = progressionPercentageAmount,
            deloadConfig = deloadConfig,
            measuredMaxHeartRate = measuredMaxHeartRate,
            restingHeartRate = restingHeartRate,
            sex = sex,
            gender = gender,
            estimatedVo2MaxMlKgMin = estimatedVo2MaxMlKgMin,
            vo2MaxSource = vo2MaxSource,
            vo2MaxEstimatedAtEpochDay = vo2MaxEstimatedAtEpochDay,
            visibleWorkoutPlanIds = visibleWorkoutPlanIds,
            visibleWorkoutIds = visibleWorkoutIds,
            motionCaptureSampleRate = jsonObject.get("motionCaptureSampleRate")
                ?.takeUnless { it.isJsonNull }?.asString
                ?.let { runCatching { com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSampleRate.valueOf(it) }.getOrNull() }
                ?: com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSampleRate.HZ_50,
            cyclingPowerDisplayMode = jsonObject.get("cyclingPowerDisplayMode")?.takeUnless { it.isJsonNull }?.asString
                ?.let { runCatching { com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerDisplayMode.valueOf(it) }.getOrNull() }
                ?: com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerDisplayMode.THREE_SECOND,
            distanceUnit = jsonObject.get("distanceUnit")?.takeUnless { it.isJsonNull }?.asString
                ?.let { runCatching { DistanceUnit.valueOf(it) }.getOrNull() }
                ?: defaultDistanceUnit()
        ).migrateExerciseLibrary()
    }
}
