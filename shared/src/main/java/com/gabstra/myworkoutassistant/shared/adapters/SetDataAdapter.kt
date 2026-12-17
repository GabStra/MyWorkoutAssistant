package com.gabstra.myworkoutassistant.shared.adapters

import com.gabstra.myworkoutassistant.shared.setdata.AlternatingLoad
import com.gabstra.myworkoutassistant.shared.workout.progression.DurationProgressionSnapshot

import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.RunningSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.google.gson.JsonDeserializationContext

import com.google.gson.JsonDeserializer
import com.google.gson.JsonElement
import com.google.gson.JsonObject
import com.google.gson.JsonSerializationContext
import com.google.gson.JsonSerializer
import java.lang.reflect.Type

class SetDataAdapter: JsonSerializer<SetData>, JsonDeserializer<SetData> {
    override fun serialize(src: SetData, typeOfSrc: Type, context: JsonSerializationContext): JsonElement {
        val jsonObject = JsonObject()
        val exerciseType = when (src) {
            is WeightSetData -> "WeightSetData"
            is BodyWeightSetData -> "BodyWeightSetData"
            is TimedDurationSetData -> "TimedDurationSetData"
            is EnduranceSetData -> "EnduranceSetData"
            is RunningSetData -> "RunningSetData"
            is RestSetData -> "RestSetData"
        }
        jsonObject.addProperty("type", exerciseType)

        when (src) {
            is WeightSetData -> {
                src.alternatingLoad?.let { jsonObject.addProperty("alternatingLoad", it.name) }
                jsonObject.addProperty("actualReps", src.actualReps)
                jsonObject.addProperty("actualWeight", src.actualWeight)
                jsonObject.addProperty("volume", src.volume)
                jsonObject.addProperty("subCategory", src.subCategory.name)
            }
            is BodyWeightSetData -> {
                src.alternatingLoad?.let { jsonObject.addProperty("alternatingLoad", it.name) }
                jsonObject.addProperty("actualReps", src.actualReps)
                jsonObject.addProperty("additionalWeight", src.additionalWeight)
                jsonObject.addProperty("relativeBodyWeightInKg", src.relativeBodyWeightInKg)
                jsonObject.addProperty("volume", src.volume)
                jsonObject.addProperty("subCategory", src.subCategory.name)
                src.bodyWeightPercentageSnapshot?.let { jsonObject.addProperty("bodyWeightPercentageSnapshot", it) }
            }
            is TimedDurationSetData ->{
                src.durationProgressionSnapshot?.let { jsonObject.add("durationProgressionSnapshot", context.serialize(it)) }
                jsonObject.addProperty("startTimer", src.startTimer)
                jsonObject.addProperty("endTimer", src.endTimer)
                jsonObject.addProperty("autoStart",src.autoStart)
                jsonObject.addProperty("autoStop",src.autoStop)
                jsonObject.addProperty("hasBeenExecuted", src.hasBeenExecuted)
                src.actualWeight?.let { jsonObject.addProperty("actualWeight", it) }
            }
            is EnduranceSetData ->{
                jsonObject.addProperty("startTimer", src.startTimer)
                jsonObject.addProperty("endTimer", src.endTimer)
                jsonObject.addProperty("autoStart",src.autoStart)
                jsonObject.addProperty("autoStop",src.autoStop)
                jsonObject.addProperty("hasBeenExecuted", src.hasBeenExecuted)
                src.actualWeight?.let { jsonObject.addProperty("actualWeight", it) }
            }
            is RestSetData ->{
                jsonObject.addProperty("startTimer", src.startTimer)
                jsonObject.addProperty("endTimer", src.endTimer)
                jsonObject.addProperty("subCategory", src.subCategory.name)
            }
            is RunningSetData ->{
                jsonObject.addProperty("hasBeenExecuted", src.hasBeenExecuted)
            }
        }
        return jsonObject
    }

