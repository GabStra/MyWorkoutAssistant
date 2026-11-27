package com.gabstra.myworkoutassistant.shared.motion

import android.content.Context
import com.gabstra.myworkoutassistant.shared.ExerciseMovementBackup
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.decompressToString
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import java.util.Base64

class InvalidExerciseMovementPayloadException(val movementIds: List<String>) :
    IllegalStateException("Movement payloads are missing or invalid: ${movementIds.joinToString()}")

fun collectExerciseMovementBackups(
    context: Context,
    workoutStore: WorkoutStore,
): List<ExerciseMovementBackup> {
    val refs = workoutStore.referencedMovementRefs().toList()
    val payloads = refs.map { movementRef ->
        movementRef to ExerciseMovementStorage.readCompressedMovementJsonBytes(context, movementRef)
    }
    val invalidIds = payloads.filter { (_, compressed) -> compressed == null }
        .map { (movementRef, _) -> movementRef.movementId }
        .distinct()
    if (invalidIds.isNotEmpty()) throw InvalidExerciseMovementPayloadException(invalidIds)
    return payloads.map { (movementRef, compressed) ->
        val compressedJson = checkNotNull(compressed)
        ExerciseMovementBackup(
            movementRef = movementRef,
            compressedJsonBase64 = Base64.getEncoder().encodeToString(compressedJson),
            compression = ExerciseMovementBackup.COMPRESSION_GZIP_BASE64,
        )
    }
}

fun requireExerciseMovementPayloads(
    context: Context,
    workoutStore: WorkoutStore,
) {
    val missingMovementIds = workoutStore.referencedMovementRefs()
        .filter { movementRef -> ExerciseMovementStorage.readMovementJson(context, movementRef) == null }
        .map { movementRef -> movementRef.movementId }
        .distinct()
        .toList()
    require(missingMovementIds.isEmpty()) {
        "Missing movement payloads for ${missingMovementIds.joinToString()}"
    }
}

private fun WorkoutStore.referencedMovementRefs() = sequence {
    yieldAll(exerciseDefinitions.asSequence().mapNotNull { definition -> definition.movementRef })
    workouts.forEach { workout ->
        workout.workoutComponents.forEach { component ->
            when (component) {
                is Exercise -> component.movementRef?.let { yield(it) }
                is Superset -> yieldAll(component.exercises.asSequence().mapNotNull { it.movementRef })
                else -> Unit
            }
        }
    }
}.distinctBy { movementRef -> movementRef.movementId to movementRef.contentHash }

fun restoreExerciseMovementBackups(
    context: Context,
    movementBackups: List<ExerciseMovementBackup>,
) {
    movementBackups.forEach { movementBackup ->
        val compressedJson = movementBackup.compressedJsonBytesOrNull()
        if (compressedJson != null) {
            ExerciseMovementStorage.writeCompressedMovementJsonBytes(
                context = context,
                movementRef = movementBackup.movementRef,
                compressedJson = compressedJson,
            )
            return@forEach
        }

        val json = movementBackup.json ?: return@forEach
        ExerciseMovementStorage.writeMovementJson(context, movementBackup.movementRef, json)
    }
}

fun ExerciseMovementBackup.resolveMovementJson(): String? {
    json?.let { return it }
    return compressedJsonBytesOrNull()?.let { compressedJson -> decompressToString(compressedJson) }
}

private fun ExerciseMovementBackup.compressedJsonBytesOrNull(): ByteArray? {
    if (compression != ExerciseMovementBackup.COMPRESSION_GZIP_BASE64) {
        return null
    }
    val encodedJson = compressedJsonBase64?.takeIf { it.isNotBlank() } ?: return null
    return Base64.getDecoder().decode(encodedJson)
}
