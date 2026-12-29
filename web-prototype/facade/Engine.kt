package web

import com.gabstra.myworkoutassistant.shared.*
import com.gabstra.myworkoutassistant.shared.equipments.*
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.sets.*
import com.gabstra.myworkoutassistant.shared.sets.Set as WorkoutSet
import com.gabstra.myworkoutassistant.shared.utils.*
import com.gabstra.myworkoutassistant.shared.workout.assembly.WorkoutSetPreparationService
import com.gabstra.myworkoutassistant.shared.workout.progression.ProgressionGlue
import com.gabstra.myworkoutassistant.shared.workout.progression.SessionDecision
import com.gabstra.myworkoutassistant.shared.workout.session.WorkoutExecutableSets
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.LoadHistoryPolicy
import com.google.gson.JsonArray
import com.google.gson.JsonElement
import com.google.gson.JsonObject
import com.google.gson.JsonParser
import java.util.UUID

private fun JsonObject.opt(name: String): JsonElement? = if (has(name)) get(name).takeUnless { it.isJsonNull } else null
private fun JsonObject.str(name: String) = opt(name)?.asString
private fun JsonObject.int(name: String) = opt(name)?.asInt
private fun JsonObject.num(name: String) = opt(name)?.asDouble
private fun JsonObject.flag(name: String, otherwise: Boolean = false) = opt(name)?.asBoolean ?: otherwise
private fun JsonObject.list(name: String): List<JsonObject> = opt(name)?.asJsonArray?.map { it.asJsonObject } ?: emptyList()
private fun id(value: String?) = value?.let { UUID.fromString(it) }
private inline fun <reified T : Enum<T>> JsonObject.enum(name: String): T? = str(name)?.let { v -> enumValues<T>().firstOrNull { it.name == v } }

private fun parseSet(o: JsonObject): WorkoutSet? {
    val id = id(o.str("id"))!!
    val reapply = o.flag("shouldReapplyHistoryToSet", true)
    val sub = o.enum<SetSubCategory>("subCategory") ?: SetSubCategory.WorkSet
    val millis = o.int("timeInMillis") ?: 0
    return when (o.str("type")) {
        "WeightSet" -> WeightSet(id, o.int("reps")!!, o.num("weight")!!, sub, reapply)
        "BodyWeightSet" -> BodyWeightSet(id, o.int("reps")!!, o.num("additionalWeight") ?: 0.0, sub, reapply)
        "RestSet" -> RestSet(id, o.int("timeInSeconds")!!, sub)
        "TimedDurationSet" -> TimedDurationSet(id, millis, o.flag("autoStart"), o.flag("autoStop"), reapply)
        "EnduranceSet" -> EnduranceSet(id, millis, o.flag("autoStart"), o.flag("autoStop"), reapply)
        else -> null
    }
}

private fun parseExercise(o: JsonObject) = Exercise(
    id = id(o.str("id"))!!,
    enabled = o.flag("enabled", true),
    name = o.str("name") ?: "",
    notes = o.str("notes") ?: "",
    sets = o.list("sets").mapNotNull(::parseSet),
    exerciseType = o.enum<ExerciseType>("exerciseType")!!,
    minReps = o.int("minReps") ?: 0,
    maxReps = o.int("maxReps") ?: 0,
    lowerBoundMaxHRPercent = o.num("lowerBoundMaxHRPercent")?.toFloat(),
    upperBoundMaxHRPercent = o.num("upperBoundMaxHRPercent")?.toFloat(),
    equipmentId = id(o.str("equipmentId")),
    bodyWeightPercentage = o.num("bodyWeightPercentage"),
    generateWarmUpSets = o.flag("generateWarmUpSets"),
    progressionMode = o.enum<ProgressionMode>("progressionMode") ?: ProgressionMode.OFF,
    intraSetRestInSeconds = o.int("intraSetRestInSeconds"),
    loadJumpDefaultPct = o.num("loadJumpDefaultPct"),
    loadJumpMaxPct = o.num("loadJumpMaxPct"),
    loadJumpOvercapUntil = o.int("loadJumpOvercapUntil"),
    muscleGroups = o.opt("muscleGroups")?.asJsonArray?.mapNotNull { m -> MuscleGroup.entries.firstOrNull { it.name == m.asString } }?.toSet(),
    requiresLoadCalibration = o.flag("requiresLoadCalibration"),
    exerciseCategory = o.enum<ExerciseCategory>("exerciseCategory"),
    deloadFailedSessionsThreshold = o.int("deloadFailedSessionsThreshold"),
    deloadCompletedSessionsInterval = o.int("deloadCompletedSessionsInterval"),
    deloadWeightFactor = o.num("deloadWeightFactor"),
    deloadRepsDrop = o.int("deloadRepsDrop"),
    deloadCutSetsTo = o.int("deloadCutSetsTo"),
    loadHistoryPolicy = o.enum<LoadHistoryPolicy>("loadHistoryPolicy") ?: LoadHistoryPolicy.NONE,
    recurringExerciseId = id(o.str("recurringExerciseId")),
)

