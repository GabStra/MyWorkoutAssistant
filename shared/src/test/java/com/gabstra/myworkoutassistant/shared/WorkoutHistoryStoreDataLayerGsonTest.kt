package com.gabstra.myworkoutassistant.shared

import com.gabstra.myworkoutassistant.shared.adapters.ExerciseSessionSnapshotAdapter
import com.gabstra.myworkoutassistant.shared.adapters.LocalDateAdapter
import com.gabstra.myworkoutassistant.shared.adapters.LocalDateTimeAdapter
import com.gabstra.myworkoutassistant.shared.adapters.LocalTimeAdapter
import com.gabstra.myworkoutassistant.shared.adapters.SetAdapter
import com.gabstra.myworkoutassistant.shared.adapters.SetDataAdapter
import com.gabstra.myworkoutassistant.shared.adapters.UIntAdapter
import com.gabstra.myworkoutassistant.shared.adapters.WorkoutHistoryAdapter
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetData
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.workout.model.WorkoutSessionEndReason
import com.gabstra.myworkoutassistant.shared.sets.Set
import com.google.gson.Gson
import com.google.gson.GsonBuilder
import com.google.gson.ReflectionAccessFilter
import com.google.gson.JsonParser
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.UUID

/**
 * Mirrors Gson registration on Wear [sendWorkoutHistoryStore] and mobile
 * [com.gabstra.myworkoutassistant.DataLayerListenerService] workoutHistoryGson
 * so polymorphic [SetData] round-trips match the Data Layer JSON contract.
 */
class WorkoutHistoryStoreDataLayerGsonTest {

    @Test
    fun cyclingPowerSamplesRoundTripAndLegacyHistoryDefaultsToEmpty() {
        val historyId = UUID.randomUUID()
        val history = syntheticHistoryStore(syntheticOrderedSet(historyId)).WorkoutHistory.copy(
            cyclingPowerSamples = listOf(
                com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerHistorySample(
                    123456L, 200, 85f, 49f, UUID.randomUUID(), UUID.randomUUID(), UUID.randomUUID(), 123_000_000L,
                ),
                com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerHistorySample(123789L, 0, null, null),
            ),
        )
        val gson = dataLayerWorkoutHistoryGson()
        val json = gson.toJsonTree(history).asJsonObject
        assertEquals(history.cyclingPowerSamples, gson.fromJson(json, WorkoutHistory::class.java).cyclingPowerSamples)
        json.remove("cyclingPowerSamples")
        assertTrue(gson.fromJson(json, WorkoutHistory::class.java).cyclingPowerSamples.isEmpty())
    }

    /**
     * Mirrors the production Wear sender ([com.gabstra.myworkoutassistant.data.sendWorkoutHistoryStore])
     * and mobile receiver builders, including the explicit [UIntAdapter] that keeps nullable `UInt?`
     * fields out of Gson's reflective value-class path.
     *
     * @param blockReflectiveUInt when true, simulates an Android runtime that cannot reflectively
     *   write `kotlin.UInt`'s backing field, proving the explicit adapter is what preserves the value.
     */
    private fun dataLayerWorkoutHistoryGson(blockReflectiveUInt: Boolean = false): Gson {
        val builder = GsonBuilder()
            .registerTypeAdapter(LocalDate::class.java, LocalDateAdapter())
            .registerTypeAdapter(LocalTime::class.java, LocalTimeAdapter())
            .registerTypeAdapter(LocalDateTime::class.java, LocalDateTimeAdapter())
            .registerTypeAdapter(Set::class.java, SetAdapter())
            .registerTypeAdapter(SetData::class.java, SetDataAdapter())
            .registerTypeAdapter(BodyWeightSetData::class.java, SetDataAdapter())
            .registerTypeAdapter(EnduranceSetData::class.java, SetDataAdapter())
            .registerTypeAdapter(TimedDurationSetData::class.java, SetDataAdapter())
            .registerTypeAdapter(RestSetData::class.java, SetDataAdapter())
            .registerTypeAdapter(WeightSetData::class.java, SetDataAdapter())
            .registerTypeAdapter(ExerciseSessionSnapshot::class.java, ExerciseSessionSnapshotAdapter())
            .registerTypeAdapter(WorkoutHistory::class.java, WorkoutHistoryAdapter())
            .registerTypeAdapter(UInt::class.java, UIntAdapter())
        if (blockReflectiveUInt) {
            builder.addReflectionAccessFilter { type ->
                if (type == UInt::class.java) {
                    ReflectionAccessFilter.FilterResult.BLOCK_ALL
                } else {
                    ReflectionAccessFilter.FilterResult.INDECISIVE
                }
            }
        }
        return builder.create()
    }

