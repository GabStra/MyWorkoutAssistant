package com.gabstra.myworkoutassistant.shared

import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.google.gson.JsonObject
import com.google.gson.JsonParseException
import com.google.gson.JsonParser
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDateTime
import java.util.UUID

/**
 * Regression coverage for the phone -> Wear AppBackup transport that serializes Kotlin [UInt].
 *
 * These tests use the real production serializer ([fromAppBackupToJSON]) and the real production
 * parser ([fromJSONtoAppBackup]) rather than rebuilt Gson instances. They pin two things:
 *  - a nullable `UInt?` in [SetHistory]/[RestHistory] metadata survives the exact wire path; and
 *  - a payload produced by a minified build (where R8 renamed `kotlin.UInt.data`, e.g. to `c`/`d`)
 *    still parses, while ambiguous/non-numeric legacy objects are rejected instead of guessed.
 */
class UIntWireCompatibilityTest {

    @Test
    fun fromAppBackupToJSON_roundTripsNullableUIntSetAndRestMetadata() {
        val backup = backupWithUIntMetadata()

        val json = fromAppBackupToJSON(backup)
        val decoded = fromJSONtoAppBackup(json)

        val decodedSet = decoded.SetHistories.first { it.id == SET_WITH_UINT_ID }
        assertEquals(3u, decodedSet.order)
        assertEquals(2u, decodedSet.supersetRound)
        assertEquals(1u, decodedSet.supersetExerciseIndex)
        assertEquals(4u, decodedSet.executionSequence)
        assertEquals(5u, decodedSet.version)

        val decodedSetWithoutUInt = decoded.SetHistories.first { it.id == SET_WITHOUT_UINT_ID }
        assertNull(decodedSetWithoutUInt.supersetRound)
        assertNull(decodedSetWithoutUInt.supersetExerciseIndex)
        assertNull(decodedSetWithoutUInt.executionSequence)

        val decodedRest = decoded.RestHistories!!.single()
        assertEquals(6u, decodedRest.order)
        assertEquals(7u, decodedRest.executionSequence)
    }

    @Test
    fun actualProducerSerializesNullableUIntsWithTheStableDataField() {
        val set = setJson(fromAppBackupToJSON(backupWithUIntMetadata()), SET_WITH_UINT_ID)

        // The adapter owns the wire field name so a minified producer cannot invent an obfuscated
        // key that only that exact build understands.
        assertEquals(setOf("data"), set.getAsJsonObject("supersetRound").keySet())
        assertEquals(setOf("data"), set.getAsJsonObject("supersetExerciseIndex").keySet())
        assertEquals(setOf("data"), set.getAsJsonObject("executionSequence").keySet())
        assertEquals(2L, set.getAsJsonObject("supersetRound").get("data").asLong)
        assertEquals(1L, set.getAsJsonObject("supersetExerciseIndex").get("data").asLong)
        assertEquals(4L, set.getAsJsonObject("executionSequence").get("data").asLong)
    }

    @Test
    fun actualConsumerReadsLegacyObfuscatedSingleFieldBoxedUIntPayloads() {
        // Release mapping.txt showed kotlin.UInt.data -> c on the sender and -> d on the watch, so
        // an older minified payload can legitimately carry any single obfuscated field name.
        val obfuscated = fromAppBackupToJSON(backupWithUIntMetadata())
            .replace("\"supersetRound\":{\"data\":2}", "\"supersetRound\":{\"c\":2}")
            .replace("\"supersetExerciseIndex\":{\"data\":1}", "\"supersetExerciseIndex\":{\"d\":1}")
            .replace("\"executionSequence\":{\"data\":4}", "\"executionSequence\":{\"c\":4}")
        assertTrue(obfuscated.contains("\"supersetRound\":{\"c\":2}"))
        assertTrue(obfuscated.contains("\"supersetExerciseIndex\":{\"d\":1}"))

        val decoded = fromJSONtoAppBackup(obfuscated)

        val decodedSet = decoded.SetHistories.first { it.id == SET_WITH_UINT_ID }
        assertEquals(2u, decodedSet.supersetRound)
        assertEquals(1u, decodedSet.supersetExerciseIndex)
        assertEquals(4u, decodedSet.executionSequence)
    }

