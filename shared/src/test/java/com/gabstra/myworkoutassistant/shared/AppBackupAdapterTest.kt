package com.gabstra.myworkoutassistant.shared

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test

class AppBackupAdapterTest {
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
