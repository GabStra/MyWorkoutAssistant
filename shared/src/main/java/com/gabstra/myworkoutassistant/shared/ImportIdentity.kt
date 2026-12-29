package com.gabstra.myworkoutassistant.shared

import com.gabstra.myworkoutassistant.shared.equipments.Dumbbell
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import java.util.UUID

/** An import can move an entire recurring family, never a single prescription in isolation. */
private fun WorkoutStore.sessionRemapping(incoming: WorkoutStore): Map<UUID, UUID> {
    val local = workouts.associateBy { it.id }
    val sessions = workouts.groupBy { it.recurringSessionId }
    val replacements = mutableMapOf<UUID, UUID>()
    for ((id, family) in incoming.workouts.groupBy { it.recurringSessionId }) {
        if (id == null) continue
        val existing = sessions[id].orEmpty()
        val known = family.mapNotNull { local[it.id]?.recurringSessionId }.distinct()
        val occupied = existing.filter { it.isActive }.associateBy { it.prescriptionOrdinal }
        val collision = family.any { workout ->
            workout.isActive && occupied[workout.prescriptionOrdinal]?.let { it.id != workout.id } == true
        }
        if (!collision && known.all { it == id }) continue
        val seed = family.map { it.id.toString() }.sorted().joinToString(":")
        val replacement = UUID.nameUUIDFromBytes("mwa:import:$id:$seed".toByteArray())
        // Only accept the exact previous fork on retry, not an arbitrary changed session ID.
        if (known.singleOrNull() == replacement) {
            replacements[id] = replacement
        } else if (collision && family.none { it.id in local }) {
            val globals = existing.mapTo(mutableSetOf()) { it.globalId }
            // Never fork versions of an existing workout, or mask an invalid incoming family.
            if (family.any { it.globalId in globals }) continue
            replacements[id] = replacement
        }
    }
    return replacements
}

private fun definitionKey(name: String, single: Boolean): String {
    val key = name.lowercase()
        .replace(Regex("""\s+\(dumbbell pair(?:, adjustable bench)?\)$"""), "")
        .replace(Regex("""[^\p{L}\p{N}]+"""), " ").trim()
        .replace(Regex("""\bdbs?\b"""), "dumbbell")
        .replace(Regex("""\b(bicep|tricep)\b"""), "$1s")
        .replace(Regex("""\b(dumbbell|barbell) (incline|decline) bench press\b"""), "$2 $1 bench press")
    return if (single) key.replace(Regex("""\bsingle dumbbell\b"""), "dumbbell") else key
}

private fun definitionTokenKey(name: String, single: Boolean): String =
    definitionKey(name, single)
        .split(' ')
        .filter { it.isNotEmpty() }
        .sorted()
        .joinToString(" ")

private fun ExerciseDefinition.sameSetup(other: ExerciseDefinition): Boolean =
    exerciseType == other.exerciseType && equipmentId == other.equipmentId &&
        bodyWeightPercentage == other.bodyWeightPercentage &&
        requiredAccessoryEquipmentIds.orEmpty().toSet() == other.requiredAccessoryEquipmentIds.orEmpty().toSet() &&
        (other.movementRef == null || movementRef == other.movementRef)

/** Resolve only unique matches against the destination. Never conflate single-arm and single-implement. */
fun WorkoutStore.importDefinitionBindings(incoming: List<ExerciseDefinition>): Map<UUID, ExerciseDefinition> {
    val singles = equipments.filterIsInstance<Dumbbell>().mapTo(mutableSetOf()) { it.id }
    fun key(d: ExerciseDefinition) = definitionKey(d.name, d.equipmentId in singles)
    fun tokenKey(d: ExerciseDefinition) = definitionTokenKey(d.name, d.equipmentId in singles)
    val byKey = exerciseDefinitions.groupBy(::key)
    val byTokenKey = exerciseDefinitions.groupBy(::tokenKey)
    val byId = exerciseDefinitions.associateBy { it.id }
    return buildMap {
        for (d in incoming) {
            val exact = byId[d.id]
            val candidates = if (exact != null) {
                listOf(exact)
            } else {
                byKey[key(d)].orEmpty().ifEmpty { byTokenKey[tokenKey(d)].orEmpty() }
            }
            val matches = candidates.filter { local ->
                local.sameSetup(d) && (exact == null || key(local) == key(d) || tokenKey(local) == tokenKey(d))
            }
            val match = matches.singleOrNull() ?: continue
            put(d.id, match)
        }
    }
}