    private fun syntheticHistoryStore(
        set: SetHistory,
        rest: RestHistory? = null,
        ibiRecords: List<List<Int>> = emptyList()
    ): WorkoutHistoryStore {
        val history = WorkoutHistory(
            id = set.workoutHistoryId!!,
            workoutId = UUID.randomUUID(),
            date = LocalDate.of(2020, 1, 1),
            time = LocalTime.MIDNIGHT,
            startTime = LocalDateTime.of(2020, 1, 1, 0, 0),
            duration = 600,
            heartBeatRecords = listOf(100, 101),
            ibiRecords = ibiRecords,
            isDone = true,
            hasBeenSentToHealth = false,
            globalId = UUID.randomUUID(),
            endReason = WorkoutSessionEndReason.COMPLETED
        )
        return WorkoutHistoryStore(
            WorkoutHistory = history,
            SetHistories = listOf(set),
            ExerciseInfos = emptyList(),
            WorkoutRecord = null,
            ExerciseSessionProgressions = emptyList(),
            RestHistories = listOfNotNull(rest)
        )
    }

    private fun syntheticOrderedSet(workoutHistoryId: UUID) = SetHistory(
        id = UUID.randomUUID(),
        workoutHistoryId = workoutHistoryId,
        exerciseId = UUID.randomUUID(),
        setId = UUID.randomUUID(),
        order = 5u,
        startTime = LocalDateTime.of(2020, 1, 1, 0, 0),
        endTime = LocalDateTime.of(2020, 1, 1, 0, 1),
        setData = WeightSetData(10, 20.0, 200.0),
        skipped = false,
        supersetRound = 2u,
        supersetExerciseIndex = 1u,
        executionSequence = 22u,
        version = 3u
    )

    private fun syntheticRest(workoutHistoryId: UUID) = RestHistory(
        id = UUID.randomUUID(),
        workoutHistoryId = workoutHistoryId,
        scope = RestHistoryScope.INTRA_EXERCISE,
        executionSequence = 8u,
        setData = RestSetData(0, 60),
        startTime = LocalDateTime.of(2020, 1, 1, 0, 1),
        endTime = LocalDateTime.of(2020, 1, 1, 0, 2),
        restSetId = UUID.randomUUID(),
        order = 3u,
        version = 4u
    )

    @Test
    fun roundTrip_withEnduranceSetData_preservesSetDataType() {
        val gson = dataLayerWorkoutHistoryGson()
        val whId = UUID.randomUUID()
        val workoutId = UUID.randomUUID()
        val workoutHistory = WorkoutHistory(
            id = whId,
            workoutId = workoutId,
            date = LocalDate.of(2024, 6, 1),
            time = LocalTime.MIDNIGHT,
            startTime = LocalDateTime.of(2024, 6, 1, 0, 0),
            duration = 0,
            heartBeatRecords = emptyList(),
            isDone = true,
            hasBeenSentToHealth = false,
            globalId = UUID.randomUUID(),
            recurringSessionId = UUID.randomUUID(),
            origin = WorkoutHistoryOrigin.USER_IMPORTED,
            startTimeKnown = false,
            durationKnown = false
        )
        val exerciseId = UUID.randomUUID()
        val setHistory = SetHistory(
            id = UUID.randomUUID(),
            workoutHistoryId = whId,
            exerciseId = exerciseId,
            setId = UUID.randomUUID(),
            order = 0u,
            startTime = null,
            endTime = null,
            setData = EnduranceSetData(0, 120, true, true, true),
            skipped = false,
            recurringExerciseId = UUID.randomUUID(),
            exerciseDefinitionIdSnapshot = UUID.randomUUID(),
            exerciseTypeSnapshot = "WEIGHT",
            exerciseNameSnapshot = "Press — dumbbell substitution"
        )
        val original = WorkoutHistoryStore(
            WorkoutHistory = workoutHistory,
            SetHistories = listOf(setHistory),
            ExerciseInfos = emptyList(),
            WorkoutRecord = null,
            ExerciseSessionProgressions = emptyList()
        )
        val json = gson.toJson(original)
        val parsed = gson.fromJson(json, WorkoutHistoryStore::class.java)
        assertTrue(parsed.SetHistories.single().setData is EnduranceSetData)
        assertEquals(workoutHistory.recurringSessionId, parsed.WorkoutHistory.recurringSessionId)
        assertEquals(WorkoutHistoryOrigin.USER_IMPORTED, parsed.WorkoutHistory.origin)
        assertEquals(false, parsed.WorkoutHistory.startTimeKnown)
        assertEquals(false, parsed.WorkoutHistory.durationKnown)
        assertEquals(null, parsed.SetHistories.single().startTime)
        assertEquals(null, parsed.SetHistories.single().endTime)
        assertEquals(setHistory.exerciseNameSnapshot, parsed.SetHistories.single().exerciseNameSnapshot)
        assertEquals(setHistory.recurringExerciseId, parsed.SetHistories.single().recurringExerciseId)
        assertEquals(setHistory.exerciseDefinitionIdSnapshot, parsed.SetHistories.single().exerciseDefinitionIdSnapshot)
        assertEquals(setHistory.exerciseTypeSnapshot, parsed.SetHistories.single().exerciseTypeSnapshot)
        val ed = parsed.SetHistories.single().setData as EnduranceSetData
        assertEquals(120, ed.endTimer)
    }

