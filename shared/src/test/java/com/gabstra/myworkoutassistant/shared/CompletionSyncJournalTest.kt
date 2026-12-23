package com.gabstra.myworkoutassistant.shared

import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.workout.history.ExerciseSessionReconstruction
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Rest
import java.time.LocalDate
import java.util.UUID
import org.junit.Assert.*
import org.junit.Test

class CompletionSyncJournalTest {
    private val workoutId = UUID.randomUUID()
    private val restId = UUID.randomUUID()
    private fun workout(rest: Int) = Workout(
        id = workoutId, name = "Workout", description = "", order = 0,
        workoutComponents = listOf(Rest(restId, true, rest)), creationDate = LocalDate.of(2026, 1, 1),
        globalId = UUID.randomUUID(), type = 0
    )
    private fun store(w: Workout) = WorkoutStore(workouts = listOf(w), birthDateYear = 1990, weightKg = 70.0, progressionPercentageAmount = 5.0)
    private val entryId = UUID.randomUUID()
    @Test fun orphanRepairRequiresMatchingStoresSenderAndRestoredWorkoutAndPreservesLiveChecks() {
        val template = workout(60)
        val current = store(template)
        val journal = CompletionSyncJournal(entryId, backupGson().toJson(workout(120)))
        val live = journal.copy(historyId = UUID.randomUUID())
        fun validate(
            incoming: WorkoutStore = current,
            sender: String = "phone",
            restoredWorkout: UUID = workoutId,
            entries: List<CompletionSyncJournal> = listOf(journal),
        ) = validateIncomingCompletionSync(
            IncomingSyncFence(sender = "phone", generation = 1), sender, 2L, entries,
            current, incoming, entries.map { it.historyId }.toSet(),
            restoringOrphans = mapOf(entryId to restoredWorkout),
        )
        assertEquals(listOf(entryId), validate())
        assertThrows(IllegalStateException::class.java) { validate(incoming = store(workout(90))) }
        assertThrows(IllegalStateException::class.java) { validate(sender = "other") }
        assertThrows(IllegalStateException::class.java) { validate(restoredWorkout = UUID.randomUUID()) }
        assertThrows(IllegalStateException::class.java) { validate(entries = listOf(live, journal)) }
    }

    @Test fun staleAndReorderedPayloadsCannotOverwriteCompletedWorkout() {
        val desired = workout(120)
        val current = store(desired)
        val stale = store(desired.copy(workoutComponents = listOf(Rest(restId, true, 60))))
        val journal = listOf(CompletionSyncJournal(entryId, backupGson().toJson(desired)))
        assertThrows(IllegalStateException::class.java) {
            validateIncomingCompletionSync(null, "phone", 1L, journal, current, stale, setOf(entryId))
        }
        assertEquals(listOf(entryId), validateIncomingCompletionSync(null, "phone", 2L, journal, current, current, setOf(entryId)))
        assertThrows(IllegalStateException::class.java) {
            validateIncomingCompletionSync(IncomingSyncFence(sender = "phone", generation = 2), "phone", 1L, emptyList(), current, stale, emptySet())
        }
        assertThrows(IllegalStateException::class.java) {
            validateIncomingCompletionSync(IncomingSyncFence(sender = "phone", generation = 2), null, null, emptyList(), current, stale, emptySet())
        }
    }
    @Test fun replacementPhoneRequiresMatchingFullStoreAndCannotBeReplacedByRetiredSender() {
        val desired = workout(120)
        val current = store(desired)
        val previous = IncomingSyncFence(sender = "old-phone", generation = 8)
        assertTrue(validateIncomingCompletionSync(previous, "new-phone", 1, emptyList(), current, current, emptySet()).isEmpty())
        val changed = store(desired.copy(workoutComponents = listOf(Rest(restId, true, 180))))
        assertThrows(IllegalStateException::class.java) {
            validateIncomingCompletionSync(previous, "new-phone", 1, emptyList(), current, changed, emptySet())
        }
        assertThrows(IllegalStateException::class.java) {
            validateIncomingCompletionSync(IncomingSyncFence(sender = "new-phone", generation = 1), "old-phone", 9, emptyList(), current, current, emptySet(), true)
        }
        assertThrows(IllegalStateException::class.java) {
            validateIncomingCompletionSync(previous, "new-phone", 1, emptyList(), current, null, emptySet())
        }
    }
    @Test fun snapshotIdentitySurvivesBackupSerialization() {
        val backup = AppBackup(
            WorkoutStore = store(workout(120)), WorkoutHistories = emptyList(), SetHistories = emptyList(),
            ExerciseInfos = emptyList(), WorkoutSchedules = emptyList(), WorkoutRecords = emptyList(),
            ExerciseSessionProgressions = emptyList(), SyncSenderId = "phone", SyncGeneration = 42L
        )
        val restored = fromJSONtoAppBackup(fromAppBackupToJSON(backup))
        assertEquals("phone", restored.SyncSenderId)
        assertEquals(42L, restored.SyncGeneration)
    }
    @Test fun omittedStoreAndDifferentLocalEditAreConflicts() {
        val desired = workout(120)
        val current = store(desired)
        val journal = listOf(CompletionSyncJournal(entryId, backupGson().toJson(desired)))
        assertThrows(IllegalStateException::class.java) {
            validateIncomingCompletionSync(null, "phone", 1, journal, current, null, setOf(entryId))
        }
        val changed = store(desired.copy(workoutComponents = listOf(Rest(restId, true, 180))))
        assertThrows(IllegalStateException::class.java) {
            validateIncomingCompletionSync(null, "phone", 1, journal, changed, current, setOf(entryId))
        }
    }