private fun trackId(session: UUID, track: UUID) =
    UUID.nameUUIDFromBytes("mwa:track:$session:$track".toByteArray())

class ImportIdentity internal constructor(
    val store: WorkoutStore,
    private val sessions: Map<UUID, UUID>,
    private val definitions: Map<UUID, ExerciseDefinition>,
) {
    fun history(backup: AppBackup): AppBackup {
        if (sessions.isEmpty() && definitions.isEmpty()) return backup
        val remappedHistories = mutableMapOf<UUID, UUID>()
        val workouts = backup.WorkoutHistories.map { history ->
            val session = sessions[history.recurringSessionId] ?: return@map history
            remappedHistories[history.id] = session
            history.copy(recurringSessionId = session)
        }
        return backup.copy(
            WorkoutHistories = workouts,
            SetHistories = backup.SetHistories.map { set ->
                val session = remappedHistories[set.workoutHistoryId]
                val definition = definitions[set.exerciseDefinitionIdSnapshot]
                if (session == null && definition == null) return@map set
                set.copy(
                    exerciseDefinitionIdSnapshot = definition?.id ?: set.exerciseDefinitionIdSnapshot,
                    recurringExerciseId = set.recurringExerciseId?.let { if (session == null) it else trackId(session, it) },
                )
            },
        )
    }
}

fun WorkoutStore.reconcileImport(incoming: WorkoutStore, planPackage: Boolean = false): ImportIdentity {
    val sessions = sessionRemapping(incoming)
    val bindings = importDefinitionBindings(incoming.exerciseDefinitions).filter { (id, match) ->
        // Backup restores must still reject divergent rows sharing a primary key.
        id != match.id || planPackage
    }
    if (sessions.isEmpty() && bindings.isEmpty()) return ImportIdentity(incoming, sessions, bindings)
    val resolved = incoming.exerciseDefinitions.map { bindings[it.id] ?: it }
    require(resolved.groupBy { it.id }.values.all { it.distinct().size == 1 }) {
        "Conflicting exercise definitions in import"
    }
    val result = incoming.copy(
        exerciseDefinitions = resolved.distinctBy { it.id },
        workouts = incoming.workouts.map { workout ->
            val session = sessions[workout.recurringSessionId]
            fun resolve(e: Exercise): Exercise {
                val definition = bindings[e.exerciseDefinitionId]
                val track = e.recurringExerciseId
                val linked = if (definition == null) e else e.copy(
                    exerciseDefinitionId = definition.id,
                    name = e.resolvedName(definition),
                    movementRef = definition.movementRef,
                    exerciseCategory = definition.exerciseCategory,
                    muscleGroups = definition.muscleGroups,
                    secondaryMuscleGroups = definition.secondaryMuscleGroups,
                    trainingMuscles = definition.trainingMuscles,
                )
                return if (session == null || track == null) linked
                else linked.copy(recurringExerciseId = trackId(session, track))
            }
            workout.copy(
                recurringSessionId = session ?: workout.recurringSessionId,
                workoutComponents = workout.workoutComponents.map {
                    when (it) {
                        is Exercise -> resolve(it)
                        is Superset -> it.copy(exercises = it.exercises.map(::resolve))
                        else -> it
                    }
                },
            )
        },
    )
    return ImportIdentity(result, sessions, bindings)
}
