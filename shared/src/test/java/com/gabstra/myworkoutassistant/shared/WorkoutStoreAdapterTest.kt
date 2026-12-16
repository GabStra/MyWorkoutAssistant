package com.gabstra.myworkoutassistant.shared

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import com.gabstra.myworkoutassistant.shared.equipments.CardioMachine
import com.gabstra.myworkoutassistant.shared.equipments.Generic
import com.gabstra.myworkoutassistant.shared.equipments.isCompatibleWith
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementRef
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import com.gabstra.myworkoutassistant.shared.workoutcomponents.LoadHistoryPolicy
import java.time.LocalDate
import java.util.UUID

class WorkoutStoreAdapterTest {

    @Test
    fun workoutVisibility_defaultsToAllAndDistinguishesEmptyFromNull() {
        val defaultStore = WorkoutStore(
            workouts = emptyList(),
            equipments = emptyList(),
            accessoryEquipments = emptyList(),
            workoutPlans = emptyList(),
            birthDateYear = 1990,
            weightKg = 80.0,
            progressionPercentageAmount = 0.0,
        )
        assertNull(fromJSONToWorkoutStore(fromWorkoutStoreToJSON(defaultStore)).visibleWorkoutIds)

        val selectedIds = listOf(UUID.randomUUID(), UUID.randomUUID())
        val selected = fromJSONToWorkoutStore(
            fromWorkoutStoreToJSON(defaultStore.copy(visibleWorkoutIds = selectedIds))
        )
        assertEquals(selectedIds, selected.visibleWorkoutIds)

        // The empty selection is meaningful: it hides every workout and must not parse as null.
        val none = fromJSONToWorkoutStore(
            fromWorkoutStoreToJSON(defaultStore.copy(visibleWorkoutIds = emptyList()))
        )
        assertEquals(emptyList<UUID>(), none.visibleWorkoutIds)
    }

    @Test
    fun workoutPlanSuggestionOption_defaultsTrueAndRoundTripsFalse() {
        val planId = UUID.randomUUID()
        val legacyJson = """{"birthDateYear":1990,"weightKg":80,"progressionPercentageAmount":0,"workoutPlans":[{"id":"$planId","name":"Cycle","workoutIds":[],"order":0}]}"""
        val legacyPlan = fromJSONToWorkoutStore(legacyJson).workoutPlans.single()
        assertTrue(legacyPlan.suggestNextPrescription)

        val store = storeWith(ExerciseDefinition(id = UUID.randomUUID(), name = "Press", exerciseType = ExerciseType.WEIGHT), legacyExercise(UUID.randomUUID(), UUID.randomUUID())).copy(
            workoutPlans = listOf(legacyPlan.copy(suggestNextPrescription = false)),
        )
        val restored = fromJSONToWorkoutStore(fromWorkoutStoreToJSON(store))
        assertEquals(false, restored.workoutPlans.single().suggestNextPrescription)
    }

    @Test
    fun recurringPrescriptionFields_surviveStoreRoundTrip() {
        val definitionId = UUID.randomUUID()
        val sessionId = UUID.randomUUID()
        val trackId = UUID.randomUUID()
        val definition = ExerciseDefinition(id = definitionId, name = "Press", exerciseType = ExerciseType.WEIGHT)
        val exercise = legacyExercise(UUID.randomUUID(), UUID.randomUUID()).copy(
            exerciseDefinitionId = definitionId,
            recurringExerciseId = trackId,
            loadHistoryPolicy = LoadHistoryPolicy.LAST_WORKING_LOAD,
        )
        val workout = storeWith(definition, exercise).workouts.single().copy(
            recurringSessionId = sessionId,
            prescriptionOrdinal = 2,
            prescriptionLabel = "Week 2",
        )

        val restored = fromJSONToWorkoutStore(fromWorkoutStoreToJSON(storeWith(definition, exercise).copy(workouts = listOf(workout))))

        assertEquals(sessionId, restored.workouts.single().recurringSessionId)
        assertEquals(2, restored.workouts.single().prescriptionOrdinal)
        assertEquals("Week 2", restored.workouts.single().prescriptionLabel)
        assertEquals(trackId, restored.allExercisePrescriptions().single().recurringExerciseId)
        assertEquals(LoadHistoryPolicy.LAST_WORKING_LOAD, restored.allExercisePrescriptions().single().loadHistoryPolicy)
    }

