package com.gabstra.myworkoutassistant.shared.adapters

import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryOrigin
import com.gabstra.myworkoutassistant.shared.workout.model.WorkoutSessionEndReason
import com.gabstra.myworkoutassistant.shared.running.RunningResult
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerHistorySample
import com.google.gson.JsonDeserializationContext
import com.google.gson.JsonDeserializer
import com.google.gson.JsonElement
import com.google.gson.JsonPrimitive
import com.google.gson.reflect.TypeToken
import java.lang.reflect.Type
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.UUID

class WorkoutHistoryAdapter : JsonDeserializer<WorkoutHistory> {
    override fun deserialize(
        json: JsonElement,
        typeOfT: Type,
        context: JsonDeserializationContext
    ): WorkoutHistory {
        val jsonObject = json.asJsonObject
        val workoutId = context.deserialize<UUID>(jsonObject.get("workoutId"), UUID::class.java)
        return WorkoutHistory(
            id = context.deserialize(jsonObject.get("id"), UUID::class.java),
            workoutId = workoutId,
            date = context.deserialize(jsonObject.get("date"), LocalDate::class.java),
            time = context.deserialize(jsonObject.get("time"), LocalTime::class.java),
            startTime = context.deserialize(jsonObject.get("startTime"), LocalDateTime::class.java),
            duration = jsonObject.get("duration")?.asInt ?: 0,
            heartBeatRecords = jsonObject.get("heartBeatRecords")
                ?.takeIf { it.isJsonArray }
                ?.asJsonArray
                ?.mapNotNull(::parseHeartBeatRecord)
                ?: emptyList(),
            ibiRecords = jsonObject.get("ibiRecords")
                ?.takeIf { it.isJsonArray }
                ?.asJsonArray
                ?.mapNotNull(::parseIbiRecord)
                ?: emptyList(),
            isDone = jsonObject.get("isDone")?.asBoolean ?: false,
            hasBeenSentToHealth = jsonObject.get("hasBeenSentToHealth")?.asBoolean ?: false,
            globalId = jsonObject.get("globalId")?.let {
                context.deserialize<UUID>(it, UUID::class.java)
            } ?: workoutId,
            version = jsonObject.get("version")?.asLong?.toUInt() ?: 0u,
            endReason = jsonObject.get("endReason")
                ?.takeUnless { it.isJsonNull }
                ?.asString
                ?.let { runCatching { WorkoutSessionEndReason.valueOf(it) }.getOrNull() }
                ?: WorkoutSessionEndReason.COMPLETED,
            runningResults = jsonObject.get("runningResults")
                ?.takeUnless { it.isJsonNull }
                ?.let { context.deserialize<List<RunningResult>>(it, object : TypeToken<List<RunningResult>>() {}.type) }
                ?: emptyList(),
            restRmssdMs = jsonObject.get("restRmssdMs")?.takeUnless { it.isJsonNull }?.asDouble,
            restSdnnMs = jsonObject.get("restSdnnMs")?.takeUnless { it.isJsonNull }?.asDouble,
            sweatLossMl = jsonObject.get("sweatLossMl")?.takeUnless { it.isJsonNull }?.asInt,
            skinTempStartC = jsonObject.get("skinTempStartC")?.takeUnless { it.isJsonNull }?.asFloat,
            skinTempMaxC = jsonObject.get("skinTempMaxC")?.takeUnless { it.isJsonNull }?.asFloat,
            heartRateSource = jsonObject.get("heartRateSource")?.takeUnless { it.isJsonNull }?.asString,
            heartRateStreams = jsonObject.get("heartRateStreams")
                ?.takeIf { it.isJsonObject }
                ?.let {
                    context.deserialize<Map<String, List<Int>>>(
                        it,
                        object : TypeToken<Map<String, List<Int>>>() {}.type
                    )
                }
                ?: emptyMap(),
            heartRateStreamTimes = jsonObject.get("heartRateStreamTimes")
                ?.takeIf { it.isJsonObject }
                ?.let {
                    context.deserialize<Map<String, List<Long>>>(
                        it,
                        object : TypeToken<Map<String, List<Long>>>() {}.type
                    )
                }
                ?: emptyMap(),
            heartRateStreamsStartEpochMs = jsonObject.get("heartRateStreamsStartEpochMs")
                ?.takeUnless { it.isJsonNull }
                ?.asLong,
            recordedWorkoutName = jsonObject.get("recordedWorkoutName")?.takeUnless { it.isJsonNull }?.asString,
            recordedPrescriptionLabel = jsonObject.get("recordedPrescriptionLabel")?.takeUnless { it.isJsonNull }?.asString,
            recordedPrescriptionOrdinal = jsonObject.get("recordedPrescriptionOrdinal")?.takeUnless { it.isJsonNull }?.asInt,
            recurringSessionId = jsonObject.get("recurringSessionId")
                ?.takeUnless { it.isJsonNull }?.asString?.let(UUID::fromString),
            origin = jsonObject.get("origin")
                ?.takeUnless { it.isJsonNull }?.asString
                ?.let { runCatching { WorkoutHistoryOrigin.valueOf(it) }.getOrNull() }
                ?: WorkoutHistoryOrigin.RECORDED,
            startTimeKnown = jsonObject.get("startTimeKnown")?.asBoolean ?: true,
            durationKnown = jsonObject.get("durationKnown")?.asBoolean ?: true,
            completionSessionStart = jsonObject.get("completionSessionStart")?.takeUnless { it.isJsonNull }?.asString,
            cyclingPowerSamples = jsonObject.get("cyclingPowerSamples")
                ?.takeIf { it.isJsonArray }
                ?.let { context.deserialize<List<CyclingPowerHistorySample>>(it, object : TypeToken<List<CyclingPowerHistorySample>>() {}.type) }
                ?: emptyList()
        )
    }

    private fun parseHeartBeatRecord(element: JsonElement): Int? {
        val primitive = element as? JsonPrimitive ?: return null
        return when {
            primitive.isNumber -> primitive.asDouble.toInt()
            primitive.isString -> primitive.asString.toDoubleOrNull()?.toInt()
            else -> null
        }
    }

    /** Each IBI tick is a JSON array of per-beat intervals; skip malformed entries. */
    private fun parseIbiRecord(element: JsonElement): List<Int>? {
        val array = element.takeIf { it.isJsonArray }?.asJsonArray ?: return null
        return array.mapNotNull { beat ->
            val primitive = beat as? JsonPrimitive ?: return@mapNotNull null
            when {
                primitive.isNumber -> primitive.asDouble.toInt()
                primitive.isString -> primitive.asString.toDoubleOrNull()?.toInt()
                else -> null
            }
        }
    }
}