    private val exerciseId = UUID.randomUUID()
    private val setId = UUID.randomUUID()

    private fun templateWorkout(): Workout = workoutWithComponents(
        listOf(
            Exercise(
                id = exerciseId, enabled = true, name = "Lift", notes = "",
                sets = listOf(WeightSet(id = setId, reps = 8, weight = 100.0, note = "target cue")),
                exerciseType = ExerciseType.WEIGHT, minReps = 8, maxReps = 12,
                lowerBoundMaxHRPercent = null, upperBoundMaxHRPercent = null,
                equipmentId = null, bodyWeightPercentage = null,
                recurringExerciseId = UUID.randomUUID(),
            )
        )
    )

    private fun workoutWithComponents(components: List<com.gabstra.myworkoutassistant.shared.workoutcomponents.WorkoutComponent>) =
        workout(0).copy(workoutComponents = components)

    @Test fun retiredZeroWeightCountdownKeyRequiresMatchingStoresAndUnchangedPrescription() {
        val definition = ExerciseDefinition(
            id = UUID.randomUUID(), exerciseFamilyId = UUID.randomUUID(),
            name = "Bike", exerciseType = ExerciseType.COUNTDOWN,
        )
        val exercise = (templateWorkout().workoutComponents.single() as Exercise).copy(
            exerciseDefinitionId = definition.id, name = definition.name,
            exerciseType = definition.exerciseType, sets = emptyList(),
        )
        val old = exercise.copy(
            bodyWeightPercentage = 0.0,
            exerciseDefinitionId = definition.copy(bodyWeightPercentage = 0.0).legacyDefinitionId(),
        )
        fun snapshot(e: Exercise) = store(workoutWithComponents(listOf(e))).copy(exerciseDefinitions = listOf(definition))
        fun reconcile(saved: Exercise, local: Exercise, remote: Exercise) = validateIncomingCompletionSync(
            null, "phone", 1, listOf(CompletionSyncJournal(entryId, backupGson().toJson(workoutWithComponents(listOf(saved))))),
            snapshot(local), snapshot(remote), setOf(entryId),
        )
        assertEquals(listOf(entryId), reconcile(old, exercise, exercise))
        assertThrows(IllegalStateException::class.java) { reconcile(old.copy(exerciseDefinitionId = UUID.randomUUID()), exercise, exercise) }
        val edited = exercise.copy(keepScreenOn = true)
        assertThrows(IllegalStateException::class.java) { reconcile(old, edited, edited) }
        assertThrows(IllegalStateException::class.java) { reconcile(old, exercise, edited) }
    }

    private fun history(actualReps: Int = 10, actualWeight: Double = 80.0) = SetHistory(
        id = UUID.randomUUID(), exerciseId = exerciseId, setId = setId, order = 0u,
        startTime = null, endTime = null, skipped = false,
        setData = WeightSetData(actualReps = actualReps, actualWeight = actualWeight, volume = actualReps * actualWeight),
    )

    private fun completedWorkout(template: Workout, completedHistory: SetHistory, preservePrescription: Boolean): Workout {
        val exercise = template.workoutComponents.single() as Exercise
        val merged = ExerciseSessionReconstruction.mergeCompletedSession(
            templateSets = exercise.sets,
            rawSetHistoriesForExercise = listOf(completedHistory),
            allRestHistories = emptyList(),
            exerciseId = exerciseId,
            preservePrescription = preservePrescription,
        ).mergedSets()
        return template.copy(workoutComponents = listOf(exercise.copy(sets = merged)))
    }