    @Test
    fun prescribedWeightPolicy_roundTripsWithoutTrackAndAllowsEmptyNewWeightExercise() {
        val exercise = legacyExercise(UUID.randomUUID(), UUID.randomUUID()).copy(
            loadHistoryPolicy = LoadHistoryPolicy.PRESCRIBED_WEIGHT,
        )
        val store = storeWith(
            ExerciseDefinition(id = UUID.randomUUID(), name = "Press", exerciseType = ExerciseType.WEIGHT),
            exercise,
        )

        validateWorkoutStoreForRuntimeUse(store)
        val restored = fromJSONToWorkoutStore(fromWorkoutStoreToJSON(store))
        val restoredExercise = restored.allExercisePrescriptions().single()

        assertNull(restoredExercise.recurringExerciseId)
        assertEquals(LoadHistoryPolicy.PRESCRIBED_WEIGHT, restoredExercise.loadHistoryPolicy)
        assertTrue(restoredExercise.sets.isEmpty())
    }

    @Test
    fun trainingMuscles_surviveSerializationAndDefinitionUpdates() {
        val roles = mapOf("primary" to listOf("lats"), "secondary" to listOf("biceps", "upperBack"))
        val definition = ExerciseDefinition(
            id = UUID.randomUUID(), name = "Pull-up", exerciseType = ExerciseType.BODY_WEIGHT,
            trainingMuscles = roles,
        )
        val prescription = legacyExercise(UUID.randomUUID(), UUID.randomUUID()).copy(
            name = definition.name, exerciseDefinitionId = definition.id, trainingMuscles = roles,
        )
        val restored = fromJSONToWorkoutStore(fromWorkoutStoreToJSON(storeWith(definition, prescription)))
        assertEquals(roles, restored.exerciseDefinitions.single().trainingMuscles)
        assertEquals(roles, restored.allExercisePrescriptions().single().trainingMuscles)
        val changed = mapOf("primary" to listOf("upperBack"), "secondary" to listOf("lats", "biceps"))
        val updated = restored.updateExerciseDefinition(definition.copy(trainingMuscles = changed))
        assertEquals(definition.id, updated.exerciseDefinitions.single().id)
        assertEquals(prescription.id, updated.allExercisePrescriptions().single().id)
        assertEquals(changed, updated.allExercisePrescriptions().single().trainingMuscles)
    }

    @Test
    fun trainingMuscles_areInvalidatedWhenDefinitionMechanicsChange() {
        val roles = mapOf("primary" to listOf("chest"), "secondary" to listOf("triceps"))
        val definition = ExerciseDefinition(
            id = UUID.randomUUID(), name = "Press", exerciseType = ExerciseType.WEIGHT,
            muscleGroups = setOf(MuscleGroup.FRONT_CHEST), trainingMuscles = roles,
        )
        val prescription = legacyExercise(UUID.randomUUID(), UUID.randomUUID()).copy(
            exerciseDefinitionId = definition.id, trainingMuscles = roles,
        )
        val store = storeWith(definition, prescription)
        val changed = definition.copy(name = "Row", muscleGroups = setOf(MuscleGroup.BACK_UPPER_BACK))
        val updated = store.updateExerciseDefinition(changed)
        assertEquals(definition.id, updated.exerciseDefinitions.single().id)
        assertEquals(prescription.id, updated.allExercisePrescriptions().single().id)
        assertNull(updated.exerciseDefinitions.single().trainingMuscles)
        assertNull(updated.allExercisePrescriptions().single().trainingMuscles)
        assertEquals(prescription.sets, updated.allExercisePrescriptions().single().sets)
        val reviewedRoles = mapOf("primary" to listOf("upperBack"), "secondary" to listOf("biceps"))
        assertEquals(reviewedRoles, store.updateExerciseDefinition(changed.copy(trainingMuscles = reviewedRoles))
            .exerciseDefinitions.single().trainingMuscles)
    }