private fun parseEquipment(o: JsonObject): WeightLoadedEquipment? {
    val id = id(o.str("id"))!!
    val name = o.str("name") ?: ""
    fun weights(key: String) = o.list(key).map { BaseWeight(it.num("weight")!!) }
    fun plates() = o.list("availablePlates").map { Plate(it.num("weight")!!, it.num("thickness")!!) }
    val extras = weights("extraWeights")
    val maxExtra = o.int("maxExtraWeightsPerLoadingPoint") ?: 0
    return when (o.str("type")) {
        "BARBELL" -> Barbell(id, name, plates(), o.int("sleeveLength")!!, o.num("barWeight")!!)
        "PLATELOADEDCABLE" -> PlateLoadedCable(id, name, plates(), o.int("sleeveLength")!!)
        "DUMBBELLS" -> Dumbbells(id, name, weights("availableDumbbells"), extras, maxExtra)
        "DUMBBELL" -> Dumbbell(id, name, weights("availableDumbbells"), extras, maxExtra)
        "MACHINE" -> Machine(id, name, weights("availableWeights"), extras, maxExtra)
        "WEIGHTVEST" -> WeightVest(id, name, weights("availableWeights"))
        "GENERIC" -> Generic(id, name)
        else -> null
    }
}

private fun parseHistory(row: JsonObject): Pair<UUID, SetHistory>? {
    val data = row.opt("setData")?.asJsonObject ?: return null
    if (row.flag("skipped")) return null
    val sub = data.str("subCategory")
    if (sub == "WarmupSet" || sub == "CalibrationSet" || sub == "RestPauseSet") return null
    val type = data.str("type") ?: return null
    val timer = ((data.int("startTimer") ?: 0) - (data.int("endTimer") ?: 0))
    return id(row.str("setId"))!! to SetHistory(
        type,
        data.int("actualReps") ?: 0,
        data.num("actualWeight") ?: data.num("additionalWeight") ?: 0.0,
        if (type == "EnduranceSetData") data.int("startTimer") ?: 0 else timer,
    )
}

private fun setJson(set: WorkoutSet): String = when (set) {
    is WeightSet -> """{"id":"${set.id}","type":"WeightSet","reps":${set.reps},"weight":${set.weight},"subCategory":"${set.subCategory.name}"}"""
    is BodyWeightSet -> """{"id":"${set.id}","type":"BodyWeightSet","reps":${set.reps},"additionalWeight":${set.additionalWeight},"subCategory":"${set.subCategory.name}"}"""
    is RestSet -> """{"id":"${set.id}","type":"RestSet","timeInSeconds":${set.timeInSeconds}}"""
    is TimedDurationSet -> """{"id":"${set.id}","type":"TimedDurationSet","timeInMillis":${set.timeInMillis},"autoStart":${set.autoStart},"autoStop":${set.autoStop}}"""
    is EnduranceSet -> """{"id":"${set.id}","type":"EnduranceSet","timeInMillis":${set.timeInMillis},"autoStart":${set.autoStart},"autoStop":${set.autoStop}}"""
    else -> """{"id":"${set.id}","type":"Unsupported"}"""
}

/**
 * Today's sets for one exercise, in the app's order: last session's values, progression,
 * then warm-ups and the calibration set.
 */
