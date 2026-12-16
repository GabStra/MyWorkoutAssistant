package com.gabstra.myworkoutassistant.shared

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test

class AppBackupAdapterTest {
    @Test
    fun `history content receipts survive transport and legacy backups remain nullable`() {
        val id = java.util.UUID.randomUUID()
        val backup = baseBackup(null).copy(
            PhoneCompletedHistoryIds = listOf(id),
            PhoneCompletedHistoryDigests = mapOf(id.toString() to "receipt"),
            PhoneCompletedHistorySampleComponents = mapOf(id.toString() to mapOf("ibi" to "sample-receipt")),
        )
        val parsed = fromJSONtoAppBackup(fromAppBackupToJSON(backup))
        assertEquals(backup.PhoneCompletedHistoryIds, parsed.PhoneCompletedHistoryIds)
        assertEquals(backup.PhoneCompletedHistoryDigests, parsed.PhoneCompletedHistoryDigests)
        assertEquals(backup.PhoneCompletedHistorySampleComponents, parsed.PhoneCompletedHistorySampleComponents)
        assertNull(fromJSONtoAppBackup(fromAppBackupToJSON(baseBackup(null))).PhoneCompletedHistoryDigests)
        assertNull(fromJSONtoAppBackup(fromAppBackupToJSON(baseBackup(null))).PhoneCompletedHistorySampleComponents)
    }

    @Test
    fun `deletion intent survives backup serialization and old backups remain readable`() {
        val deletedId = java.util.UUID.randomUUID()
        val backup = baseBackup(null).copy(PhoneDeletedHistoryIds = listOf(deletedId))
        assertEquals(listOf(deletedId), fromJSONtoAppBackup(fromAppBackupToJSON(backup)).PhoneDeletedHistoryIds)
        assertNull(fromJSONtoAppBackup(fromAppBackupToJSON(baseBackup(null))).PhoneDeletedHistoryIds)
    }

    @Test
    fun `include workout store survives roundtrip and legacy omission stays null`() {
        val falseBackup = baseBackup(includeWorkoutStore = false)
        val trueBackup = baseBackup(includeWorkoutStore = true)

        assertEquals(
            false,
            fromJSONtoAppBackup(fromAppBackupToJSON(falseBackup)).IncludeWorkoutStore
        )
        assertEquals(
            true,
            fromJSONtoAppBackup(fromAppBackupToJSON(trueBackup)).IncludeWorkoutStore
        )
        val legacyJson = fromAppBackupToJSON(baseBackup(includeWorkoutStore = null))
        assertFalse(legacyJson.contains("IncludeWorkoutStore"))
        assertNull(fromJSONtoAppBackup(legacyJson).IncludeWorkoutStore)
    }

    private fun baseBackup(includeWorkoutStore: Boolean?) = AppBackup(
        WorkoutStore = WorkoutStore(
            birthDateYear = 1990,
            weightKg = 80.0,
            progressionPercentageAmount = 0.0,
        ),
        WorkoutHistories = emptyList(),
        SetHistories = emptyList(),
        ExerciseInfos = emptyList(),
        WorkoutSchedules = emptyList(),
        WorkoutRecords = emptyList(),
        ExerciseSessionProgressions = emptyList(),
        IncludeWorkoutStore = includeWorkoutStore,
    )
}