    @Test
    fun trainingMuscles_areInvalidatedForInheritedVariationAndFamilyEdits() {
        val family = UUID.randomUUID()
        val roles = mapOf("primary" to listOf("chest"), "secondary" to emptyList<String>())
        val definition = ExerciseDefinition(
            id = UUID.randomUUID(), exerciseFamilyId = family, name = "Press", exerciseType = ExerciseType.WEIGHT,
            muscleGroups = setOf(MuscleGroup.FRONT_CHEST), trainingMuscles = roles,
        )
        val sibling = definition.copy(id = UUID.randomUUID(), exerciseType = ExerciseType.BODY_WEIGHT)
        val prescription = legacyExercise(UUID.randomUUID(), UUID.randomUUID()).copy(
            exerciseDefinitionId = definition.id, muscleGroups = definition.muscleGroups, trainingMuscles = roles,
            equipmentId = definition.equipmentId,
        )
        val store = storeWith(definition, prescription).copy(exerciseDefinitions = listOf(definition, sibling))
        val variation = store.resolveExerciseVariation(definition.id,
            prescription.copy(muscleGroups = setOf(MuscleGroup.BACK_UPPER_BACK)))
        assertNull(variation.definition.trainingMuscles)
        assertEquals(roles, store.resolveExerciseVariation(definition.id, prescription).definition.trainingMuscles)
        val renamed = store.updateExerciseDefinition(definition.copy(name = "Row"))
        assertTrue(renamed.exerciseDefinitions.all { it.trainingMuscles == null })
    }

    @Test
    fun linkedExerciseNameOverride_roundTripsAndSurvivesDefinitionRename() {
        val definition = ExerciseDefinition(
            id = UUID.randomUUID(),
            name = "Barbell bench press",
            exerciseType = ExerciseType.WEIGHT,
        )
        val prescription = legacyExercise(UUID.randomUUID(), UUID.randomUUID()).copy(
            name = "Heavy bench",
            exerciseDefinitionId = definition.id,
            nameOverride = "Heavy bench",
        )
        val store = storeWith(definition, prescription)

        val roundTripped = fromJSONToWorkoutStore(fromWorkoutStoreToJSON(store))
        val renamed = roundTripped.updateExerciseDefinition(definition.copy(name = "Bench press"))
        val renamedPrescription = renamed.allExercisePrescriptions().single()

        assertEquals("Heavy bench", renamedPrescription.nameOverride)
        assertEquals("Heavy bench", renamedPrescription.name)
        assertEquals("Heavy bench", renamed.resolveExercise(renamedPrescription).displayName)
    }

    @Test
    fun linkedExerciseWithoutNameOverride_followsDefinitionRename() {
        val definition = ExerciseDefinition(
            id = UUID.randomUUID(),
            name = "Barbell bench press",
            exerciseType = ExerciseType.WEIGHT,
        )
        val prescription = legacyExercise(UUID.randomUUID(), UUID.randomUUID()).copy(
            name = definition.name,
            exerciseDefinitionId = definition.id,
        )

        val renamed = storeWith(definition, prescription)
            .updateExerciseDefinition(definition.copy(name = "Bench press"))
        val renamedPrescription = renamed.allExercisePrescriptions().single()

        assertNull(renamedPrescription.nameOverride)
        assertEquals("Bench press", renamedPrescription.name)
        assertEquals("Bench press", renamed.resolveExercise(renamedPrescription).displayName)
    }

