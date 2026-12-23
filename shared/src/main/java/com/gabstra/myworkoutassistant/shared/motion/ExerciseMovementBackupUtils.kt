package com.gabstra.myworkoutassistant.shared.motion

import android.content.Context
import com.gabstra.myworkoutassistant.shared.ExerciseMovementBackup
import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.decompressToString
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import java.util.Base64

sealed interface BackupMovementWireClassification {
    object LegacyCompatible : BackupMovementWireClassification
    object RequiresV2 : BackupMovementWireClassification
    data class Invalid(val reason: String) : BackupMovementWireClassification
}

/**
 * Classifies the exact full-backup body before legacy DataItems are published.
 * Inspect every occurrence before de-duplicating so conflicting wire identities cannot disappear.
 */
fun classifyBackupMovementWire(backup: AppBackup): BackupMovementWireClassification {
    val refs = buildList {
        addAll(backup.WorkoutStore.allReferencedMovementRefs())
        addAll(backup.ExerciseMovements.orEmpty().map { it.movementRef })
    }
    return classifyMovementWire(refs.asSequence())
}

/**
 * Classifies movement references used by a standalone workout-store payload.
 * The legacy DataLayer route supports only v1 skeleton references.
 */
fun classifyWorkoutStoreMovementWire(workoutStore: WorkoutStore): BackupMovementWireClassification =
    classifyMovementWire(workoutStore.allReferencedMovementRefs())

/**
 * DataItems reach every connected node, so a v2 bundle may only be sent when all of them can read it.
 * No connected node means there is nothing to confirm, so the answer is no.
 */
fun allNodesAcceptMovementBundles(connectedNodeIds: Set<String>, capableNodeIds: Set<String>): Boolean =
    connectedNodeIds.isNotEmpty() && capableNodeIds.containsAll(connectedNodeIds)

private fun classifyMovementWire(
    refs: Sequence<ExerciseMovementRef>,
): BackupMovementWireClassification {
    val references = refs.toList()
    if (references.any { !ExerciseMovementRef.supports(it) }) {
        return BackupMovementWireClassification.Invalid("Unsupported movement format/version.")
    }
    if (references.any { ref ->
            ref.format == ExerciseMovementRef.FORMAT_WEAR_MOVEMENT_BUNDLE_JSON && ref.version == 2
        }) {
        return BackupMovementWireClassification.RequiresV2
    }
    return BackupMovementWireClassification.LegacyCompatible
}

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
    requireExerciseMovementPayloads(context, workoutStore.referencedMovementRefs())
}

internal fun requireExerciseMovementPayloads(context: Context, refs: Sequence<ExerciseMovementRef>) {
    val missingMovementIds = refs
        .filter { movementRef -> ExerciseMovementStorage.readMovementJson(context, movementRef) == null }
        .map { movementRef -> movementRef.movementId }
        .distinct()
        .toList()
    require(missingMovementIds.isEmpty()) {
        "Missing movement payloads for ${missingMovementIds.joinToString()}"
    }
}

fun WorkoutStore.allReferencedMovementRefs() = sequence {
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
}

internal fun WorkoutStore.referencedMovementRefs() =
    allReferencedMovementRefs().distinctBy { movementRef -> movementRef.movementId to movementRef.contentHash }

fun restoreExerciseMovementBackups(
    context: Context,
    movementBackups: List<ExerciseMovementBackup>,
) {
    // Validate the entire incoming set before changing any live file. Each payload is decompressed
    // one at a time: holding them all costs several times the size of the received library.
    movementBackups.forEach { movementBackup ->
        val ref = movementBackup.movementRef
        val json = movementBackup.compressedJsonBytesOrNull()?.let { decompressToString(it) }
            ?: movementBackup.json
            ?: throw IllegalArgumentException("Movement ${ref.movementId} has no payload.")
        require(ExerciseMovementRef.supports(ref)) { "Unsupported exercise movement format/version." }
        require(ref.contentHash.equals(ExerciseMovementRef.contentHashFor(json), ignoreCase = true)) {
            "Exercise movement content hash does not match the provided reference."
        }
        if (ref.format == ExerciseMovementBundleCodec.FORMAT) ExerciseMovementBundleCodec.decode(json)
    }
    movementBackups.forEach { movementBackup ->
        val ref = movementBackup.movementRef
        val compressedJson = movementBackup.compressedJsonBytesOrNull()
        if (compressedJson != null) {
            ExerciseMovementStorage.writeCompressedMovementJsonBytes(context, ref, compressedJson)
        } else {
            ExerciseMovementStorage.writeMovementJson(context, ref, checkNotNull(movementBackup.json))
        }
    }
}

fun ExerciseMovementBackup.resolveMovementJson(): String? {
    val payload = json ?: compressedJsonBytesOrNull()?.let { compressedJson -> decompressToString(compressedJson) }
        ?: return null
    require(ExerciseMovementRef.supports(movementRef)) { "Unsupported exercise movement format/version." }
    require(movementRef.contentHash.equals(ExerciseMovementRef.contentHashFor(payload), ignoreCase = true)) {
        "Exercise movement content hash does not match the provided reference."
    }
    if (movementRef.format == ExerciseMovementBundleCodec.FORMAT) ExerciseMovementBundleCodec.decode(payload)
    return payload
}

private fun ExerciseMovementBackup.compressedJsonBytesOrNull(): ByteArray? {
    if (compression != ExerciseMovementBackup.COMPRESSION_GZIP_BASE64) {
        return null
    }
    val encodedJson = compressedJsonBase64?.takeIf { it.isNotBlank() } ?: return null
    return Base64.getDecoder().decode(encodedJson)
}
