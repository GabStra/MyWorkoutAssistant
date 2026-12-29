package com.gabstra.myworkoutassistant.shared.adapters

import com.gabstra.myworkoutassistant.shared.workoutcomponents.RepCountingMode
import com.gabstra.myworkoutassistant.shared.workout.progression.DurationProgressionConfig

import com.gabstra.myworkoutassistant.shared.ExerciseCategory
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.MuscleGroup
import com.gabstra.myworkoutassistant.shared.ProgressionMode
import com.gabstra.myworkoutassistant.shared.getExerciseTypeFromSet
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementRef
import com.gabstra.myworkoutassistant.shared.sets.Set
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.LoadHistoryPolicy
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Rest
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import com.gabstra.myworkoutassistant.shared.workoutcomponents.SupersetCadenceMode
import com.gabstra.myworkoutassistant.shared.workoutcomponents.WorkoutComponent
import com.gabstra.myworkoutassistant.shared.running.RunningEnvironment
import com.gabstra.myworkoutassistant.shared.running.RunningPrescription
import com.gabstra.myworkoutassistant.shared.running.RunningTargetType
import com.google.gson.JsonDeserializationContext
import com.google.gson.JsonDeserializer
import com.google.gson.JsonElement
import com.google.gson.JsonObject
import com.google.gson.JsonArray
import com.google.gson.JsonSerializationContext
import com.google.gson.JsonSerializer
import com.google.gson.reflect.TypeToken
import java.lang.reflect.Type
import java.util.UUID

