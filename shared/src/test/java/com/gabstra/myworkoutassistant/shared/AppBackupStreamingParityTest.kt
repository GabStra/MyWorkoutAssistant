package com.gabstra.myworkoutassistant.shared

import com.gabstra.myworkoutassistant.shared.adapters.AppBackupAdapter
import com.gabstra.myworkoutassistant.shared.sync.SharedStoreTransfer
import org.junit.Assert.assertThrows
import org.junit.Assert.assertNull
import org.junit.Assert.assertEquals
import org.junit.Test
import java.io.StringReader

class AppBackupStreamingParityTest {
    @Test
    fun `reader streaming decoder matches legacy tree adapter across fields nulls and unknowns`() {
        val id = java.util.UUID.randomUUID()
        val backup = AppBackup(
            WorkoutStore = WorkoutStore(birthDateYear = 1990, weightKg = 80.0, progressionPercentageAmount = 0.0),
            WorkoutHistories = emptyList(),
            SetHistories = emptyList(),
            ExerciseInfos = emptyList(),
            WorkoutSchedules = emptyList(),
            WorkoutRecords = emptyList(),
            ExerciseSessionProgressions = emptyList(),
            ErrorLogs = null,
            RestHistories = null,
            ExerciseMovements = emptyList(),
            ProfileId = "profile",
            IncludeWorkoutStore = false,
            SyncGeneration = 9L,
            PhoneCompletedHistoryIds = listOf(id),
            PhoneCompletedHistoryDigests = mapOf(id.toString() to "digest"),
            PhoneCompletedHistorySampleComponents = mapOf(id.toString() to mapOf("ibi" to "receipt")),
            PhoneDeletedHistoryIds = emptyList(),
        )
        val json = fromAppBackupToJSON(backup)
        val legacyGson = backupGson().newBuilder()
            .registerTypeAdapter(AppBackup::class.java, AppBackupAdapter())
            .create()
        val expected = legacyGson.fromJson(json, AppBackup::class.java)
        val withUnknown = json.dropLast(1) + ",\"futureField\":{\"large\":[1,2,3]}}"

        assertEquals(expected, fromJSONtoAppBackup(StringReader(withUnknown)))
        assertEquals(expected, fromJSONtoAppBackup(StringReader(json)))
    }

    @Test
    fun sharedReferencePreservesPersonalDataAndRejectsAChangedBase() {
        val store = WorkoutStore(birthDateYear = 1990, weightKg = 80.0, progressionPercentageAmount = 2.5)
        val backup = AppBackup(store, emptyList(), emptyList(), emptyList(), emptyList(), emptyList(), emptyList())
        val json = fromAppBackupToJSON(backup)
        val decoded = fromJSONtoAppBackup(json).WorkoutStore
        val shared = decoded.sharedContentOnly()
        val proof = java.security.MessageDigest.getInstance("SHA-256")
            .digest(fromWorkoutStoreToJSON(shared).toByteArray())
        assertNull(SharedStoreTransfer.encode(json, store, decoded, ByteArray(32)))
        val wire = requireNotNull(SharedStoreTransfer.encode(json, store, decoded, proof))
        val body = SharedStoreTransfer.open(wire.inputStream())
        val partial = body.gzip.bufferedReader().use { fromJSONtoAppBackup(it) }
        assertEquals(decoded, body.resolve(shared, partial.WorkoutStore))
        assertThrows(IllegalStateException::class.java) {
            body.resolve(shared.copy(schemaVersion = 0), partial.WorkoutStore)
        }
    }
}