    @Test
    fun actualConsumerRejectsAmbiguousOrNonNumericLegacyUIntObjects() {
        val json = fromAppBackupToJSON(backupWithUIntMetadata())

        val ambiguous = json.replace(
            "\"supersetRound\":{\"data\":2}",
            "\"supersetRound\":{\"c\":2,\"d\":2}",
        )
        assertThrows(JsonParseException::class.java) { fromJSONtoAppBackup(ambiguous) }

        val nonNumeric = json.replace(
            "\"supersetRound\":{\"data\":2}",
            "\"supersetRound\":{\"c\":true}",
        )
        assertThrows(JsonParseException::class.java) { fromJSONtoAppBackup(nonNumeric) }

        val empty = json.replace(
            "\"supersetRound\":{\"data\":2}",
            "\"supersetRound\":{}",
        )
        assertThrows(JsonParseException::class.java) { fromJSONtoAppBackup(empty) }
    }

    private fun setJson(json: String, id: UUID): JsonObject =
        JsonParser.parseString(json).asJsonObject
            .getAsJsonArray("SetHistories")
            .map { it.asJsonObject }
            .first { it.get("id").asString == id.toString() }

    private fun backupWithUIntMetadata(): AppBackup {
        val now = LocalDateTime.of(2026, 4, 17, 12, 0)
        val workoutHistoryId = UUID.fromString("00000000-0000-0000-0000-000000000001")
        val setWithUInt = SetHistory(
            id = SET_WITH_UINT_ID,
            workoutHistoryId = workoutHistoryId,
            setId = UUID.fromString("00000000-0000-0000-0000-000000000020"),
            order = 3u,
            startTime = now,
            endTime = now.plusMinutes(1),
            setData = WeightSetData(8, 60.0, 60.0, SetSubCategory.WorkSet),
            skipped = false,
            supersetRound = 2u,
            supersetExerciseIndex = 1u,
            executionSequence = 4u,
            version = 5u,
        )
        val setWithoutUInt = SetHistory(
            id = SET_WITHOUT_UINT_ID,
            workoutHistoryId = workoutHistoryId,
            setId = UUID.fromString("00000000-0000-0000-0000-000000000021"),
            order = 0u,
            startTime = now,
            endTime = now.plusMinutes(1),
            setData = WeightSetData(8, 60.0, 60.0, SetSubCategory.WorkSet),
            skipped = false,
        )
        val rest = RestHistory(
            id = UUID.fromString("00000000-0000-0000-0000-000000000003"),
            workoutHistoryId = workoutHistoryId,
            scope = RestHistoryScope.INTRA_EXERCISE,
            executionSequence = 7u,
            setData = RestSetData(90, 90, SetSubCategory.WorkSet),
            startTime = now,
            endTime = now.plusSeconds(90),
            restSetId = UUID.fromString("00000000-0000-0000-0000-000000000004"),
            order = 6u,
        )
        return AppBackup(
            WorkoutStore = WorkoutStore(
                birthDateYear = 1990,
                weightKg = 80.0,
                progressionPercentageAmount = 0.0,
            ),
            WorkoutHistories = emptyList(),
            SetHistories = listOf(setWithUInt, setWithoutUInt),
            ExerciseInfos = emptyList(),
            WorkoutSchedules = emptyList(),
            WorkoutRecords = emptyList(),
            ExerciseSessionProgressions = emptyList(),
            RestHistories = listOf(rest),
            ProfileId = "11111111-1111-1111-1111-111111111111",
            ProfileName = "Alice",
            IncludeWorkoutStore = true,
        )
    }

    private companion object {
        val SET_WITH_UINT_ID: UUID = UUID.fromString("00000000-0000-0000-0000-000000000010")
        val SET_WITHOUT_UINT_ID: UUID = UUID.fromString("00000000-0000-0000-0000-000000000011")
    }
}
