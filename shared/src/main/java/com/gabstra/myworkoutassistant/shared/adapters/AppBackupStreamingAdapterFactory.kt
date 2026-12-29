package com.gabstra.myworkoutassistant.shared.adapters

import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.HistoryRestore
import com.gabstra.myworkoutassistant.shared.ErrorLog
import com.gabstra.myworkoutassistant.shared.ExerciseInfo
import com.gabstra.myworkoutassistant.shared.ExerciseMovementBackup
import com.gabstra.myworkoutassistant.shared.ExerciseSessionProgression
import com.gabstra.myworkoutassistant.shared.RestHistory
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutRecord
import com.gabstra.myworkoutassistant.shared.WorkoutSchedule
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import java.util.UUID
import com.google.gson.JsonParseException
import com.google.gson.Gson
import com.google.gson.TypeAdapter
import com.google.gson.TypeAdapterFactory
import com.google.gson.reflect.TypeToken
import com.google.gson.stream.JsonReader
import com.google.gson.stream.JsonToken
import com.google.gson.stream.JsonWriter

/**
 * Streams top-level AppBackup fields and delegates each value to Gson's configured adapters.
 * In particular, collection items are decoded one at a time rather than materializing the
 * complete backup as a JsonElement tree.
 */
class AppBackupStreamingAdapterFactory : TypeAdapterFactory {
    override fun <T : Any?> create(gson: Gson, type: TypeToken<T>): TypeAdapter<T>? {
        if (type.rawType != AppBackup::class.java) return null
        @Suppress("UNCHECKED_CAST")
        return AppBackupStreamingAdapter(
            gson,
            gson.getDelegateAdapter(this, TypeToken.get(AppBackup::class.java))
        ) as TypeAdapter<T>
    }
}

