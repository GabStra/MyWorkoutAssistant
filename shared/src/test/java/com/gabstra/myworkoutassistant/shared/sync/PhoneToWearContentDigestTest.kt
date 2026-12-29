package com.gabstra.myworkoutassistant.shared.sync

import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Test
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.UUID

class PhoneToWearContentDigestTest {

    @Test
    fun `digest is stable regardless of dao row order and sync identity`() {
        val a = baseBackup(histories = listOf(history(HISTORY_A), history(HISTORY_B)))
        val reordered = a.copy(
            WorkoutHistories = a.WorkoutHistories.reversed(),
            SyncSenderId = "sender-b",
            SyncGeneration = 99L,
        )

        assertEquals(PhoneToWearContentDigest.of(a), PhoneToWearContentDigest.of(reordered))
    }

    @Test
    fun `digest changes when a history payload changes`() {
        val a = baseBackup(histories = listOf(history(HISTORY_A)))
        val b = baseBackup(histories = listOf(history(HISTORY_A, isDone = false)))

        assertNotEquals(PhoneToWearContentDigest.of(a), PhoneToWearContentDigest.of(b))
    }

    @Test
    fun `digest covers set rows and profile identity`() {
        val a = baseBackup(histories = listOf(history(HISTORY_A)))
        val withSet = a.copy(SetHistories = listOf(setHistory(UUID.randomUUID(), reps = 5)))
        val renamed = a.copy(ProfileName = "Bob")

        assertNotEquals(PhoneToWearContentDigest.of(a), PhoneToWearContentDigest.of(withSet))
        assertNotEquals(PhoneToWearContentDigest.of(a), PhoneToWearContentDigest.of(renamed))
    }

    @Test
    fun plannedDigestMatchesFrozenSend() {
        val planned = baseBackup(listOf(history(HISTORY_A))).copy(
            PhoneCompletedHistoryIds = listOf(HISTORY_A),
            PhoneDeletedHistoryIds = emptyList(),
        )
        val snapshot = freezePhoneToWearSendSnapshot(
            planned.copy(SyncSenderId = "phone", SyncGeneration = 1L), null,
        )
        val frozen = com.gabstra.myworkoutassistant.shared.fromJSONtoAppBackup(snapshot.payloadJson)
        assertEquals(PhoneToWearContentDigest.of(planned), PhoneToWearContentDigest.of(frozen))
    }

    private fun baseBackup(histories: List<WorkoutHistory>): AppBackup = AppBackup(
        WorkoutStore = WorkoutStore(
            workouts = emptyList(),
            birthDateYear = 1990,
            weightKg = 80.0,
            progressionPercentageAmount = 0.0,
        ),
        WorkoutHistories = histories,
        SetHistories = emptyList(),
        ExerciseInfos = emptyList(),
        WorkoutSchedules = emptyList(),
        WorkoutRecords = emptyList(),
        ExerciseSessionProgressions = emptyList(),
        ErrorLogs = null,
        RestHistories = emptyList(),
        ProfileId = "profile-alice",
        ProfileName = "Alice",
        IncludeWorkoutStore = true,
    )

    private fun history(id: UUID, isDone: Boolean = true): WorkoutHistory = WorkoutHistory(
        id = id,
        workoutId = WORKOUT_ID,
        date = LocalDate.of(2026, 4, 17),
        time = LocalTime.of(12, 0),
        startTime = NOW,
        duration = 30,
        heartBeatRecords = emptyList(),
        isDone = isDone,
        hasBeenSentToHealth = false,
        globalId = GLOBAL_ID,
    )

    private fun setHistory(id: UUID, reps: Int): SetHistory = SetHistory(
        id = id,
        workoutHistoryId = HISTORY_A,
        exerciseId = EXERCISE_ID,
        setId = SET_DEFINITION_ID,
        order = 0u,
        startTime = NOW,
        endTime = NOW.plusMinutes(1),
        setData = WeightSetData(reps, 50.0, 50.0, SetSubCategory.WorkSet),
        skipped = false,
    )

    private companion object {
        val NOW: LocalDateTime = LocalDateTime.of(2026, 4, 17, 12, 0)
        val WORKOUT_ID: UUID = UUID.fromString("00000000-0000-0000-0000-000000000010")
        val GLOBAL_ID: UUID = UUID.fromString("00000000-0000-0000-0000-000000000019")
        val HISTORY_A: UUID = UUID.fromString("00000000-0000-0000-0000-000000000011")
        val HISTORY_B: UUID = UUID.fromString("00000000-0000-0000-0000-000000000012")
        val EXERCISE_ID: UUID = UUID.fromString("00000000-0000-0000-0000-000000000013")
        val SET_DEFINITION_ID: UUID = UUID.fromString("00000000-0000-0000-0000-000000000014")
    }
}