    @Test
    fun legacyExercises_migrateDeterministicallyAndIdempotently() {
        val prescriptionId = UUID.randomUUID()
        val supersetPrescriptionId = UUID.randomUUID()
        val equipmentId = UUID.randomUUID()
        val workout = Workout(
            id = UUID.randomUUID(), name = "A", description = "",
            workoutComponents = listOf(
                legacyExercise(prescriptionId, equipmentId),
                Superset(
                    id = UUID.randomUUID(), enabled = true,
                    exercises = listOf(legacyExercise(supersetPrescriptionId, equipmentId)),
                    restSecondsByExercise = mapOf(supersetPrescriptionId to 60),
                ),
            ),
            order = 0, creationDate = LocalDate.of(2025, 1, 1),
            globalId = UUID.randomUUID(), type = 0,
        )
        val legacy = WorkoutStore(
            schemaVersion = 1, workouts = listOf(workout), birthDateYear = 1990,
            weightKg = 80.0, progressionPercentageAmount = 0.05,
        )

        val first = fromJSONToWorkoutStore(fromWorkoutStoreToJSON(legacy))
        val second = fromJSONToWorkoutStore(fromWorkoutStoreToJSON(first))

        assertEquals(WorkoutStore.CURRENT_SCHEMA_VERSION, first.schemaVersion)
        assertEquals(1, first.exerciseDefinitions.size)
        assertTrue(first.exerciseDefinitions.all { it.exerciseFamilyId != null })
        assertEquals(first, second)
        assertEquals(listOf(prescriptionId, supersetPrescriptionId), first.allExercisePrescriptions().map { it.id })
        assertTrue(first.allExercisePrescriptions().all {
            it.exerciseDefinitionId == first.exerciseDefinitions.single().id &&
                it.placementNotes == "Shared instructions"
        })
    }

    @Test
    fun legacyExercises_keepEquipmentAndTypeVariationsSeparate() {
        val equipmentA = UUID.randomUUID()
        val workout = Workout(
            id = UUID.randomUUID(), name = "A", description = "",
            workoutComponents = listOf(
                legacyExercise(UUID.randomUUID(), equipmentA),
                legacyExercise(UUID.randomUUID(), UUID.randomUUID()),
                legacyExercise(UUID.randomUUID(), equipmentA).copy(exerciseType = ExerciseType.BODY_WEIGHT),
            ),
            order = 0, creationDate = LocalDate.of(2025, 1, 1),
            globalId = UUID.randomUUID(), type = 0,
        )
        val migrated = WorkoutStore(
            schemaVersion = 1, workouts = listOf(workout), birthDateYear = 1990,
            weightKg = 80.0, progressionPercentageAmount = 0.05,
        ).migrateExerciseLibrary()

        assertEquals(3, migrated.exerciseDefinitions.size)
        assertEquals(3, migrated.allExercisePrescriptions().mapNotNull { it.exerciseDefinitionId }.distinct().size)
        assertEquals(1, migrated.exerciseDefinitions.map { it.exerciseFamilyId }.distinct().size)
    }

    @Test
    fun familyMovement_isSharedAcrossWeightAndTimedVariations() {
        val familyId = UUID.randomUUID()
        val movement = ExerciseMovementRef.forWearSkeletonJson("bench", "{}")
        val weight = ExerciseDefinition(
            id = UUID.randomUUID(), exerciseFamilyId = familyId, name = "Bench press",
            exerciseType = ExerciseType.WEIGHT, movementRef = movement,
        )
        val timed = ExerciseDefinition(
            id = UUID.randomUUID(), exerciseFamilyId = familyId, name = "Bench press",
            exerciseType = ExerciseType.COUNTDOWN,
        )

        val normalized = listOf(weight, timed).normalizeExerciseFamilyMovements()

        assertEquals(setOf(ExerciseType.WEIGHT, ExerciseType.COUNTDOWN), normalized.map { it.exerciseType }.toSet())
        assertTrue(normalized.all { it.movementRef == movement })
    }