private class AppBackupStreamingAdapter(
    private val gson: Gson,
    private val delegate: TypeAdapter<AppBackup>,
) : TypeAdapter<AppBackup>() {
    override fun write(out: JsonWriter, value: AppBackup?) {
        if (value == null) {
            out.nullValue()
            return
        }
        // Preserve Gson's established serialization shape and field naming.
        delegate.write(out, value)
    }

    override fun read(input: JsonReader): AppBackup? {
        if (input.peek() == JsonToken.NULL) {
            input.nextNull()
            return null
        }
        var workoutStore: WorkoutStore? = null
        var workoutHistories = emptyList<WorkoutHistory>()
        var setHistories = emptyList<SetHistory>()
        var exerciseInfos = emptyList<ExerciseInfo>()
        var workoutSchedules = emptyList<WorkoutSchedule>()
        var workoutRecords = emptyList<WorkoutRecord>()
        var progressions = emptyList<ExerciseSessionProgression>()
        var errorLogs: List<ErrorLog>? = null
        var restHistories: List<RestHistory>? = null
        var modelUri: String? = null
        var movements: List<ExerciseMovementBackup>? = null
        var mobileLlmEnabled: Boolean? = null
        var insightsMode: String? = null
        var remoteBaseUrl: String? = null
        var remoteApiKey: String? = null
        var remoteModel: String? = null
        var customInstructions: String? = null
        var profileId: String? = null
        var profileName: String? = null
        var includeWorkoutStore: Boolean? = null
        var omitHeartRateSamples: Boolean? = null
        var syncSenderId: String? = null
        var syncGeneration: Long? = null
        var completedIds: List<UUID>? = null
        var completedDigests: Map<String, String>? = null
        var samplelessDigests: Map<String, String>? = null
        var sampleComponents: Map<String, Map<String, String>>? = null
        var deletedIds: List<UUID>? = null
        var restore: HistoryRestore? = null

        input.beginObject()
        while (input.hasNext()) {
            when (input.nextName()) {
                "WorkoutStore" -> workoutStore = readValue(input, WorkoutStore::class.java)
                "WorkoutHistories" -> workoutHistories = readList(input, WorkoutHistory::class.java) ?: emptyList()
                "SetHistories" -> setHistories = readList(input, SetHistory::class.java) ?: emptyList()
                "ExerciseInfos" -> exerciseInfos = readList(input, ExerciseInfo::class.java) ?: emptyList()
                "WorkoutSchedules" -> workoutSchedules = readList(input, WorkoutSchedule::class.java) ?: emptyList()
                "WorkoutRecords" -> workoutRecords = readList(input, WorkoutRecord::class.java) ?: emptyList()
                "ExerciseSessionProgressions" -> progressions = readList(input, ExerciseSessionProgression::class.java) ?: emptyList()
                "ErrorLogs" -> errorLogs = readList(input, ErrorLog::class.java)
                "RestHistories" -> restHistories = readList(input, RestHistory::class.java)
                "LiteRtLmModelSourceUri" -> modelUri = readValue(input, String::class.java)
                "ExerciseMovements" -> movements = readList(input, ExerciseMovementBackup::class.java)
                "MobileLlmEnabled" -> mobileLlmEnabled = readValue(input, Boolean::class.javaObjectType)
                "WorkoutInsightsMode" -> insightsMode = readValue(input, String::class.java)
                "RemoteInsightsBaseUrl" -> remoteBaseUrl = readValue(input, String::class.java)
                "RemoteInsightsApiKey" -> remoteApiKey = readValue(input, String::class.java)
                "RemoteInsightsModel" -> remoteModel = readValue(input, String::class.java)
                "WorkoutInsightsCustomInstructions" -> customInstructions = readValue(input, String::class.java)
                "ProfileId" -> profileId = readValue(input, String::class.java)
                "ProfileName" -> profileName = readValue(input, String::class.java)
                "IncludeWorkoutStore" -> includeWorkoutStore = readValue(input, Boolean::class.javaObjectType)
                "OmitCompletedHeartRateSamples" -> omitHeartRateSamples = readValue(input, Boolean::class.javaObjectType)
                "SyncSenderId" -> syncSenderId = readValue(input, String::class.java)
                "SyncGeneration" -> syncGeneration = readValue(input, Long::class.javaObjectType)
                "PhoneCompletedHistoryIds" -> completedIds = readList(input, UUID::class.java)
                "PhoneCompletedHistoryDigests" -> completedDigests = readMap(input, String::class.java, String::class.java)
                "PhoneCompletedHistorySamplelessDigests" -> samplelessDigests = readMap(input, String::class.java, String::class.java)
                "PhoneCompletedHistorySampleComponents" ->
                    sampleComponents = readMap(input, String::class.java, TypeToken.getParameterized(Map::class.java, String::class.java, String::class.java).type)
                "PhoneDeletedHistoryIds" -> deletedIds = readList(input, UUID::class.java)
                "PendingHistoryRestore" -> restore = readValue(input, HistoryRestore::class.java)
                else -> input.skipValue()
            }
        }
        input.endObject()

        return AppBackup(
            WorkoutStore = workoutStore ?: throw JsonParseException("Missing or null WorkoutStore"),
            WorkoutHistories = workoutHistories,
            SetHistories = setHistories,
            ExerciseInfos = exerciseInfos,
            WorkoutSchedules = workoutSchedules,
            WorkoutRecords = workoutRecords,
            ExerciseSessionProgressions = progressions,
            ErrorLogs = errorLogs,
            RestHistories = restHistories,
            LiteRtLmModelSourceUri = modelUri,
            ExerciseMovements = movements,
            MobileLlmEnabled = mobileLlmEnabled,
            WorkoutInsightsMode = insightsMode,
            RemoteInsightsBaseUrl = remoteBaseUrl,
            RemoteInsightsApiKey = remoteApiKey,
            RemoteInsightsModel = remoteModel,
            WorkoutInsightsCustomInstructions = customInstructions,
            ProfileId = profileId,
            ProfileName = profileName,
            IncludeWorkoutStore = includeWorkoutStore,
            OmitCompletedHeartRateSamples = omitHeartRateSamples,
            SyncSenderId = syncSenderId,
            SyncGeneration = syncGeneration,
            PhoneCompletedHistoryIds = completedIds,
            PhoneCompletedHistoryDigests = completedDigests,
            PhoneCompletedHistorySamplelessDigests = samplelessDigests,
            PhoneCompletedHistorySampleComponents = sampleComponents,
            PhoneDeletedHistoryIds = deletedIds,
            PendingHistoryRestore = restore,
        )
    }

    private fun <T> readValue(reader: JsonReader, clazz: Class<T>): T? =
        gson.fromJson<T>(reader, clazz)

    private fun <T> readList(reader: JsonReader, clazz: Class<T>): List<T>? {
        if (reader.peek() == JsonToken.NULL) {
            reader.nextNull()
            return null
        }
        val values = ArrayList<T>()
        val itemAdapter = gson.getAdapter(clazz)
        reader.beginArray()
        while (reader.hasNext()) {
            values.add(itemAdapter.read(reader) ?: throw JsonParseException("Null element in ${clazz.simpleName} list"))
        }
        reader.endArray()
        return values
    }

    private fun <K, V> readMap(reader: JsonReader, key: Class<K>, value: Class<V>): Map<K, V>? =
        gson.fromJson(reader, TypeToken.getParameterized(Map::class.java, key, value).type)

    private fun <K, V> readMap(reader: JsonReader, key: Class<K>, valueType: java.lang.reflect.Type): Map<K, V>? =
        gson.fromJson(reader, TypeToken.getParameterized(Map::class.java, key, valueType).type)
}