class WorkoutComponentAdapter : JsonSerializer<WorkoutComponent>,
    JsonDeserializer<WorkoutComponent> {
    override fun serialize(
        src: WorkoutComponent,
        typeOfSrc: Type,
        context: JsonSerializationContext
    ): JsonElement {
        val jsonObject = JsonObject()
        val workoutComponentType = when (src) {
            is Exercise -> "Exercise"
            is Rest -> "Rest"
            is Superset -> "Superset"
        }

        jsonObject.addProperty("id", src.id.toString())
        jsonObject.addProperty("type", workoutComponentType)


        when (src) {
            is Exercise -> {
                jsonObject.addProperty("enabled", src.enabled)
                jsonObject.addProperty("name", src.name)
                jsonObject.addProperty("notes", src.notes)
                if (src.repCountingMode != RepCountingMode.TOTAL) {
                    jsonObject.addProperty("repCountingMode", src.repCountingMode.name)
                }
                if (src.timedPerSide) jsonObject.addProperty("timedPerSide", true)
                src.shortCue?.let { jsonObject.addProperty("shortCue", it) }
                src.previousDefinitionId?.let { jsonObject.addProperty("previousDefinitionId", it.toString()) }
                src.exerciseDefinitionId?.let {
                    jsonObject.addProperty("exerciseDefinitionId", it.toString())
                }
                src.recurringExerciseId?.let { jsonObject.addProperty("recurringExerciseId", it.toString()) }
                jsonObject.addProperty("loadHistoryPolicy", src.loadHistoryPolicy.name)
                src.placementNotes?.let { jsonObject.addProperty("placementNotes", it) }
                src.nameOverride?.let { jsonObject.addProperty("nameOverride", it) }
                jsonObject.add("sets", JsonArray().apply {
                    val setAdapter = SetAdapter()
                    src.sets.forEach { add(setAdapter.serialize(it, Set::class.java, context)) }
                })
                jsonObject.addProperty("exerciseType", src.exerciseType.name)

                jsonObject.addProperty("minReps", src.minReps)
                jsonObject.addProperty("maxReps", src.maxReps)
                if (src.cyclingFtpEnabled) jsonObject.addProperty("cyclingFtpEnabled", true)
                src.cyclingFtpTarget?.let { jsonObject.add("cyclingFtpTarget", context.serialize(it)) }
                if (src.ftpTest20Min) jsonObject.addProperty("ftpTest20Min", true)
                src.cyclingPowerTarget?.let { jsonObject.add("cyclingPowerTarget", context.serialize(it)) }
                if (src.timedCues.isNotEmpty()) {
                    jsonObject.add("timedCues", JsonArray().apply {
                        src.timedCues.forEach { cue ->
                            add(JsonObject().apply {
                                addProperty("elapsedSeconds", cue.elapsedSeconds)
                                addProperty("text", cue.text)
                            })
                        }
                    })
                }

                if (src.lowerBoundMaxHRPercent != null) {
                    jsonObject.addProperty("lowerBoundMaxHRPercent", src.lowerBoundMaxHRPercent)
                }
                if (src.upperBoundMaxHRPercent != null) {
                    jsonObject.addProperty("upperBoundMaxHRPercent", src.upperBoundMaxHRPercent)
                }
                if (src.equipmentId != null) {
                    jsonObject.addProperty("equipmentId", src.equipmentId.toString())
                }

                if (src.bodyWeightPercentage != null) {
                    jsonObject.addProperty("bodyWeightPercentage", src.bodyWeightPercentage)
                }

                jsonObject.addProperty("generateWarmUpSets", src.generateWarmUpSets)
                jsonObject.addProperty("progressionMode", src.progressionMode.name)
                jsonObject.addProperty("keepScreenOn", src.keepScreenOn)
                jsonObject.addProperty("intraSetRestInSeconds", src.intraSetRestInSeconds)
                jsonObject.addProperty("showCountDownTimer", src.showCountDownTimer)
                jsonObject.addProperty("requiresLoadCalibration", src.requiresLoadCalibration)

                if (src.loadJumpDefaultPct != null) {
                    jsonObject.addProperty("loadJumpDefaultPct", src.loadJumpDefaultPct)
                }
                if (src.loadJumpMaxPct != null) {
                    jsonObject.addProperty("loadJumpMaxPct", src.loadJumpMaxPct)
                }
                if (src.loadJumpOvercapUntil != null) {
                    jsonObject.addProperty("loadJumpOvercapUntil", src.loadJumpOvercapUntil)
                }

                if (src.muscleGroups != null && src.muscleGroups.isNotEmpty()) {
                    jsonObject.add("muscleGroups", context.serialize(src.muscleGroups))
                }
                if (src.secondaryMuscleGroups != null && src.secondaryMuscleGroups.isNotEmpty()) {
                    jsonObject.add("secondaryMuscleGroups", context.serialize(src.secondaryMuscleGroups))
                }
                src.trainingMuscles?.let { jsonObject.add("trainingMuscles", context.serialize(it)) }
                if (src.requiredAccessoryEquipmentIds != null && src.requiredAccessoryEquipmentIds.isNotEmpty()) {
                    jsonObject.add("requiredAccessoryEquipmentIds", context.serialize(src.requiredAccessoryEquipmentIds))
                }
                if (src.exerciseCategory != null) {
                    jsonObject.addProperty("exerciseCategory", src.exerciseCategory.name)
                }
                if (src.deloadFailedSessionsThreshold != null) {
                    jsonObject.addProperty("deloadFailedSessionsThreshold", src.deloadFailedSessionsThreshold)
                }
                if (src.deloadCompletedSessionsInterval != null) {
                    jsonObject.addProperty("deloadCompletedSessionsInterval", src.deloadCompletedSessionsInterval)
                }
                if (src.deloadWeightFactor != null) {
                    jsonObject.addProperty("deloadWeightFactor", src.deloadWeightFactor)
                }
                if (src.deloadRepsDrop != null) {
                    jsonObject.addProperty("deloadRepsDrop", src.deloadRepsDrop)
                }
                if (src.deloadCutSetsTo != null) {
                    jsonObject.addProperty("deloadCutSetsTo", src.deloadCutSetsTo)
                }
                if (src.movementRef != null) {
                    jsonObject.add("movementRef", context.serialize(src.movementRef))
                }
                src.runningPrescription?.let { jsonObject.add("runningPrescription", context.serialize(it)) }
                src.durationProgression?.let { jsonObject.add("durationProgression", context.serialize(it)) }
            }

            is Rest -> {
                jsonObject.addProperty("enabled", src.enabled)
                jsonObject.addProperty("timeInSeconds", src.timeInSeconds)
            }

            is Superset -> {
                jsonObject.addProperty("enabled", src.enabled)
                jsonObject.add("exercises", context.serialize(src.exercises))
                jsonObject.add("restSecondsByExercise", context.serialize(src.restSecondsByExercise))
                src.timeCapSeconds?.let { jsonObject.addProperty("timeCapSeconds", it) }
                src.roundDurationSeconds?.let { jsonObject.addProperty("roundDurationSeconds", it) }
                src.cadenceMode?.let { jsonObject.addProperty("cadenceMode", it.name) }
                if (src.amrap) {
                    jsonObject.addProperty("amrap", true)
                }
            }
        }
        return jsonObject
    }

    override fun deserialize(
        json: JsonElement,
        typeOfT: Type,
        context: JsonDeserializationContext
    ): WorkoutComponent {
        val jsonObject = json.asJsonObject
        val id = UUID.fromString(jsonObject.get("id").asString)
        val type = jsonObject.get("type").asString

        return when (type) {
            "Exercise" -> {
                val enabled = jsonObject.get("enabled").asBoolean
                val setsType = object : TypeToken<List<Set>>() {}.type

                val sets: List<Set> = context.deserialize(jsonObject.get("sets"), setsType)

                val exerciseType = if (jsonObject.has("exerciseType")) {
                    ExerciseType.valueOf(jsonObject.get("exerciseType").asString)
                } else {
                    if (sets.isNotEmpty()) {
                        getExerciseTypeFromSet(sets.first())
                    } else {
                        ExerciseType.BODY_WEIGHT
                    }
                }
                val name = jsonObject.get("name").asString
                val notes = if (jsonObject.has("notes")) {
                    jsonObject.get("notes").asString
                } else {
                    ""
                }

                val minReps = if (jsonObject.has("minReps")) {
                    jsonObject.get("minReps").asInt
                } else {
                    0
                }

                val maxReps = if (jsonObject.has("maxReps")) {
                    jsonObject.get("maxReps").asInt
                } else {
                    0
                }

                val lowerBoundMaxHRPercent = if (jsonObject.has("lowerBoundMaxHRPercent") && !jsonObject.get("lowerBoundMaxHRPercent").isJsonNull) {
                    jsonObject.get("lowerBoundMaxHRPercent").asFloat
                } else {
                    null
                }

                val upperBoundMaxHRPercent = if (jsonObject.has("upperBoundMaxHRPercent") && !jsonObject.get("upperBoundMaxHRPercent").isJsonNull) {
                    jsonObject.get("upperBoundMaxHRPercent").asFloat
                } else {
                    null
                }

                val equipmentId = if (jsonObject.has("equipmentId") && !jsonObject.get("equipmentId").isJsonNull) {
                    UUID.fromString(jsonObject.get("equipmentId").asString)
                } else {
                    null
                }

                val bodyWeightPercentage = if (jsonObject.has("bodyWeightPercentage") && !jsonObject.get("bodyWeightPercentage").isJsonNull) {
                    jsonObject.get("bodyWeightPercentage").asDouble
                } else {
                    null
                }

                val generateWarmUpSets = if (jsonObject.has("generateWarmUpSets")) {
                    jsonObject.get("generateWarmUpSets").asBoolean
                } else {
                    false
                }

                val progressionMode = when {
                    jsonObject.has("progressionMode") -> {
                        try {
                            ProgressionMode.valueOf(jsonObject.get("progressionMode").asString)
                        } catch (e: IllegalArgumentException) {
                            ProgressionMode.OFF
                        }
                    }
                    jsonObject.has("enableProgression") -> {
                        if (jsonObject.get("enableProgression").asBoolean) ProgressionMode.DOUBLE_PROGRESSION else ProgressionMode.OFF
                    }
                    else -> ProgressionMode.OFF
                }

                val keepScreenOn = if (jsonObject.has("keepScreenOn")) {
                    jsonObject.get("keepScreenOn").asBoolean
                } else {
                    false
                }

                val intraSetRestInSeconds = if (jsonObject.has("intraSetRestInSeconds") && !jsonObject.get("intraSetRestInSeconds").isJsonNull) {
                    jsonObject.get("intraSetRestInSeconds").asInt
                } else {
                    null
                }

                val showCountDownTimer = if (jsonObject.has("showCountDownTimer")) {
                    jsonObject.get("showCountDownTimer").asBoolean
                } else {
                    false
                }

                val loadJumpDefaultPct = if (jsonObject.has("loadJumpDefaultPct") && !jsonObject.get("loadJumpDefaultPct").isJsonNull) {
                    jsonObject.get("loadJumpDefaultPct").asDouble
                } else {
                    null
                }
                val loadJumpMaxPct = if (jsonObject.has("loadJumpMaxPct") && !jsonObject.get("loadJumpMaxPct").isJsonNull) {
                    jsonObject.get("loadJumpMaxPct").asDouble
                } else {
                    null
                }
                val loadJumpOvercapUntil = if (jsonObject.has("loadJumpOvercapUntil") && !jsonObject.get("loadJumpOvercapUntil").isJsonNull) {
                    jsonObject.get("loadJumpOvercapUntil").asInt
                } else {
                    null
                }

                // The writer omits empty muscle sets. Normalize explicit [] on the first
                // read so an imported exercise equals its persisted, reread counterpart.
                fun muscleSet(field: String): kotlin.collections.Set<MuscleGroup>? {
                    val value = jsonObject.get(field)?.takeUnless { it.isJsonNull } ?: return null
                    val type = object : TypeToken<kotlin.collections.Set<MuscleGroup>>() {}.type
                    return context.deserialize<kotlin.collections.Set<MuscleGroup>>(value, type)
                        .takeIf { it.isNotEmpty() }
                }
                val muscleGroups = muscleSet("muscleGroups")
                val secondaryMuscleGroups = muscleSet("secondaryMuscleGroups")

                val requiredAccessoryEquipmentIds = if (jsonObject.has("requiredAccessoryEquipmentIds") && !jsonObject.get("requiredAccessoryEquipmentIds").isJsonNull) {
                    val uuidListType = object : TypeToken<List<UUID>>() {}.type
                    val jsonElement = jsonObject.get("requiredAccessoryEquipmentIds")
                    try {
                        val deserialized = context.deserialize<List<UUID>>(jsonElement, uuidListType)
                        deserialized ?: emptyList()
                    } catch (e: Exception) {
                        // If deserialization fails, return empty list
                        emptyList()
                    }
                } else {
                    emptyList<UUID>()
                }

                val requiresLoadCalibration = if (jsonObject.has("requiresLoadCalibration")) {
                    jsonObject.get("requiresLoadCalibration").asBoolean
                } else {
                    false
                }
                val deloadFailedSessionsThreshold = if (jsonObject.has("deloadFailedSessionsThreshold") && !jsonObject.get("deloadFailedSessionsThreshold").isJsonNull) {
                    jsonObject.get("deloadFailedSessionsThreshold").asInt
                } else {
                    null
                }
                val deloadCompletedSessionsInterval = if (jsonObject.has("deloadCompletedSessionsInterval") && !jsonObject.get("deloadCompletedSessionsInterval").isJsonNull) {
                    jsonObject.get("deloadCompletedSessionsInterval").asInt
                } else {
                    null
                }
                val deloadWeightFactor = if (jsonObject.has("deloadWeightFactor") && !jsonObject.get("deloadWeightFactor").isJsonNull) {
                    jsonObject.get("deloadWeightFactor").asDouble
                } else {
                    null
                }
                val deloadRepsDrop = if (jsonObject.has("deloadRepsDrop") && !jsonObject.get("deloadRepsDrop").isJsonNull) {
                    jsonObject.get("deloadRepsDrop").asInt
                } else {
                    null
                }
                val deloadCutSetsTo = if (jsonObject.has("deloadCutSetsTo") && !jsonObject.get("deloadCutSetsTo").isJsonNull) {
                    jsonObject.get("deloadCutSetsTo").asInt
                } else {
                    null
                }

                // Support both exerciseCategory and legacy warmupCategory for backward compatibility
                val exerciseCategory = when {
                    jsonObject.has("exerciseCategory") && !jsonObject.get("exerciseCategory").isJsonNull -> {
                        try {
                            ExerciseCategory.valueOf(jsonObject.get("exerciseCategory").asString)
                        } catch (e: IllegalArgumentException) {
                            null
                        }
                    }
                    jsonObject.has("warmupCategory") && !jsonObject.get("warmupCategory").isJsonNull -> {
                        try {
                            ExerciseCategory.valueOf(jsonObject.get("warmupCategory").asString)
                        } catch (e: IllegalArgumentException) {
                            null
                        }
                    }
                    else -> null
                }
                val movementRef = if (jsonObject.has("movementRef") && !jsonObject.get("movementRef").isJsonNull) {
                    context.deserialize<ExerciseMovementRef>(
                        jsonObject.get("movementRef"),
                        ExerciseMovementRef::class.java
                    )
                } else {
                    null
                }
                val exerciseDefinitionId = jsonObject.get("exerciseDefinitionId")?.let {
                    if (it.isJsonNull) null else UUID.fromString(it.asString)
                }
                val placementNotes = jsonObject.get("placementNotes")?.let {
                    if (it.isJsonNull) null else it.asString
                }
                val nameOverride = jsonObject.get("nameOverride")?.let {
                    if (it.isJsonNull) null else it.asString
                }
                val runningPrescription = jsonObject.get("runningPrescription")
                    ?.takeUnless { it.isJsonNull }
                    ?.let { prescriptionJson ->
                        val value = prescriptionJson.asJsonObject
                        val environment = runCatching {
                            RunningEnvironment.valueOf(value.get("environment").asString)
                        }.getOrNull()
                        val targetType = runCatching {
                            RunningTargetType.valueOf(value.get("targetType").asString)
                        }.getOrNull()
                        if (environment != null && targetType != null && value.has("targetValue")) {
                            val pace = value.get("targetPaceSecondsPerKilometer")?.takeUnless { it.isJsonNull }?.let {
                                require(it.isJsonPrimitive && it.asJsonPrimitive.isNumber) {
                                    "Running target pace must be numeric"
                                }
                                it.asDouble
                            }
                            RunningPrescription(environment, targetType, value.get("targetValue").asDouble, pace)
                        } else null
                    }

                Exercise(
                    id,
                    enabled,
                    name,
                    notes,
                    sets,
                    exerciseType,
                    minReps,
                    maxReps,
                    lowerBoundMaxHRPercent,
                    upperBoundMaxHRPercent,
                    equipmentId,
                    bodyWeightPercentage,
                    generateWarmUpSets,
                    progressionMode,
                    keepScreenOn,
                    showCountDownTimer,
                    intraSetRestInSeconds,
                    loadJumpDefaultPct,
                    loadJumpMaxPct,
                    loadJumpOvercapUntil,
                    muscleGroups,
                    secondaryMuscleGroups,
                    requiredAccessoryEquipmentIds,
                    requiresLoadCalibration,
                    exerciseCategory,
                    deloadFailedSessionsThreshold,
                    deloadCompletedSessionsInterval,
                    deloadWeightFactor,
                    deloadRepsDrop,
                    deloadCutSetsTo,
                    movementRef,
                    exerciseDefinitionId,
                    placementNotes,
                    nameOverride,
                    runningPrescription,
                    jsonObject.get("durationProgression")?.takeUnless { it.isJsonNull }?.let {
                        context.deserialize<DurationProgressionConfig>(
                            it, DurationProgressionConfig::class.java
                        ).takeIf { config -> config.isValid() }
                    },
                    trainingMuscles = jsonObject.get("trainingMuscles")?.takeUnless { it.isJsonNull }?.let {
                        context.deserialize<Map<String, List<String>>>(
                            it, object : TypeToken<Map<String, List<String>>>() {}.type
                        )
                    },
                    recurringExerciseId = jsonObject.get("recurringExerciseId")
                        ?.takeUnless { it.isJsonNull }?.asString?.let(UUID::fromString),
                    loadHistoryPolicy = jsonObject.get("loadHistoryPolicy")
                        ?.takeUnless { it.isJsonNull }?.asString
                        ?.let { runCatching { LoadHistoryPolicy.valueOf(it) }.getOrNull() }
                        ?: LoadHistoryPolicy.NONE,
                    cyclingFtpEnabled = jsonObject.get("cyclingFtpEnabled")
                        ?.takeIf { it.isJsonPrimitive && it.asJsonPrimitive.isBoolean }?.asBoolean ?: false,
                    cyclingFtpTarget = jsonObject.get("cyclingFtpTarget")?.takeIf { it.isJsonObject }?.asJsonObject?.let {
                        fun percent(key: String) = it.get(key)?.takeIf { value ->
                            value.isJsonPrimitive && value.asJsonPrimitive.isNumber
                        }?.asString?.toIntOrNull()
                        val low = percent("minimumPercent")
                        val high = percent("maximumPercent")
                        if (low != null && high != null && low in 0..high && high <= 100)
                            com.gabstra.myworkoutassistant.shared.cycling.CyclingFtpTarget(low, high)
                        else null
                    },
                    ftpTest20Min = jsonObject.get("ftpTest20Min")
                        ?.takeIf { it.isJsonPrimitive && it.asJsonPrimitive.isBoolean }?.asBoolean ?: false,
                    cyclingPowerTarget = jsonObject.get("cyclingPowerTarget")?.takeIf { it.isJsonObject }?.asJsonObject?.let {
                        val minimum = runCatching { it.get("minimumWatts")?.asInt }.getOrNull()
                        val maximum = runCatching { it.get("maximumWatts")?.asInt }.getOrNull()
                        if (minimum != null && maximum != null && minimum >= 0 && maximum >= minimum)
                            com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerTarget(minimum, maximum)
                        else null
                    },
                    timedCues = jsonObject.get("timedCues")?.takeIf { it.isJsonArray }?.asJsonArray
                        ?.mapNotNull { element ->
                            val item = element.takeIf { it.isJsonObject }?.asJsonObject ?: return@mapNotNull null
                            val seconds = runCatching { item.get("elapsedSeconds")?.asInt }.getOrNull()
                            val text = runCatching { item.get("text")?.asString }.getOrNull()
                            if (seconds != null && seconds >= 0 && !text.isNullOrBlank())
                                com.gabstra.myworkoutassistant.shared.workout.TimedExerciseCue(seconds, text)
                            else null
                        } ?: emptyList(),
                    repCountingMode = jsonObject.get("repCountingMode")?.takeUnless { it.isJsonNull }
                        ?.let { RepCountingMode.valueOf(it.asString) } ?: RepCountingMode.TOTAL,
                    timedPerSide = jsonObject.get("timedPerSide")?.takeUnless { it.isJsonNull }?.asBoolean ?: false,
                    shortCue = jsonObject.get("shortCue")?.takeUnless { it.isJsonNull }?.asString,
                    previousDefinitionId = jsonObject.get("previousDefinitionId")?.takeUnless { it.isJsonNull }
                        ?.let { UUID.fromString(it.asString) },
                )
            }

            "Rest" -> {
                val enabled = jsonObject.get("enabled").asBoolean
                val timeInSeconds = jsonObject.get("timeInSeconds").asInt
                Rest(id, enabled, timeInSeconds)
            }

            "Superset" -> {
                val enabled = jsonObject.get("enabled").asBoolean
                val exercisesType = object : TypeToken<List<Exercise>>() {}.type
                val exercises: List<Exercise> = context.deserialize(jsonObject.get("exercises"), exercisesType)

                val restSecondsByExercise = when{
                    jsonObject.has("restSecondsByExercise") -> {
                        val restMapType = object : TypeToken<Map<UUID, Int>>() {}.type
                        context.deserialize(jsonObject.get("restSecondsByExercise"), restMapType)
                    }
                    else -> {
                        val restMap = mutableMapOf<UUID, Int>()
                        exercises.forEach { exercise ->
                            restMap[exercise.id] = 0
                        }
                        restMap
                    }
                }

                val timeCapSeconds = jsonObject.get("timeCapSeconds")?.takeUnless { it.isJsonNull }?.asInt
                val roundDurationSeconds = jsonObject.get("roundDurationSeconds")?.takeUnless { it.isJsonNull }?.asInt
                val amrap = jsonObject.get("amrap")?.takeUnless { it.isJsonNull }?.asBoolean ?: false
                val cadenceMode = jsonObject.get("cadenceMode")
                    ?.takeUnless { it.isJsonNull }
                    ?.asString
                    ?.let { raw -> SupersetCadenceMode.entries.firstOrNull { it.name == raw } }

                Superset(id, enabled, exercises, restSecondsByExercise, timeCapSeconds, roundDurationSeconds, amrap, cadenceMode)
            }

            else -> throw RuntimeException("Unsupported workout component type")
        }
    }
}