    @Test
    fun updatingFamilyMovement_propagatesToEveryVariationAndPrescription() {
        val familyId = UUID.randomUUID()
        val originalMovement = ExerciseMovementRef.forWearSkeletonJson("old", "old")
        val updatedMovement = ExerciseMovementRef.forWearSkeletonJson("new", "new")
        val weight = ExerciseDefinition(
            id = UUID.randomUUID(), exerciseFamilyId = familyId, name = "Bench press",
            exerciseType = ExerciseType.WEIGHT, movementRef = originalMovement,
        )
        val timed = ExerciseDefinition(
            id = UUID.randomUUID(), exerciseFamilyId = familyId, name = "Bench press",
            exerciseType = ExerciseType.COUNTDOWN, movementRef = originalMovement,
        )
        val prescription = legacyExercise(UUID.randomUUID(), UUID.randomUUID()).copy(
            exerciseDefinitionId = timed.id,
            movementRef = originalMovement,
        )
        val store = storeWith(timed, prescription).copy(exerciseDefinitions = listOf(weight, timed))

        val updated = store.updateExerciseDefinition(weight.copy(movementRef = updatedMovement))

        assertTrue(updated.exerciseDefinitions.all { it.movementRef == updatedMovement })
        assertEquals(updatedMovement, updated.allExercisePrescriptions().single().movementRef)
    }

    private fun legacyExercise(id: UUID, equipmentId: UUID) = Exercise(
        id = id, enabled = true, name = "Bench press", notes = "Shared instructions",
        sets = emptyList(), exerciseType = ExerciseType.WEIGHT, minReps = 5, maxReps = 8,
        lowerBoundMaxHRPercent = null, upperBoundMaxHRPercent = null,
        equipmentId = equipmentId, bodyWeightPercentage = null,
    )

    private fun storeWith(definition: ExerciseDefinition, prescription: Exercise): WorkoutStore =
        WorkoutStore(
            workouts = listOf(
                Workout(
                    id = UUID.randomUUID(), name = "A", description = "",
                    workoutComponents = listOf(prescription), order = 0,
                    creationDate = LocalDate.of(2025, 1, 1),
                    globalId = UUID.randomUUID(), type = 0,
                )
            ),
            exerciseDefinitions = listOf(definition),
            birthDateYear = 1990,
            weightKg = 80.0,
            progressionPercentageAmount = 0.05,
        )

    @Test
    fun missingWeeklyProgressOverrides_defaultsToEmptyList() {
        val workoutStore = fromJSONToWorkoutStore(
            """
            {
              "workouts": [],
              "equipments": [],
              "accessoryEquipments": [],
              "workoutPlans": [],
              "birthDateYear": 1990,
              "weightKg": 82.5,
              "progressionPercentageAmount": 0.1
            }
            """.trimIndent()
        )

        assertTrue(workoutStore.weeklyProgressOverrides.isEmpty())
        assertNull(workoutStore.heightCm)
        assertNull(workoutStore.gender)
        assertEquals(2, workoutStore.deloadConfig.failedSessionsThreshold)
        assertEquals(null, workoutStore.deloadConfig.completedSessionsInterval)
        assertEquals(0.9, workoutStore.deloadConfig.weightFactor, 0.0)
        assertEquals(2, workoutStore.deloadConfig.repsDrop)
        assertEquals(null, workoutStore.deloadConfig.cutSetsTo)
    }

    @Test
    fun heightAndGender_roundTripThroughWorkoutStoreJson() {
        val original = WorkoutStore(
            workouts = emptyList(),
            equipments = emptyList(),
            accessoryEquipments = emptyList(),
            workoutPlans = emptyList(),
            birthDateYear = 1990,
            weightKg = 82.5,
            heightCm = 178,
            progressionPercentageAmount = 0.1,
            sex = true,
            gender = 1
        )

        val roundTripped = fromJSONToWorkoutStore(fromWorkoutStoreToJSON(original))

        assertEquals(178, roundTripped.heightCm)
        assertEquals(1, roundTripped.gender)
        assertEquals(true, roundTripped.sex)
    }

    @Test
    fun heightAndGender_defaultToNullWhenMissingFromJson() {
        val workoutStore = fromJSONToWorkoutStore(
            """
            {
              "workouts": [],
              "equipments": [],
              "accessoryEquipments": [],
              "workoutPlans": [],
              "birthDateYear": 1990,
              "weightKg": 82.5,
              "progressionPercentageAmount": 0.1,
              "heightCm": null,
              "gender": null
            }
            """.trimIndent()
        )

        assertNull(workoutStore.heightCm)
        assertNull(workoutStore.gender)
    }