fun prepareExercise(input: String): String {
    val root = JsonParser.parseString(input).asJsonObject
    var exercise = parseExercise(root.get("exercise").asJsonObject)
    val prior = root.list("priorExercises").map(::parseExercise)
    val bodyWeight = root.num("bodyWeightKg") ?: 0.0
    val equipment = root.opt("equipment")?.asJsonObject?.let(::parseEquipment)
    val history = root.list("history").mapNotNull(::parseHistory).toMap()
    var state: String? = null

    val managed = exercise.progressionMode != ProgressionMode.OFF && !exercise.requiresLoadCalibration &&
        exercise.loadHistoryPolicy != LoadHistoryPolicy.PRESCRIBED_WEIGHT
    val weighted = exercise.exerciseType == ExerciseType.WEIGHT || exercise.exerciseType == ExerciseType.BODY_WEIGHT

    if (exercise.recurringExerciseId != null) {
        // Weekly plans carry the reviewed prescription; only the load may follow the last session.
        if (exercise.loadHistoryPolicy == LoadHistoryPolicy.LAST_WORKING_LOAD) {
            val loads = history.values.toList()
            var index = 0
            exercise = exercise.copy(sets = exercise.sets.map { set ->
                if (!WorkoutExecutableSets.isExecutableWorkSet(set) || loads.isEmpty()) return@map set
                val last = loads[index++.coerceAtMost(loads.lastIndex)]
                when {
                    set is WeightSet && last.type == "WeightSetData" -> set.copy(weight = last.weight)
                    set is BodyWeightSet && last.type == "BodyWeightSetData" -> set.copy(additionalWeight = last.weight)
                    else -> set
                }
            })
        }
    } else if (managed) {
        val info = root.opt("info")?.asJsonObject
        val store = WorkoutStore(root.opt("deload")?.asJsonObject?.let {
            DeloadConfig(
                it.int("failedSessionsThreshold"), it.int("completedSessionsInterval"),
                it.num("weightFactor") ?: DeloadConfig.DEFAULT_WEIGHT_FACTOR,
                it.int("repsDrop") ?: DeloadConfig.DEFAULT_REPS_DROP, it.int("cutSetsTo"),
            )
        } ?: DeloadConfig())
        val decision = resolveProgressionDecision(
            exercise,
            info?.let {
                ExerciseInfo(
                    (it.int("sessionFailedCounter") ?: 0).toUInt(),
                    (it.int("completedSessionsSinceDeload") ?: 0).toUInt(),
                    it.flag("lastSessionWasDeload"),
                )
            },
            store,
        )
        val successful = info?.opt("lastSuccessfulSession")?.asJsonObject?.list("sets").orEmpty().mapNotNull { snapshot ->
            val stored = snapshot.get("set").asJsonObject
            if (stored.has("type")) return@mapNotNull parseSet(stored)
            // Some backups keep only the id and what was lifted.
            val done = snapshot.opt("simpleSet")?.asJsonObject ?: return@mapNotNull null
            val setId = id(snapshot.str("setId"))
            when (val template = exercise.sets.firstOrNull { it.id == setId }) {
                is WeightSet -> template.copy(weight = done.num("weight")!!, reps = done.int("reps")!!)
                is BodyWeightSet -> template.copy(
                    additionalWeight = done.num("weight")!! - bodyWeight * ((exercise.bodyWeightPercentage ?: 0.0) / 100),
                    reps = done.int("reps")!!,
                )
                else -> null
            }
        }
        val session = SessionDecision(decision.progressionState, decision.shouldLoadLastSuccessfulSession, ExerciseSessionSnapshot(successful))
        state = decision.progressionState.name
        exercise = exercise.copy(sets = ProgressionGlue.buildPreProcessedSets(exercise, history.mapKeys { exercise.id to it.key }, session))

        if (weighted && WorkoutExecutableSets.hasExecutableWorkSet(exercise)) {
            val relative = bodyWeight * ((exercise.bodyWeightPercentage ?: 0.0) / 100)
            val available = if (exercise.exerciseType == ExerciseType.WEIGHT) {
                equipment?.getWeightsCombinations() ?: emptySet()
            } else {
                equipment?.getWeightsCombinations()?.map { relative + it }.orEmpty().toSet() + relative
            }
            val previous = exercise.sets.filter(WorkoutExecutableSets::isExecutableWorkSet).map {
                if (it is BodyWeightSet) SimpleSet(it.getWeight(relative), it.reps) else (it as WeightSet).let { w -> SimpleSet(w.weight, w.reps) }
            }
            if (available.isNotEmpty()) {
                val plan = ProgressionGlue.plan(exercise, previous, available, session, store)
                exercise = ProgressionGlue.buildExerciseWithProgression(exercise, plan, bodyWeight)
            }
        }
    } else if (exercise.loadHistoryPolicy != LoadHistoryPolicy.PRESCRIBED_WEIGHT) {
        exercise = exercise.copy(sets = exercise.sets.map { applySetHistoryToProgrammedSet(it, history[it.id]) })
    }

    val available = equipment?.getWeightsCombinations()?.sorted().orEmpty()
    val sets = WorkoutSetPreparationService().prepareExerciseSets(exercise, prior, equipment, bodyWeight) { it.getWeightsCombinations() }
    return """{"state":${state?.let { "\"$it\"" }},"available":[${available.joinToString(",")}],"sets":[${sets.joinToString(",", transform = ::setJson)}]}"""
}

/** Working load after a calibration set, rounded to what the equipment can load. */
fun calibratedWeight(weight: Double, rir: Double, formBreaks: Boolean, available: Array<Double>): Double =
    roundToNearestAvailableWeight(CalibrationHelper.applyCalibrationAdjustment(weight, rir, formBreaks), available.toSet())

/** Load for the remaining sets after an auto-regulated set: the app's rep-range rule. */
fun autoRegulatedWeight(weight: Double, reps: Int, minReps: Int, maxReps: Int, available: Array<Double>): Double {
    val factor = when {
        minReps - reps >= 2 -> 0.90
        reps - maxReps >= 2 -> 1.025
        else -> return weight
    }
    return roundToNearestAvailableWeight(weight * factor, available.toSet())
}

/** [zone, lowBpm, highBpm]; the bounds are 0 when the exercise sets no target. */
fun heartRateStatus(bpm: Int, age: Int, maxHr: Int, restingHr: Int, lowerPercent: Double, upperPercent: Double): Array<Int> {
    val measured = maxHr.takeIf { it > 0 }
    val resting = restingHr.takeIf { it > 0 }
    val max = getEffectiveMaxHeartRate(age, measured)
    val rest = getEffectiveRestingHeartRate(resting)
    val percent = (bpm - rest).toFloat() / (max - rest).coerceAtLeast(1) * 100f
    fun bound(p: Double) = if (p > 0) getHeartRateFromPercentage(p.toFloat(), age, measured, resting) else 0
    return arrayOf(getZoneFromPercentage(percent), bound(lowerPercent), bound(upperPercent))
}