    override fun deserialize(json: JsonElement, typeOfT: Type, context: JsonDeserializationContext): SetData {
        val jsonObject = json.asJsonObject
        // Older Room writes omitted the discriminator only for RunningSetData.
        val type = jsonObject.get("type")?.asString ?: if (jsonObject.keySet() == setOf("hasBeenExecuted")) {
            "RunningSetData"
        } else {
            throw IllegalArgumentException("Set data is missing its type")
        }

        val alternatingLoad = jsonObject.get("alternatingLoad")?.takeUnless { it.isJsonNull }
            ?.let { AlternatingLoad.valueOf(it.asString) }
        return when (type) {
            "WeightSetData" -> {
                val actualReps = jsonObject.get("actualReps").asInt
                val actualWeight = jsonObject.get("actualWeight").asDouble
                val volume = if(jsonObject.has("volume")) jsonObject.get("volume").asDouble else 0.0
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
                WeightSetData(actualReps, actualWeight, volume, subCategory, alternatingLoad = alternatingLoad)
            }
            "BodyWeightSetData" -> {
                val actualReps = jsonObject.get("actualReps").asInt
                val additionalWeight = if (jsonObject.has("additionalWeight")) jsonObject.get("additionalWeight").asDouble else 0.0
                val relativeBodyWeightInKg = if (jsonObject.has("relativeBodyWeightInKg")) jsonObject.get("relativeBodyWeightInKg").asDouble else 0.0
                val volume = if (jsonObject.has("volume")) jsonObject.get("volume").asDouble else 0.0
                val subCategory = if (jsonObject.has("subCategory")) {
                    try {
                        SetSubCategory.valueOf(jsonObject.get("subCategory").asString)
                    } catch (e: IllegalArgumentException) {
                        SetSubCategory.WorkSet
                    }
                } else {
                    // Legacy migration: convert isRestPause to subCategory
                    val isRestPause = if (jsonObject.has("isRestPause")) jsonObject.get("isRestPause").asBoolean else false
                    if (isRestPause) SetSubCategory.RestPauseSet else SetSubCategory.WorkSet
                }
                val bodyWeightPercentageSnapshot = if (jsonObject.has("bodyWeightPercentageSnapshot")) {
                    jsonObject.get("bodyWeightPercentageSnapshot").asDouble
                } else null
                BodyWeightSetData(
                    actualReps = actualReps,
                    additionalWeight = additionalWeight,
                    relativeBodyWeightInKg = relativeBodyWeightInKg,
                    volume = volume,
                    subCategory = subCategory,
                    alternatingLoad = alternatingLoad,
                    bodyWeightPercentageSnapshot = bodyWeightPercentageSnapshot
                )
            }
            "TimedDurationSetData" -> {
                val startTimer = jsonObject.get("startTimer").asInt
                val endTimer = jsonObject.get("endTimer").asInt
                val autoStart = if(jsonObject.has("autoStart")) jsonObject.get("autoStart").asBoolean else false
                val autoStop = if(jsonObject.has("autoStop")) jsonObject.get("autoStop").asBoolean else false
                val hasBeenExecuted = if(jsonObject.has("hasBeenExecuted")) jsonObject.get("hasBeenExecuted").asBoolean else false
                val actualWeight = if (jsonObject.has("actualWeight")) jsonObject.get("actualWeight").asDouble else null
                TimedDurationSetData(startTimer,endTimer,autoStart,autoStop,hasBeenExecuted,actualWeight,
                    jsonObject.get("durationProgressionSnapshot")?.takeUnless { it.isJsonNull }?.let {
                        context.deserialize(it, DurationProgressionSnapshot::class.java)
                    })
            }
            "EnduranceSetData" -> {
                val startTimer = jsonObject.get("startTimer").asInt
                val endTimer = jsonObject.get("endTimer").asInt
                val autoStart = if(jsonObject.has("autoStart")) jsonObject.get("autoStart").asBoolean else false
                val autoStop = if(jsonObject.has("autoStop")) jsonObject.get("autoStop").asBoolean else false
                val hasBeenExecuted = if(jsonObject.has("hasBeenExecuted")) jsonObject.get("hasBeenExecuted").asBoolean else false
                val actualWeight = if (jsonObject.has("actualWeight")) jsonObject.get("actualWeight").asDouble else null
                EnduranceSetData(startTimer,endTimer,autoStart,autoStop,hasBeenExecuted,actualWeight)
            }
            "RestSetData" -> {
                val startTimer = jsonObject.get("startTimer").asInt
                val endTimer = jsonObject.get("endTimer").asInt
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
                RestSetData(startTimer,endTimer,subCategory)
            }
            "RunningSetData" -> {
                val hasBeenExecuted = if(jsonObject.has("hasBeenExecuted")) jsonObject.get("hasBeenExecuted").asBoolean else false
                RunningSetData(hasBeenExecuted)
            }
            else -> throw RuntimeException("Unsupported set type")
        }
    }
}