    @Test
    fun weeklyProgressOverrides_roundTripThroughWorkoutStoreJson() {
        val overrideA = WeeklyProgressOverride(
            weekStart = LocalDate.of(2025, 3, 3),
            includedWorkoutGlobalIds = listOf(UUID.randomUUID(), UUID.randomUUID())
        )
        val overrideB = WeeklyProgressOverride(
            weekStart = LocalDate.of(2025, 3, 10),
            includedWorkoutGlobalIds = emptyList()
        )
        val original = WorkoutStore(
            workouts = emptyList(),
            equipments = emptyList(),
            accessoryEquipments = emptyList(),
            workoutPlans = emptyList(),
            weeklyProgressOverrides = listOf(overrideA, overrideB),
            birthDateYear = 1990,
            weightKg = 82.5,
            progressionPercentageAmount = 0.1
        )

        val roundTripped = fromJSONToWorkoutStore(fromWorkoutStoreToJSON(original))

        assertEquals(listOf(overrideA, overrideB), roundTripped.weeklyProgressOverrides)
    }

    @Test
    fun deloadConfigAndExerciseOverrides_roundTripThroughWorkoutStoreJson() {
        val exercise = com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise(
            id = UUID.randomUUID(),
            enabled = true,
            name = "Bench",
            notes = "",
            sets = emptyList(),
            exerciseType = ExerciseType.WEIGHT,
            minReps = 6,
            maxReps = 12,
            lowerBoundMaxHRPercent = null,
            upperBoundMaxHRPercent = null,
            equipmentId = UUID.randomUUID(),
            bodyWeightPercentage = null,
            progressionMode = ProgressionMode.DOUBLE_PROGRESSION,
            deloadFailedSessionsThreshold = 4,
            deloadCompletedSessionsInterval = 8,
            deloadWeightFactor = 0.85,
            deloadRepsDrop = 3,
            deloadCutSetsTo = 2
        )
        val workout = Workout(
            id = UUID.randomUUID(),
            name = "Push",
            description = "",
            workoutComponents = listOf(exercise),
            order = 0,
            creationDate = LocalDate.of(2025, 1, 1),
            globalId = UUID.randomUUID(),
            type = 0
        )
        val original = WorkoutStore(
            workouts = listOf(workout),
            equipments = emptyList(),
            accessoryEquipments = emptyList(),
            workoutPlans = emptyList(),
            birthDateYear = 1990,
            weightKg = 82.5,
            progressionPercentageAmount = 0.1,
            deloadConfig = DeloadConfig(
                failedSessionsThreshold = 3,
                completedSessionsInterval = 6,
                weightFactor = 0.88,
                repsDrop = 2,
                cutSetsTo = 3
            )
        )

        val roundTripped = fromJSONToWorkoutStore(fromWorkoutStoreToJSON(original))
        val roundTrippedExercise = roundTripped.workouts.single().workoutComponents
            .single() as com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise

        assertEquals(original.deloadConfig, roundTripped.deloadConfig)
        assertEquals(4, roundTrippedExercise.deloadFailedSessionsThreshold)
        assertEquals(8, roundTrippedExercise.deloadCompletedSessionsInterval)
        assertEquals(0.85, roundTrippedExercise.deloadWeightFactor ?: 0.0, 0.0)
        assertEquals(3, roundTrippedExercise.deloadRepsDrop)
        assertEquals(2, roundTrippedExercise.deloadCutSetsTo)
    }

    @Test
    fun workoutPlanPackage_roundTripsThroughJson() {
        val original = WorkoutPlanPackage(
            name = "Push Pull Legs",
            suggestNextPrescription = false,
            workouts = emptyList(),
            equipments = emptyList(),
            accessoryEquipments = emptyList()
        )

        val roundTripped = fromJSONToWorkoutPlanPackage(fromWorkoutPlanPackageToJSON(original))

        assertEquals(original, roundTripped)

        val legacy = fromJSONToWorkoutPlanPackage("""{"name":"Legacy","workouts":[]}""")
        assertTrue(legacy.suggestNextPrescription)
    }