    @Test fun ambiguousLegacyCompletionMergeIsRejectedWithoutDiscardingPhoneEdits() {
        val template = templateWorkout()
        val completedHistory = history()
        val watchDesired = completedWorkout(template, completedHistory, preservePrescription = true)
        val phoneArtifact = completedWorkout(template, completedHistory, preservePrescription = false)
        assertNotEquals(watchDesired.workoutComponents, phoneArtifact.workoutComponents)
        val journal = listOf(CompletionSyncJournal(entryId, backupGson().toJson(watchDesired)))

        assertThrows(IllegalStateException::class.java) {
            reconcileIncomingCompletionSync(
                previous = null, sender = "phone", generation = 1L, journal = journal,
                current = store(watchDesired), incoming = store(phoneArtifact),
                incomingHistoryIds = setOf(entryId), incomingSetHistories = listOf(completedHistory),
            )
        }
    }

    @Test fun genuinePhoneEditInsideArtifactShapeIsStillAConflict() {
        val template = templateWorkout()
        val completedHistory = history()
        val watchDesired = completedWorkout(template, completedHistory, preservePrescription = true)
        val phoneArtifact = completedWorkout(template, completedHistory, preservePrescription = false)
        val phoneExercise = phoneArtifact.workoutComponents.single() as Exercise
        val editedArtifact = phoneArtifact.copy(
            workoutComponents = listOf(
                phoneExercise.copy(sets = phoneExercise.sets.map { set ->
                    if (set.id == setId) (set as WeightSet).copy(note = "user edit") else set
                })
            )
        )
        val journal = listOf(CompletionSyncJournal(entryId, backupGson().toJson(watchDesired)))

        assertThrows(IllegalStateException::class.java) {
            reconcileIncomingCompletionSync(
                previous = null, sender = "phone", generation = 1L, journal = journal,
                current = store(watchDesired), incoming = store(editedArtifact),
                incomingHistoryIds = setOf(entryId), incomingSetHistories = listOf(completedHistory),
            )
        }
    }

    @Test fun exactPhoneSnapshotClearsJournalWithoutRetention() {
        val template = templateWorkout()
        val completedHistory = history()
        val watchDesired = completedWorkout(template, completedHistory, preservePrescription = true)
        val journal = listOf(CompletionSyncJournal(entryId, backupGson().toJson(watchDesired)))

        val result = reconcileIncomingCompletionSync(
            previous = null, sender = "phone", generation = 1L, journal = journal,
            current = store(watchDesired), incoming = store(watchDesired),
            incomingHistoryIds = setOf(entryId), incomingSetHistories = listOf(completedHistory),
        )

        assertEquals(listOf(entryId), result.journalIds)
        assertFalse(result.retainedPendingJournal)
        assertEquals(watchDesired.workoutComponents, result.storeToApply!!.workouts.single().workoutComponents)
    }

    @Test fun watchLocalEditWithPendingJournalIsNotOverwritten() {
        val template = templateWorkout()
        val completedHistory = history()
        val watchDesired = completedWorkout(template, completedHistory, preservePrescription = true)
        val localExercise = watchDesired.workoutComponents.single() as Exercise
        val locallyEdited = watchDesired.copy(
            workoutComponents = listOf(
                localExercise.copy(sets = localExercise.sets.map { set ->
                    if (set.id == setId) (set as WeightSet).copy(note = "watch edit") else set
                })
            )
        )
        val journal = listOf(CompletionSyncJournal(entryId, backupGson().toJson(watchDesired)))

        assertThrows(IllegalStateException::class.java) {
            reconcileIncomingCompletionSync(
                previous = null, sender = "phone", generation = 1L, journal = journal,
                current = store(locallyEdited), incoming = store(watchDesired),
                incomingHistoryIds = setOf(entryId), incomingSetHistories = listOf(completedHistory),
            )
        }
    }

    @Test fun archivedPhoneVersionDoesNotBlockThePhone() {
        val template = templateWorkout()
        val exercise = template.workoutComponents.single() as Exercise
        val phone = template.copy(workoutComponents = listOf(exercise.copy(notes = "changed")))
        fun reconcile(incoming: Workout) = reconcileIncomingCompletionSync(
            previous = null, sender = "phone", generation = 1L,
            journal = listOf(CompletionSyncJournal(entryId, backupGson().toJson(template))),
            current = store(template), incoming = store(incoming),
            incomingHistoryIds = setOf(entryId), incomingSetHistories = emptyList(),
        )

        val archived = phone.copy(isActive = false, nextVersionId = UUID.randomUUID())
        assertEquals(listOf(entryId), reconcile(archived).journalIds)
        assertThrows(IllegalStateException::class.java) { reconcile(phone) }
    }
}