    @Test
    fun sourceNoteIsAbsentFromSerializedHistoryAndIgnoredWhenLegacyJsonContainsIt() {
        val gson = dataLayerWorkoutHistoryGson()
        val history = WorkoutHistory(
            id = UUID.randomUUID(),
            workoutId = UUID.randomUUID(),
            date = LocalDate.of(2024, 6, 3),
            time = LocalTime.MIDNIGHT,
            startTime = LocalDateTime.of(2024, 6, 3, 0, 0),
            duration = 0,
            heartBeatRecords = emptyList(),
            isDone = true,
            hasBeenSentToHealth = false,
            globalId = UUID.randomUUID(),
            origin = WorkoutHistoryOrigin.USER_IMPORTED,
            startTimeKnown = false,
            durationKnown = false
        )
        val original = WorkoutHistoryStore(
            WorkoutHistory = history,
            SetHistories = emptyList(),
            ExerciseInfos = emptyList(),
            WorkoutRecord = null,
            ExerciseSessionProgressions = emptyList()
        )
        val json = gson.toJson(original)
        assertFalse(json.contains("sourceNote"))

        val legacyJson = JsonParser.parseString(json).asJsonObject.apply {
            getAsJsonObject("WorkoutHistory").addProperty("sourceNote", "legacy paper log")
        }
        val parsed = gson.fromJson(legacyJson, WorkoutHistoryStore::class.java)
        assertEquals(history.id, parsed.WorkoutHistory.id)
        assertEquals(WorkoutHistoryOrigin.USER_IMPORTED, parsed.WorkoutHistory.origin)
    }

    @Test
    fun roundTrip_withTimedDurationSetData_preservesSetDataType() {
        val gson = dataLayerWorkoutHistoryGson()
        val whId = UUID.randomUUID()
        val workoutId = UUID.randomUUID()
        val workoutHistory = WorkoutHistory(
            id = whId,
            workoutId = workoutId,
            date = LocalDate.of(2024, 6, 2),
            time = LocalTime.of(10, 0),
            startTime = LocalDateTime.of(2024, 6, 2, 10, 0),
            duration = 600,
            heartBeatRecords = emptyList(),
            isDone = true,
            hasBeenSentToHealth = false,
            globalId = UUID.randomUUID()
        )
        val setHistory = SetHistory(
            id = UUID.randomUUID(),
            workoutHistoryId = whId,
            exerciseId = UUID.randomUUID(),
            setId = UUID.randomUUID(),
            order = 0u,
            startTime = LocalDateTime.of(2024, 6, 2, 10, 0),
            endTime = LocalDateTime.of(2024, 6, 2, 10, 3),
            setData = TimedDurationSetData(0, 90, false, true, false),
            skipped = false
        )
        val original = WorkoutHistoryStore(
            WorkoutHistory = workoutHistory,
            SetHistories = listOf(setHistory),
            ExerciseInfos = emptyList(),
            WorkoutRecord = null,
            ExerciseSessionProgressions = emptyList()
        )
        val json = gson.toJson(original)
        val parsed = gson.fromJson(json, WorkoutHistoryStore::class.java)
        assertTrue(parsed.SetHistories.single().setData is TimedDurationSetData)
        val td = parsed.SetHistories.single().setData as TimedDurationSetData
        assertEquals(90, td.endTimer)
    }