    @Test
    fun detectBackupFileType_identifiesWorkoutPlanPackage() {
        val json = """
            {
              "name": "Push Pull Legs",
              "workouts": [],
              "equipments": [],
              "accessoryEquipments": []
            }
        """.trimIndent()

        assertEquals(BackupFileType.WORKOUT_PLAN_PACKAGE, detectBackupFileType(json))
    }

    @Test
    fun detectBackupFileType_identifiesIncrementalBackupArchive() {
        val json = """
            {
              "format": "$APP_BACKUP_ARCHIVE_FORMAT",
              "formatVersion": 1,
              "baseBackup": {},
              "baseHash": "abc",
              "createdAt": "2026-04-17T12:00:00",
              "lastCompactedAt": "2026-04-17T12:00:00",
              "deltas": []
            }
        """.trimIndent()

        assertEquals(BackupFileType.INCREMENTAL_APP_BACKUP, detectBackupFileType(json))
    }

    @Test
    fun exerciseLibraryPackage_isDetectedAndParsedWithoutPrescriptions() {
        val definitionId = UUID.randomUUID()
        val json = """
            {
              "format": "$EXERCISE_LIBRARY_PACKAGE_FORMAT",
              "schemaVersion": 2,
              "exerciseDefinitions": [{
                "id": "$definitionId",
                "name": "Push-Up",
                "instructions": "Keep the trunk braced.",
                "exerciseType": "BODY_WEIGHT",
                "equipmentId": null,
                "bodyWeightPercentage": 100.0,
                "muscleGroups": ["FRONT_CHEST"],
                "secondaryMuscleGroups": ["FRONT_TRICEPS"],
                "requiredAccessoryEquipmentIds": [],
                "exerciseCategory": "MODERATE_COMPOUND"
              }],
              "exerciseMovements": [],
              "equipments": [],
              "accessoryEquipments": []
            }
        """.trimIndent()

        assertEquals(BackupFileType.EXERCISE_LIBRARY_PACKAGE, detectBackupFileType(json))
        val parsed = fromJSONToExerciseLibraryPackage(json)
        assertEquals(EXERCISE_LIBRARY_PACKAGE_FORMAT, parsed.format)
        assertEquals(definitionId, parsed.exerciseDefinitions.single().id)
        assertEquals("Push-Up", parsed.exerciseDefinitions.single().name)
    }

    @Test
    fun cardioMachine_isParsedAndEquipmentSupportsCompatibleExercises() {
        val equipmentId = UUID.randomUUID()
        val json = """
            {
              "format": "$EXERCISE_LIBRARY_PACKAGE_FORMAT",
              "schemaVersion": 2,
              "exerciseDefinitions": [],
              "exerciseMovements": [],
              "equipments": [{
                "id": "$equipmentId",
                "type": "CARDIO_MACHINE",
                "name": "Spin Bike"
              }],
              "accessoryEquipments": []
            }
        """.trimIndent()

        val cardioMachine = fromJSONToExerciseLibraryPackage(json).equipments.single()

        assertTrue(cardioMachine is CardioMachine)
        assertTrue(cardioMachine.isCompatibleWith(ExerciseType.COUNTUP))
        assertTrue(cardioMachine.isCompatibleWith(ExerciseType.COUNTDOWN))
        assertTrue(!cardioMachine.isCompatibleWith(ExerciseType.WEIGHT))
        assertTrue(!cardioMachine.isCompatibleWith(ExerciseType.BODY_WEIGHT))

        val weightedEquipment = Generic(UUID.randomUUID(), "Generic")
        assertTrue(weightedEquipment.isCompatibleWith(ExerciseType.WEIGHT))
        assertTrue(weightedEquipment.isCompatibleWith(ExerciseType.BODY_WEIGHT))
        assertTrue(weightedEquipment.isCompatibleWith(ExerciseType.COUNTUP))
        assertTrue(weightedEquipment.isCompatibleWith(ExerciseType.COUNTDOWN))
    }
}
