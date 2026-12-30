package com.gabstra.myworkoutassistant.shared.adapters

import com.gabstra.myworkoutassistant.shared.HeartRateSource
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.workoutcomponents.WorkoutComponent
import com.google.gson.JsonDeserializationContext
import com.google.gson.JsonDeserializer
import com.google.gson.JsonElement
import com.google.gson.JsonParseException
import com.google.gson.JsonArray
import com.google.gson.JsonNull
import com.google.gson.JsonSerializationContext
import com.google.gson.JsonSerializer
import java.time.format.DateTimeParseException
import com.google.gson.reflect.TypeToken
import java.time.LocalDate
import java.lang.reflect.Type
import java.util.UUID

/** Omit empty dates to preserve the serialized form used by legacy backup hashes. */
class ScheduledDatesSerializer : JsonSerializer<List<LocalDate>> {
    override fun serialize(src: List<LocalDate>, type: Type, context: JsonSerializationContext): JsonElement =
        if (src.isEmpty()) JsonNull.INSTANCE else JsonArray().apply { src.forEach { add(it.toString()) } }
}

private fun readScheduledDates(value: JsonElement?): List<LocalDate> {
    if (value == null || value.isJsonNull) return emptyList()
    if (!value.isJsonArray) throw JsonParseException("scheduledDates must be an array")
    return value.asJsonArray.map { date ->
        if (!date.isJsonPrimitive || !date.asJsonPrimitive.isString) {
            throw JsonParseException("Expected an ISO local date in scheduledDates")
        }
        try {
            LocalDate.parse(date.asString)
        } catch (error: DateTimeParseException) {
            throw JsonParseException("Invalid workout date in scheduledDates", error)
        }
    }.distinct().sorted()
}

class WorkoutAdapter : JsonDeserializer<Workout> {
    override fun deserialize(
        json: JsonElement,
        typeOfT: Type,
        context: JsonDeserializationContext,
    ): Workout {
        val jsonObject = json.asJsonObject
        val workoutComponentsType = object : TypeToken<List<WorkoutComponent>>() {}.type
        val heartRateSource = jsonObject.get("heartRateSource")
            ?.takeUnless { it.isJsonNull }
            ?.asString
            ?.let { value -> runCatching { HeartRateSource.valueOf(value) }.getOrNull() }
            ?: if (jsonObject.get("usePolarDevice")?.asBoolean == true) {
                HeartRateSource.POLAR_BLE
            } else {
                HeartRateSource.WATCH_SENSOR
            }

        val heartRateSources = jsonObject.get("heartRateSources")
            ?.takeIf { it.isJsonArray }
            ?.asJsonArray
            ?.mapNotNull { element ->
                element.takeUnless { it.isJsonNull }?.asString?.let { value ->
                    runCatching { HeartRateSource.valueOf(value) }.getOrNull()
                }
            }
            ?.toSet()
            ?: emptySet()

        return Workout(
            id = UUID.fromString(jsonObject.get("id").asString),
            name = jsonObject.get("name").asString,
            description = jsonObject.get("description").asString,
            workoutComponents = context.deserialize(jsonObject.get("workoutComponents"), workoutComponentsType)
                ?: emptyList(),
            order = jsonObject.get("order")?.asInt ?: 0,
            enabled = jsonObject.get("enabled")?.asBoolean ?: true,
            heartRateSource = heartRateSource,
            heartRateSources = heartRateSources,
            scheduledDates = readScheduledDates(jsonObject.get("scheduledDates")),
            creationDate = context.deserialize(jsonObject.get("creationDate"), LocalDate::class.java),
            previousVersionId = jsonObject.get("previousVersionId")
                ?.takeUnless { it.isJsonNull }
                ?.asString
                ?.let(UUID::fromString),
            nextVersionId = jsonObject.get("nextVersionId")
                ?.takeUnless { it.isJsonNull }
                ?.asString
                ?.let(UUID::fromString),
            isActive = jsonObject.get("isActive")?.asBoolean ?: true,
            timesCompletedInAWeek = jsonObject.get("timesCompletedInAWeek")
                ?.takeUnless { it.isJsonNull }
                ?.asInt,
            globalId = jsonObject.get("globalId")
                ?.takeUnless { it.isJsonNull }
                ?.asString
                ?.let(UUID::fromString)
                ?: UUID.randomUUID(),
            type = jsonObject.get("type")?.asInt ?: 0,
            workoutPlanId = jsonObject.get("workoutPlanId")
                ?.takeUnless { it.isJsonNull }
                ?.asString
                ?.let(UUID::fromString),
            recurringSessionId = jsonObject.get("recurringSessionId")
                ?.takeUnless { it.isJsonNull }?.asString?.let(UUID::fromString),
            prescriptionOrdinal = jsonObject.get("prescriptionOrdinal")
                ?.takeUnless { it.isJsonNull }?.asInt?.takeIf { it > 0 },
            prescriptionLabel = jsonObject.get("prescriptionLabel")
                ?.takeUnless { it.isJsonNull }?.asString,
            nativeWeeklyProgression = jsonObject.get("nativeWeeklyProgression")
                ?.takeIf { it.isJsonPrimitive && it.asJsonPrimitive.isBoolean }?.asBoolean ?: false,
            intent = jsonObject.get("intent")?.takeUnless { it.isJsonNull }?.asString,
            cyclingPowerEnabled = jsonObject.get("cyclingPowerEnabled")?.asBoolean ?: false,
            motionCaptureEnabled = jsonObject.get("motionCaptureEnabled")?.takeUnless { it.isJsonNull }?.asBoolean ?: true,
            motionCaptureSampleRate = jsonObject.get("motionCaptureSampleRate")?.takeUnless { it.isJsonNull }?.asString
                ?.let { runCatching { com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSampleRate.valueOf(it) }.getOrNull() },
        )
    }
}
