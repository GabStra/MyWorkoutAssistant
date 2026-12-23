package com.gabstra.myworkoutassistant.shared.motion

import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.ExerciseMovementBackup
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.fromAppBackupToJSON
import com.gabstra.myworkoutassistant.shared.fromJSONtoAppBackup
import org.junit.Assert.assertEquals
import org.junit.Test

class BackupMovementWireClassificationTest {
    @Test
    fun serializedV1AndV2ReferencesAreClassifiedAcrossEveryBackupLocation() {
        assertEquals(BackupMovementWireClassification.LegacyCompatible, classify(roundTrip(backup(v1))))
        assertEquals(BackupMovementWireClassification.RequiresV2, classify(roundTrip(backup(v2))))
        assertEquals(BackupMovementWireClassification.RequiresV2, classify(roundTrip(backup(
            movements = listOf(ExerciseMovementBackup(v2)),
        ))))
    }

    @Test
    fun unsupportedAndConflictingIdentityPairsAreInvalidBeforeDeduplication() {
        val unsupported = ExerciseMovementRef("bad", "hash", "unknown", 1)
        assertEquals(BackupMovementWireClassification.Invalid::class.java,
            classify(roundTrip(backup(movements = listOf(ExerciseMovementBackup(unsupported))))).javaClass)

        val conflict = v1.copy(format = ExerciseMovementRef.FORMAT_WEAR_MOVEMENT_BUNDLE_JSON, version = 2)
        assertEquals(BackupMovementWireClassification.RequiresV2,
            classify(roundTrip(backup(movements = listOf(ExerciseMovementBackup(v1), ExerciseMovementBackup(conflict))))))
    }

    @Test
    fun bundlesAreSentOnlyWhenEveryConnectedWatchReadsThem() {
        assertEquals(true, allNodesAcceptMovementBundles(setOf("a"), setOf("a", "b")))
        assertEquals(false, allNodesAcceptMovementBundles(setOf("a", "old"), setOf("a")))
        assertEquals(false, allNodesAcceptMovementBundles(emptySet(), setOf("a")))
    }

    private fun classify(backup: AppBackup) = classifyBackupMovementWire(backup)
    private fun roundTrip(backup: AppBackup) = fromJSONtoAppBackup(fromAppBackupToJSON(backup))

    private fun backup(
        definition: ExerciseMovementRef? = null,
        movements: List<ExerciseMovementBackup>? = null,
    ) = AppBackup(
        WorkoutStore = WorkoutStore(
            birthDateYear = 1990,
            weightKg = 80.0,
            progressionPercentageAmount = 0.0,
            exerciseDefinitions = definition?.let {
                listOf(
                    com.gabstra.myworkoutassistant.shared.ExerciseDefinition(
                        id = java.util.UUID.randomUUID(),
                        name = "Test",
                        exerciseType = ExerciseType.WEIGHT,
                        movementRef = it,
                    ),
                )
            }.orEmpty(),
        ),
        WorkoutHistories = emptyList(),
        SetHistories = emptyList(),
        ExerciseInfos = emptyList(),
        WorkoutSchedules = emptyList(),
        WorkoutRecords = emptyList(),
        ExerciseSessionProgressions = emptyList(),
        ExerciseMovements = movements,
    )

    private companion object {
        val v1 = ExerciseMovementRef("v1", "hash")
        val v2 = ExerciseMovementRef(
            "v2",
            "hash",
            ExerciseMovementRef.FORMAT_WEAR_MOVEMENT_BUNDLE_JSON,
            2,
        )
    }
}
