package com.gabstra.myworkoutassistant.shared.adapters

import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.HistoryRestore
import com.gabstra.myworkoutassistant.shared.ErrorLog
import com.gabstra.myworkoutassistant.shared.ExerciseMovementBackup
import com.gabstra.myworkoutassistant.shared.ExerciseInfo
import com.gabstra.myworkoutassistant.shared.ExerciseSessionProgression
import com.gabstra.myworkoutassistant.shared.RestHistory
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutRecord
import com.gabstra.myworkoutassistant.shared.WorkoutSchedule
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.google.gson.JsonDeserializationContext
import com.google.gson.JsonDeserializer
import com.google.gson.JsonElement
import java.lang.reflect.Type

class AppBackupAdapter : JsonDeserializer<AppBackup> {
    override fun deserialize(
        json: JsonElement,
        typeOfT: Type,
        context: JsonDeserializationContext
    ): AppBackup {
        val jsonObject = json.asJsonObject
        return AppBackup(
            WorkoutStore = context.deserialize(jsonObject.get("WorkoutStore"), WorkoutStore::class.java),
            WorkoutHistories = deserializeList(jsonObject.get("WorkoutHistories"), context, WorkoutHistory::class.java),
            SetHistories = deserializeList(jsonObject.get("SetHistories"), context, SetHistory::class.java),
            ExerciseInfos = deserializeList(jsonObject.get("ExerciseInfos"), context, ExerciseInfo::class.java),
            WorkoutSchedules = deserializeList(jsonObject.get("WorkoutSchedules"), context, WorkoutSchedule::class.java),
            WorkoutRecords = deserializeList(jsonObject.get("WorkoutRecords"), context, WorkoutRecord::class.java),
            ExerciseSessionProgressions = deserializeList(
                jsonObject.get("ExerciseSessionProgressions"),
                context,
                ExerciseSessionProgression::class.java
            ),
            ErrorLogs = deserializeNullableList(jsonObject.get("ErrorLogs"), context, ErrorLog::class.java),
            RestHistories = deserializeNullableList(jsonObject.get("RestHistories"), context, RestHistory::class.java),
            LiteRtLmModelSourceUri = jsonObject.get("LiteRtLmModelSourceUri")
                ?.takeUnless { it.isJsonNull }
                ?.asString,
            ExerciseMovements = deserializeNullableList(
                jsonObject.get("ExerciseMovements"),
                context,
                ExerciseMovementBackup::class.java
            ),
            MobileLlmEnabled = jsonObject.get("MobileLlmEnabled")
                ?.takeUnless { it.isJsonNull }
                ?.asBoolean,
            WorkoutInsightsMode = jsonObject.get("WorkoutInsightsMode")
                ?.takeUnless { it.isJsonNull }
                ?.asString,
            RemoteInsightsBaseUrl = jsonObject.get("RemoteInsightsBaseUrl")
                ?.takeUnless { it.isJsonNull }
                ?.asString,
            RemoteInsightsApiKey = jsonObject.get("RemoteInsightsApiKey")
                ?.takeUnless { it.isJsonNull }
                ?.asString,
            RemoteInsightsModel = jsonObject.get("RemoteInsightsModel")
                ?.takeUnless { it.isJsonNull }
                ?.asString,
            WorkoutInsightsCustomInstructions = jsonObject.get("WorkoutInsightsCustomInstructions")
                ?.takeUnless { it.isJsonNull }
                ?.asString,
            ProfileId = jsonObject.get("ProfileId")
                ?.takeUnless { it.isJsonNull }
                ?.asString,
            ProfileName = jsonObject.get("ProfileName")
                ?.takeUnless { it.isJsonNull }
                ?.asString,
            IncludeWorkoutStore = jsonObject.get("IncludeWorkoutStore")
                ?.takeUnless { it.isJsonNull }
                ?.asBoolean,
            OmitCompletedHeartRateSamples = jsonObject.get("OmitCompletedHeartRateSamples")
                ?.takeUnless { it.isJsonNull }
                ?.asBoolean,
            SyncSenderId = jsonObject.get("SyncSenderId")?.takeUnless { it.isJsonNull }?.asString,
            SyncGeneration = jsonObject.get("SyncGeneration")?.takeUnless { it.isJsonNull }?.asLong,
            PhoneCompletedHistoryIds = deserializeNullableList(
                jsonObject.get("PhoneCompletedHistoryIds"), context, java.util.UUID::class.java
            ),
            PhoneCompletedHistoryDigests = jsonObject.get("PhoneCompletedHistoryDigests")
                ?.takeUnless { it.isJsonNull }?.asJsonObject?.entrySet()
                ?.associate { it.key to it.value.asString },
            PhoneCompletedHistorySamplelessDigests = jsonObject.get("PhoneCompletedHistorySamplelessDigests")
                ?.takeUnless { it.isJsonNull }?.asJsonObject?.entrySet()
                ?.associate { it.key to it.value.asString },
            PhoneCompletedHistorySampleComponents = jsonObject.get("PhoneCompletedHistorySampleComponents")
                ?.takeUnless { it.isJsonNull }?.asJsonObject?.entrySet()
                ?.associate { row -> row.key to row.value.asJsonObject.entrySet().associate { it.key to it.value.asString } },
            PendingHistoryRestore = jsonObject.get("PendingHistoryRestore")?.takeUnless { it.isJsonNull }
                ?.let { context.deserialize<HistoryRestore>(it, HistoryRestore::class.java) },
            PhoneDeletedHistoryIds = deserializeNullableList(
                jsonObject.get("PhoneDeletedHistoryIds"), context, java.util.UUID::class.java
            ),
        )
    }

    private fun <T> deserializeList(
        element: JsonElement?,
        context: JsonDeserializationContext,
        clazz: Class<T>
    ): List<T> {
        if (element == null || element.isJsonNull) return emptyList()
        return element.asJsonArray.map { context.deserialize<T>(it, clazz) }
    }

    private fun <T> deserializeNullableList(
        element: JsonElement?,
        context: JsonDeserializationContext,
        clazz: Class<T>
    ): List<T>? {
        if (element == null || element.isJsonNull) return null
        return deserializeList(element, context, clazz)
    }
}
