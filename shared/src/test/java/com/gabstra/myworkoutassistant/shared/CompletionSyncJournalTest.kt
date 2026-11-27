package com.gabstra.myworkoutassistant.shared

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
}
