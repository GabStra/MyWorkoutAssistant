package com.gabstra.myworkoutassistant.shared

import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.shared.sets.Set
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.sets.WeightedEffortSet
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.RepCountingMode
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import com.gabstra.myworkoutassistant.shared.workoutcomponents.WorkoutComponent
import com.google.gson.JsonParser
import java.util.UUID

/**
 * Changes to entries of saved workouts. Imports only add, so this is how a corrected prescription
 * reaches a plan that is already on the device. The entry keeps its id, and with it its recordings.
 */
const val PLAN_UPDATE_FORMAT = "myworkoutassistant.plan-update"

enum class PlanUpdateField { EXERCISE_DEFINITION, REP_COUNTING_MODE, SHORT_CUE, AUTO_START, AUTO_STOP }

/** [from] is what the file expects to find. A null [from] or [to] means "not set". */
data class PlanUpdateChange(
    val workoutGlobalId: UUID,
    val exerciseId: UUID,
    val field: PlanUpdateField,
    val from: String? = null,
    val to: String? = null,
)

data class PlanUpdatePackage(
    /** New exercises the changes point to, with their equipment and movements. */
    val library: ExerciseLibraryPackage?,
    val changes: List<PlanUpdateChange>,
)

fun fromJSONToPlanUpdatePackage(json: String): PlanUpdatePackage {
    val root = JsonParser.parseString(json).asJsonObject
    require(root.get("format")?.asString == PLAN_UPDATE_FORMAT) { "Not a plan update file" }
    // Read field by field: R8 makes a class that only reflection creates uninstantiable.
    val changes = root.getAsJsonArray("changes")?.map { element ->
        val change = element.asJsonObject
        fun text(name: String): String? = change.get(name)?.takeUnless { it.isJsonNull }?.asString
        fun required(name: String): String =
            requireNotNull(text(name)) { "Incomplete plan update change: $element" }
        PlanUpdateChange(
            workoutGlobalId = UUID.fromString(required("workoutGlobalId")),
            exerciseId = UUID.fromString(required("exerciseId")),
            field = PlanUpdateField.valueOf(required("field")),
            from = text("from"),
            to = text("to"),
        )
    }.orEmpty()
    require(changes.isNotEmpty()) { "The plan update has no changes" }
    val library = root.get("library")?.takeUnless { it.isJsonNull }
        ?.let { fromJSONToExerciseLibraryPackage(it.toString()) }
    return PlanUpdatePackage(library, changes)
}

enum class PlanUpdateStatus {
    APPLY,
    ALREADY_APPLIED,
    /** The value is neither the expected nor the new one: someone changed it since. */
    CHANGED_SINCE,
    NOT_FOUND,
    /** The new value cannot be used on this entry. */
    INCOMPATIBLE,
}

data class PlanUpdateRow(
    val change: PlanUpdateChange,
    val status: PlanUpdateStatus,
    val workoutName: String? = null,
    val exerciseName: String? = null,
)

data class PlanUpdateResult(
    val rows: List<PlanUpdateRow>,
    /** Old and new form of every active workout the changes touch. */
    val workouts: List<Pair<Workout, Workout>>,
)

/** What [update] would do here once its new exercises are added. Nothing is written. */
fun WorkoutStore.planUpdate(update: PlanUpdatePackage): PlanUpdateResult {
    val known = exerciseDefinitions.mapTo(mutableSetOf()) { it.id }
    val added = update.library?.exerciseDefinitions?.normalizedForImport().orEmpty().filter { it.id !in known }
    return copy(exerciseDefinitions = exerciseDefinitions + added).planUpdate(update.changes)
}

/** What [changes] would do to this store. Nothing is written. */
fun WorkoutStore.planUpdate(changes: List<PlanUpdateChange>): PlanUpdateResult {
    val definitions = exerciseDefinitions.associateBy { it.id }
    val rows = mutableListOf<PlanUpdateRow>()
    val updated = mutableListOf<Pair<Workout, Workout>>()
    changes.groupBy { it.workoutGlobalId }.forEach { (globalId, workoutChanges) ->
        val original = workouts.singleOrNull { it.globalId == globalId && it.isActive }
        var workout = original
        workoutChanges.forEach { change ->
            val exercise = workout?.findExercise(change.exerciseId)
            if (workout == null || exercise == null) {
                rows += PlanUpdateRow(change, PlanUpdateStatus.NOT_FOUND, workout?.name)
                return@forEach
            }
            val (status, result) = exercise.apply(change, definitions)
            rows += PlanUpdateRow(change, status, workout!!.name, exercise.name)
            if (result != null) workout = workout!!.replaceExercise(result)
        }
        val before = original ?: return@forEach
        val after = workout ?: return@forEach
        if (after != before) updated += before to after
    }
    return PlanUpdateResult(rows, updated)
}