    @Test
    fun roundTrip_preservesNullableUIntOrderingAndIbiRecords() {
        val gson = dataLayerWorkoutHistoryGson()
        val whId = UUID.randomUUID()
        val store = syntheticHistoryStore(
            set = syntheticOrderedSet(whId),
            rest = syntheticRest(whId),
            ibiRecords = listOf(listOf(111, 222), listOf(333))
        )

        val parsed = gson.fromJson(gson.toJson(store), WorkoutHistoryStore::class.java)
        val set = parsed.SetHistories.single()
        val rest = parsed.RestHistories.single()

        assertEquals(22u, set.executionSequence)
        assertEquals(2u, set.supersetRound)
        assertEquals(1u, set.supersetExerciseIndex)
        assertEquals(5u, set.order)
        assertEquals(3u, set.version)
        assertEquals(8u, rest.executionSequence)
        assertEquals(3u, rest.order)
        assertEquals(listOf(listOf(111, 222), listOf(333)), parsed.WorkoutHistory.ibiRecords)
    }

    @Test
    fun nullableUIntSerializesLegacyDataShapeWhileNonNullStaysNumber() {
        val gson = dataLayerWorkoutHistoryGson()
        val whId = UUID.randomUUID()
        val store = syntheticHistoryStore(syntheticOrderedSet(whId))
        val root = JsonParser.parseString(gson.toJson(store)).asJsonObject
        val setJson = root.getAsJsonArray("SetHistories").single().asJsonObject

        // Nullable UInt? fields keep the reflective `{"data": N}` shape old peers expect.
        assertEquals(22, setJson.getAsJsonObject("executionSequence").get("data").asInt)
        assertEquals(2, setJson.getAsJsonObject("supersetRound").get("data").asInt)
        // Non-null UInt fields are inlined primitives and must stay plain numbers.
        assertTrue(setJson.get("order").isJsonPrimitive)
        assertTrue(setJson.get("version").isJsonPrimitive)
    }

    @Test
    fun deserializesLegacyPayloadWithoutIbiAndDataObject() {
        val gson = dataLayerWorkoutHistoryGson()
        val whId = UUID.randomUUID()
        val exerciseId = UUID.randomUUID()
        val setId = UUID.randomUUID()
        val setHistoryId = UUID.randomUUID()
        val globalId = UUID.randomUUID()
        val legacyJson = """
            {"WorkoutHistory":{"id":"$whId","workoutId":"$exerciseId","date":"2020-01-01",
            "time":"00:00","startTime":"2020-01-01T00:00","duration":0,"heartBeatRecords":[],
            "isDone":true,"hasBeenSentToHealth":false,"globalId":"$globalId","version":1},
            "SetHistories":[{"id":"$setHistoryId","workoutHistoryId":"$whId","setId":"$setId",
            "order":5,"startTime":null,"endTime":null,
            "setData":{"type":"WeightSetData","actualReps":10,"actualWeight":20.0,"volume":200.0,"subCategory":"WorkSet"},
            "skipped":false,"supersetRound":{"data":2},"supersetExerciseIndex":{"data":1},
            "executionSequence":{"data":22},"version":3}],
            "RestHistories":[],"ExerciseInfos":[],"WorkoutRecord":null,"ExerciseSessionProgressions":[]}
        """.trimIndent()

        val parsed = gson.fromJson(legacyJson, WorkoutHistoryStore::class.java)
        val set = parsed.SetHistories.single()
        assertEquals(22u, set.executionSequence)
        assertEquals(2u, set.supersetRound)
        assertEquals(1u, set.supersetExerciseIndex)
        // Pre-IBI payloads must still load with an empty list.
        assertTrue(parsed.WorkoutHistory.ibiRecords.isEmpty())
    }

    @Test
    fun nullableUIntSurvivesWhenReflectiveUIntAccessIsBlocked() {
        // On Android the reflective write to kotlin.UInt's final `data` field silently left 0.
        // Blocking reflective access to UInt reproduces that broken path on the JVM; the explicit
        // UIntAdapter must still round-trip the value.
        val gson = dataLayerWorkoutHistoryGson(blockReflectiveUInt = true)
        val whId = UUID.randomUUID()
        val store = syntheticHistoryStore(syntheticOrderedSet(whId), syntheticRest(whId))

        val parsed = gson.fromJson(gson.toJson(store), WorkoutHistoryStore::class.java)
        assertEquals(22u, parsed.SetHistories.single().executionSequence)
        assertEquals(2u, parsed.SetHistories.single().supersetRound)
        assertEquals(1u, parsed.SetHistories.single().supersetExerciseIndex)
        assertEquals(8u, parsed.RestHistories.single().executionSequence)
    }
}
