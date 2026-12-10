package com.gabstra.myworkoutassistant.shared.adapters

import com.gabstra.myworkoutassistant.shared.workout.progression.DurationProgressionSnapshot

import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.sets.WeightedEffortSet
import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.RunningSet
import com.gabstra.myworkoutassistant.shared.sets.Set
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.google.gson.JsonDeserializationContext
import com.google.gson.JsonDeserializer
import com.google.gson.JsonElement
import com.google.gson.JsonObject
import com.google.gson.JsonSerializationContext
import com.google.gson.JsonSerializer
import java.lang.reflect.Type
import java.util.UUID

class SetAdapter: JsonSerializer<Set>, JsonDeserializer<Set> {
    override fun serialize(src: Set, typeOfSrc: Type, context: JsonSerializationContext): JsonElement {
        val jsonObject = JsonObject()
        val exerciseType = when (src) {
            is WeightSet -> "WeightSet"
            is BodyWeightSet -> "BodyWeightSet"
            is TimedDurationSet -> "TimedDurationSet"
            is EnduranceSet -> "EnduranceSet"
            is RunningSet -> "RunningSet"
            is WeightedEffortSet -> "WeightedEffortSet"
            is RestSet -> "RestSet"
        }

        jsonObject.addProperty("id", src.id.toString())
        jsonObject.addProperty("type", exerciseType)
        jsonObject.addProperty("shouldReapplyHistoryToSet", src.shouldReapplyHistoryToSet)
        src.note?.let { jsonObject.addProperty("note", it) }
        src.shortCue?.let { jsonObject.addProperty("shortCue", it) }
        src.fullNote?.let { jsonObject.addProperty("fullNote", it) }

        when (src) {
            is WeightSet -> {
                jsonObject.addProperty("reps", src.reps)
                jsonObject.addProperty("weight", src.weight)
                jsonObject.addProperty("subCategory", src.subCategory.name)
            }
            is BodyWeightSet ->{
                jsonObject.addProperty("reps", src.reps)
                jsonObject.addProperty("additionalWeight", src.additionalWeight)
                jsonObject.addProperty("subCategory", src.subCategory.name)
            }
            is TimedDurationSet ->{
                src.durationProgressionSnapshot?.let { jsonObject.add("durationProgressionSnapshot", context.serialize(it)) }
                jsonObject.addProperty("timeInMillis", src.timeInMillis)
                jsonObject.addProperty("autoStart", src.autoStart)
                jsonObject.addProperty("autoStop", src.autoStop)
                src.targetWeight?.let { jsonObject.addProperty("targetWeight", it) }
                src.targetDistanceMeters?.let { jsonObject.addProperty("targetDistanceMeters", it) }
                src.targetCalories?.let { jsonObject.addProperty("targetCalories", it) }
            }
            is EnduranceSet ->{
                jsonObject.addProperty("timeInMillis", src.timeInMillis)
                jsonObject.addProperty("autoStart", src.autoStart)
                jsonObject.addProperty("autoStop", src.autoStop)
                src.targetWeight?.let { jsonObject.addProperty("targetWeight", it) }
                src.targetDistanceMeters?.let { jsonObject.addProperty("targetDistanceMeters", it) }
                src.targetCalories?.let { jsonObject.addProperty("targetCalories", it) }
            }
            is RestSet ->{
                jsonObject.addProperty("timeInSeconds", src.timeInSeconds)
                jsonObject.addProperty("subCategory", src.subCategory.name)
            }
            is RunningSet ->{
                // No payload: the goal lives on the exercise's runningPrescription.
            }
            is WeightedEffortSet ->{
                jsonObject.addProperty("targetDistanceMeters", src.targetDistanceMeters)
                src.timeInMillis?.let { jsonObject.addProperty("timeInMillis", it) }
                src.targetWeight?.let { jsonObject.addProperty("targetWeight", it) }
                jsonObject.addProperty("autoStart", src.autoStart)
                jsonObject.addProperty("autoStop", src.autoStop)
            }
        }
        return jsonObject
    }

