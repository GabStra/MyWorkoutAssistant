package com.gabstra.myworkoutassistant.shared

import com.google.gson.JsonArray
import com.google.gson.JsonObject
import com.google.gson.JsonParser
import com.google.gson.stream.JsonReader
import com.google.gson.stream.JsonToken
import java.io.Reader
import java.io.Writer

const val FULL_BACKUP_FORMAT = "myworkoutassistant.fullBackup"
const val FULL_BACKUP_FORMAT_VERSION = 1

/**
 * One profile inside a [FullBackup]: its personal settings and its own history tables.
 *
 * The store inside [backup] holds only the personal half; the exercise library, workouts,
 * equipment and plans live once in [FullBackup.sharedStore].
 */
data class ProfileBackup(
    val profileId: String,
    val profileName: String,
    val backup: AppBackup,
)

/** Explicit replacement intent. Omission from a backup alone never authorizes removal. */
data class PlanReplacement(
    val previousPlan: WorkoutPlan,
    val previousWorkouts: List<Workout>,
    val replacementPlanId: java.util.UUID,
)

/** A sensor recording, gzip+base64 so the JSON stays compact. */
data class MotionCaptureFileBackup(
    val relativePath: String,
    val gzipBase64: String,
)

/** Device-wide preferences that are not per profile. */
data class FullBackupSettings(
    val mobileLlmEnabled: Boolean? = null,
    val workoutInsightsMode: String? = null,
    val remoteBaseUrl: String? = null,
    val remoteApiKey: String? = null,
    val remoteModel: String? = null,
    val customInstructions: String? = null,
    val alertSoundEnabled: Boolean? = null,
    val healthConnectProfileId: String? = null,
)

/**
 * Everything needed to rebuild this install: the shared content once, every profile with its
 * own history, the shared exercise movement payloads, device-wide settings, and sensor
 * recordings.
 */
data class FullBackup(
    val format: String = FULL_BACKUP_FORMAT,
    val formatVersion: Int = FULL_BACKUP_FORMAT_VERSION,
    val createdAtEpochMs: Long = 0L,
    val sharedStore: WorkoutStore,
    val activeProfileId: String? = null,
    val profiles: List<ProfileBackup> = emptyList(),
    val exerciseMovements: List<ExerciseMovementBackup> = emptyList(),
    val settings: FullBackupSettings? = null,
    val motionCaptureFiles: List<MotionCaptureFileBackup> = emptyList(),
    val planReplacements: List<PlanReplacement>? = null,
)

fun fromFullBackupToJSON(fullBackup: FullBackup): String = backupGson().toJson(fullBackup)

/** Writes the envelope without materializing the recording payloads or the complete JSON string. */
fun writeFullBackupToJSON(
    fullBackup: FullBackup,
    writer: Writer,
    writeMotionFiles: (Writer) -> Unit,
) {
    require(fullBackup.motionCaptureFiles.isEmpty())
    val gson = backupGson()
    writer.write("{\"format\":")
    gson.toJson(fullBackup.format, writer)
    writer.write(",\"formatVersion\":${fullBackup.formatVersion},\"createdAtEpochMs\":${fullBackup.createdAtEpochMs},\"sharedStore\":")
    gson.toJson(fullBackup.sharedStore, writer)
    writer.write(",\"activeProfileId\":")
    gson.toJson(fullBackup.activeProfileId, writer)
    writer.write(",\"profiles\":")
    gson.toJson(fullBackup.profiles, writer)
    writer.write(",\"exerciseMovements\":")
    gson.toJson(fullBackup.exerciseMovements, writer)
    writer.write(",\"settings\":")
    gson.toJson(fullBackup.settings, writer)
    fullBackup.planReplacements?.let {
        writer.write(",\"planReplacements\":")
        gson.toJson(it, writer)
    }
    writer.write(",\"motionCaptureFiles\":[")
    writeMotionFiles(writer)
    writer.write("]}")
}

fun fromJSONToFullBackup(json: String): FullBackup =
    backupGson().fromJson(json, FullBackup::class.java)


/** Identify the envelope without buffering the body, even when format isn't the first key. */
fun isFullBackupDocument(input: Reader): Boolean {
    val reader = JsonReader(input)
    if (reader.peek() != JsonToken.BEGIN_OBJECT) return false
    reader.beginObject()
    while (reader.hasNext()) {
        if (reader.nextName() == "format") {
            return reader.peek() == JsonToken.STRING && reader.nextString() == FULL_BACKUP_FORMAT
        }
        reader.skipValue()
    }
    return false
}

/** Stage recordings individually. Callers must not publish the staging area before validation. */
fun readFullBackup(input: Reader, stageRecording: (MotionCaptureFileBackup) -> Unit): FullBackup {
    val reader = JsonReader(input)
    val metadata = JsonObject()
    val gson = backupGson()
    reader.beginObject()
    while (reader.hasNext()) {
        val key = reader.nextName()
        require(!metadata.has(key)) { "Duplicate full backup field: $key" }
        if (key == "motionCaptureFiles") {
            reader.beginArray()
            while (reader.hasNext()) {
                stageRecording(gson.fromJson(reader, MotionCaptureFileBackup::class.java))
            }
            reader.endArray()
            metadata.add(key, JsonArray())
        } else {
            metadata.add(key, JsonParser.parseReader(reader))
        }
    }
    reader.endObject()
    require(reader.peek() == JsonToken.END_DOCUMENT)
    require(metadata.get("format")?.asString == FULL_BACKUP_FORMAT)
    require(metadata.get("formatVersion")?.asInt == FULL_BACKUP_FORMAT_VERSION)
    require(metadata.getAsJsonObject("sharedStore")?.get("workouts")?.isJsonArray == true) {
        "Missing shared workout library."
    }
    metadata.getAsJsonArray("profiles").forEach { profile ->
        requireRestoreSnapshotFields(profile.asJsonObject.getAsJsonObject("backup"))
    }
    return gson.fromJson(metadata, FullBackup::class.java)
}

/** Deserializers default missing lists to empty for sync. A replacement must distinguish the two. */
fun requireRestoreSnapshotFields(snapshot: JsonObject) {
    require(snapshot.get("WorkoutStore")?.isJsonObject == true &&
        snapshot.get("WorkoutHistories")?.isJsonArray == true &&
        snapshot.get("SetHistories")?.isJsonArray == true) {
        "Missing workout store, workout history or set history in backup."
    }
}