private fun Exercise.apply(
    change: PlanUpdateChange,
    definitions: Map<UUID, ExerciseDefinition>,
): Pair<PlanUpdateStatus, Exercise?> {
    val current: String? = when (change.field) {
        PlanUpdateField.EXERCISE_DEFINITION -> exerciseDefinitionId?.toString()
        PlanUpdateField.REP_COUNTING_MODE -> repCountingMode.name
        PlanUpdateField.SHORT_CUE -> shortCue
        PlanUpdateField.AUTO_START -> sets.mapNotNull { it.autoStart() }.distinct().joinToString(",")
        PlanUpdateField.AUTO_STOP -> sets.mapNotNull { it.autoStop() }.distinct().joinToString(",")
    }
    if (current == change.to) return PlanUpdateStatus.ALREADY_APPLIED to null
    if (current != change.from) return PlanUpdateStatus.CHANGED_SINCE to null
    val result = when (change.field) {
        PlanUpdateField.EXERCISE_DEFINITION -> change.to
            ?.let { id -> definitions.values.firstOrNull { it.id.toString() == id } }
            // Recorded sets stay readable only if they are still measured the same way.
            ?.takeIf { it.exerciseType == exerciseType && it.equipmentId == equipmentId }
            ?.let { movedTo(it) }
        PlanUpdateField.REP_COUNTING_MODE -> RepCountingMode.entries
            .firstOrNull { it.name == change.to }
            ?.let { copy(repCountingMode = it) }
        PlanUpdateField.SHORT_CUE -> copy(shortCue = change.to)
        PlanUpdateField.AUTO_START -> change.to?.toBooleanStrictOrNull()
            ?.let { value -> copy(sets = sets.map { it.withAutoStart(value) }) }
        PlanUpdateField.AUTO_STOP -> change.to?.toBooleanStrictOrNull()
            ?.let { value -> copy(sets = sets.map { it.withAutoStop(value) }) }
    }
    return if (result == null) PlanUpdateStatus.INCOMPATIBLE to null
    else PlanUpdateStatus.APPLY to result
}

private fun Exercise.movedTo(definition: ExerciseDefinition): Exercise = copy(
    exerciseDefinitionId = definition.id,
    previousDefinitionId = exerciseDefinitionId,
    name = definition.name,
    nameOverride = null,
    movementRef = definition.movementRef,
    bodyWeightPercentage = definition.bodyWeightPercentage,
    muscleGroups = definition.muscleGroups,
    secondaryMuscleGroups = definition.secondaryMuscleGroups,
    trainingMuscles = definition.trainingMuscles,
    requiredAccessoryEquipmentIds = definition.requiredAccessoryEquipmentIds,
    exerciseCategory = definition.exerciseCategory,
)

private fun Set.autoStart(): Boolean? = when (this) {
    is TimedDurationSet -> autoStart
    is EnduranceSet -> autoStart
    is WeightedEffortSet -> autoStart
    else -> null
}

private fun Set.autoStop(): Boolean? = when (this) {
    is TimedDurationSet -> autoStop
    is EnduranceSet -> autoStop
    is WeightedEffortSet -> autoStop
    else -> null
}

private fun Set.withAutoStart(value: Boolean): Set = when (this) {
    is TimedDurationSet -> copy(autoStart = value)
    is EnduranceSet -> copy(autoStart = value)
    is WeightedEffortSet -> copy(autoStart = value)
    else -> this
}

private fun Set.withAutoStop(value: Boolean): Set = when (this) {
    is TimedDurationSet -> copy(autoStop = value)
    is EnduranceSet -> copy(autoStop = value)
    is WeightedEffortSet -> copy(autoStop = value)
    else -> this
}

private fun Workout.findExercise(id: UUID): Exercise? = workoutComponents.asSequence()
    .flatMap { component ->
        when (component) {
            is Exercise -> sequenceOf(component)
            is Superset -> component.exercises.asSequence()
            else -> emptySequence()
        }
    }
    .firstOrNull { it.id == id }

private fun Workout.replaceExercise(updated: Exercise): Workout {
    fun replace(component: WorkoutComponent): WorkoutComponent = when (component) {
        is Exercise -> if (component.id == updated.id) updated else component
        is Superset -> component.copy(
            exercises = component.exercises.map { if (it.id == updated.id) updated else it },
        )
        else -> component
    }
    return copy(workoutComponents = workoutComponents.map(::replace))
}