    override fun deserialize(json: JsonElement, typeOfT: Type, context: JsonDeserializationContext): Set {
        val jsonObject = json.asJsonObject

        val id = UUID.fromString(jsonObject.get("id").asString)
        val type = resolveSetType(jsonObject)
        val note = jsonObject.get("note")?.takeUnless { it.isJsonNull }?.asString

        val shortCue = jsonObject.get("shortCue")?.takeUnless { it.isJsonNull }?.asString
        val fullNote = jsonObject.get("fullNote")?.takeUnless { it.isJsonNull }?.asString
        val result = when (type) {
            "WeightSet" -> {
                val reps = jsonObject.get("reps").asInt
                val weight = jsonObject.get("weight").asDouble
                val subCategory = if(jsonObject.has("subCategory")) {
                    try {
                        SetSubCategory.valueOf(jsonObject.get("subCategory").asString)
                    } catch (e: IllegalArgumentException) {
                        SetSubCategory.WorkSet
                    }
                } else {
                    // Legacy migration: convert isWarmupSet and isRestPause to subCategory
                    val isWarmupSet = if(jsonObject.has("isWarmupSet")) jsonObject.get("isWarmupSet").asBoolean else false
                    val isRestPause = if(jsonObject.has("isRestPause")) jsonObject.get("isRestPause").asBoolean else false
                    when {
                        isWarmupSet -> SetSubCategory.WarmupSet
                        isRestPause -> SetSubCategory.RestPauseSet
                        else -> SetSubCategory.WorkSet
                    }
                }
                val shouldReapplyHistoryToSet = if (jsonObject.has("shouldReapplyHistoryToSet")) {
                    jsonObject.get("shouldReapplyHistoryToSet").asBoolean
                } else {
                    true
                }
                WeightSet(id,reps, weight,subCategory, shouldReapplyHistoryToSet, note)
            }
            "BodyWeightSet" -> {
                val reps = jsonObject.get("reps").asInt
                val additionalWeight = if(jsonObject.has("additionalWeight")) jsonObject.get("additionalWeight").asDouble else 0.0
                val subCategory = if(jsonObject.has("subCategory")) {
                    try {
                        SetSubCategory.valueOf(jsonObject.get("subCategory").asString)
                    } catch (e: IllegalArgumentException) {
                        SetSubCategory.WorkSet
                    }
                } else {
                    // Legacy migration: convert isWarmupSet and isRestPause to subCategory
                    val isWarmupSet = if(jsonObject.has("isWarmupSet")) jsonObject.get("isWarmupSet").asBoolean else false
                    val isRestPause = if(jsonObject.has("isRestPause")) jsonObject.get("isRestPause").asBoolean else false
                    when {
                        isWarmupSet -> SetSubCategory.WarmupSet
                        isRestPause -> SetSubCategory.RestPauseSet
                        else -> SetSubCategory.WorkSet
                    }
                }
                val shouldReapplyHistoryToSet = if (jsonObject.has("shouldReapplyHistoryToSet")) {
                    jsonObject.get("shouldReapplyHistoryToSet").asBoolean
                } else {
                    true
                }
                BodyWeightSet(id,reps,additionalWeight,subCategory, shouldReapplyHistoryToSet, note)
            }
            "TimedDurationSet" -> {
                val timeInMillis = jsonObject.get("timeInMillis").asInt
                val autoStart = jsonObject.get("autoStart").asBoolean
                val autoStop = jsonObject.get("autoStop").asBoolean
                val shouldReapplyHistoryToSet = if (jsonObject.has("shouldReapplyHistoryToSet")) {
                    jsonObject.get("shouldReapplyHistoryToSet").asBoolean
                } else {
                    true
                }
                val targetWeight = if (jsonObject.has("targetWeight")) jsonObject.get("targetWeight").asDouble else null
                val targetDistanceMeters = jsonObject.get("targetDistanceMeters")?.takeUnless { it.isJsonNull }?.asDouble
                val targetCalories = jsonObject.get("targetCalories")?.takeUnless { it.isJsonNull }?.asDouble
                TimedDurationSet(id,timeInMillis,autoStart,autoStop, shouldReapplyHistoryToSet, targetWeight, targetDistanceMeters, targetCalories,
                    jsonObject.get("durationProgressionSnapshot")?.takeUnless { it.isJsonNull }?.let {
                        context.deserialize(it, DurationProgressionSnapshot::class.java)
                    },
                    note)
            }
            "EnduranceSet" -> {
                val timeInMillis = jsonObject.get("timeInMillis").asInt
                val autoStart = jsonObject.get("autoStart").asBoolean
                val autoStop = jsonObject.get("autoStop").asBoolean
                val shouldReapplyHistoryToSet = if (jsonObject.has("shouldReapplyHistoryToSet")) {
                    jsonObject.get("shouldReapplyHistoryToSet").asBoolean
                } else {
                    true
                }
                val targetWeight = if (jsonObject.has("targetWeight")) jsonObject.get("targetWeight").asDouble else null
                val targetDistanceMeters = jsonObject.get("targetDistanceMeters")?.takeUnless { it.isJsonNull }?.asDouble
                val targetCalories = jsonObject.get("targetCalories")?.takeUnless { it.isJsonNull }?.asDouble
                EnduranceSet(id,timeInMillis,autoStart,autoStop, shouldReapplyHistoryToSet, targetWeight, targetDistanceMeters, targetCalories, note)
            }
            "RestSet" -> {
                val timeInSeconds = jsonObject.get("timeInSeconds").asInt
                val subCategory = if(jsonObject.has("subCategory")) {
                    try {
                        SetSubCategory.valueOf(jsonObject.get("subCategory").asString)
                    } catch (e: IllegalArgumentException) {
                        SetSubCategory.WorkSet
                    }
                } else {
                    // Legacy migration: convert isRestPause to subCategory
                    val isRestPause = if(jsonObject.has("isRestPause")) jsonObject.get("isRestPause").asBoolean else false
                    if (isRestPause) SetSubCategory.RestPauseSet else SetSubCategory.WorkSet
                }
                val shouldReapplyHistoryToSet = if (jsonObject.has("shouldReapplyHistoryToSet")) {
                    jsonObject.get("shouldReapplyHistoryToSet").asBoolean
                } else {
                    false
                }
                RestSet(id,timeInSeconds,subCategory, shouldReapplyHistoryToSet, note)
            }

            "RunningSet" -> {
                val shouldReapplyHistoryToSet = if (jsonObject.has("shouldReapplyHistoryToSet")) {
                    jsonObject.get("shouldReapplyHistoryToSet").asBoolean
                } else {
                    false
                }
                RunningSet(id, shouldReapplyHistoryToSet, note)
            }

            "WeightedEffortSet" -> {
                val targetDistanceMeters = jsonObject.get("targetDistanceMeters")?.takeUnless { it.isJsonNull }?.asDouble
                val timeInMillis = jsonObject.get("timeInMillis")?.takeUnless { it.isJsonNull }?.asInt
                val targetWeight = jsonObject.get("targetWeight")?.takeUnless { it.isJsonNull }?.asDouble
                val autoStart = if (jsonObject.has("autoStart")) jsonObject.get("autoStart").asBoolean else true
                val autoStop = if (jsonObject.has("autoStop")) jsonObject.get("autoStop").asBoolean else false
                val shouldReapplyHistoryToSet = if (jsonObject.has("shouldReapplyHistoryToSet")) {
                    jsonObject.get("shouldReapplyHistoryToSet").asBoolean
                } else {
                    false
                }
                WeightedEffortSet(id, targetDistanceMeters, timeInMillis, targetWeight, autoStart, autoStop, shouldReapplyHistoryToSet, note)
            }

            else -> throw RuntimeException("Unsupported set type")
        }
        return when (result) {
            is WeightSet -> result.copy(shortCue = shortCue, fullNote = fullNote)
            is BodyWeightSet -> result.copy(shortCue = shortCue, fullNote = fullNote)
            is TimedDurationSet -> result.copy(shortCue = shortCue, fullNote = fullNote)
            is EnduranceSet -> result.copy(shortCue = shortCue, fullNote = fullNote)
            is RunningSet -> result.copy(shortCue = shortCue, fullNote = fullNote)
            is WeightedEffortSet -> result.copy(shortCue = shortCue, fullNote = fullNote)
            is RestSet -> result.copy(shortCue = shortCue, fullNote = fullNote)
        }
    }

    private fun resolveSetType(jsonObject: JsonObject): String {
        val explicitType = jsonObject.get("type")
        if (explicitType != null && !explicitType.isJsonNull) {
            return explicitType.asString
        }

        if (jsonObject.has("timeInSeconds")) {
            return "RestSet"
        }

        if (jsonObject.has("additionalWeight")) {
            return "BodyWeightSet"
        }

        if (jsonObject.has("weight")) {
            return "WeightSet"
        }

        if (jsonObject.has("timeInMillis")) {
            val hasAutoFlags = jsonObject.has("autoStart") || jsonObject.has("autoStop")
            return if (hasAutoFlags) {
                "TimedDurationSet"
            } else {
                "EnduranceSet"
            }
        }

        throw RuntimeException("Unsupported set type")
    }
}
