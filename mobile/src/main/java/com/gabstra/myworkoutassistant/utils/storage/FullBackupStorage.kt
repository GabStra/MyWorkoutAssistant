package com.gabstra.myworkoutassistant

import android.content.Context
import android.util.Base64
import android.util.Log
import com.gabstra.myworkoutassistant.insights.RemoteOpenAiConfig
import com.gabstra.myworkoutassistant.insights.WorkoutInsightsMode
import com.gabstra.myworkoutassistant.insights.WorkoutInsightsSettingsStore
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.FullBackup
import com.gabstra.myworkoutassistant.shared.FullBackupSettings
import com.gabstra.myworkoutassistant.shared.MotionCaptureFileBackup
import com.gabstra.myworkoutassistant.shared.ProfileBackup
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.mergedWithPersonalSettingsOf
import com.gabstra.myworkoutassistant.shared.motion.collectExerciseMovementBackups
import com.gabstra.myworkoutassistant.shared.motion.restoreExerciseMovementBackups
import com.gabstra.myworkoutassistant.shared.personalSettingsOnly
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.shared.sharedContentOnly
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File
import java.io.OutputStream
import java.io.Writer
import java.nio.charset.StandardCharsets
import java.util.Base64 as JavaBase64
import java.util.zip.GZIPInputStream
import java.util.zip.GZIPOutputStream

private const val TAG = "FullBackup"

private const val SHARED_STORE_FILE = "workout_store.json"
private const val MOTION_CAPTURE_ROOT = "motion_capture"

/**
 * Builds a backup of the whole install: the shared content once, every profile with its own
 * personal settings and history, shared movement payloads and device-wide settings. Sensor
 * recordings are written separately by [writeMotionCaptureFiles].
 *
 * Returns null when there is nothing to export yet.
 */
suspend fun createFullBackupMetadata(context: Context): FullBackup? = withContext(Dispatchers.IO) {
    val profiles = Profiles.profiles(context)
    if (profiles.isEmpty()) return@withContext null
    val sharedStore = readSharedStore(context) ?: return@withContext null

    val profileBackups = profiles.mapNotNull { profile ->
        val merged = WorkoutStoreRepository(
            Profiles.directory(context, profile.id),
            context.filesDir,
        ).getWorkoutStore()
        val db = AppDatabase.getDatabase(context, profile.id)
        val backup = requireNotNull(createAppBackup(
            merged, db, context, allowEmpty = true, throwOnError = true, includeExerciseMovements = false,
        ))
        ProfileBackup(
            profileId = profile.id,
            profileName = profile.name,
            // Only the personal half: the shared content is stored once on the envelope, and
            // device-wide settings are collected separately.
            backup = backup.copy(
                WorkoutStore = backup.WorkoutStore.personalSettingsOnly(),
                ExerciseMovements = null,
                MobileLlmEnabled = null,
                WorkoutInsightsMode = null,
                RemoteInsightsBaseUrl = null,
                RemoteInsightsApiKey = null,
                RemoteInsightsModel = null,
                WorkoutInsightsCustomInstructions = null,
            ),
        )
    }

    val movements = collectExerciseMovementBackups(context, sharedStore)

    FullBackup(
        createdAtEpochMs = System.currentTimeMillis(),
        sharedStore = sharedStore,
        activeProfileId = Profiles.activeProfileId(context),
        profiles = profileBackups,
        exerciseMovements = movements,
        settings = collectFullBackupSettings(context),
        motionCaptureFiles = emptyList(),
    )
}

fun readSharedStore(context: Context): com.gabstra.myworkoutassistant.shared.WorkoutStore? {
    val file = File(context.filesDir, SHARED_STORE_FILE)
    if (!file.exists()) return null
    // Read through the owning repository so a legacy "Unassigned" plan is converted and the
    // converted file is persisted before the full-backup envelope is built.
    return runCatching {
        WorkoutStoreRepository(context.filesDir, context.filesDir)
            .getWorkoutStore()
            .sharedContentOnly()
    }
        .onFailure { Log.w(TAG, "Could not read the shared store", it) }
        .getOrNull()
}

fun writeSharedStore(context: Context, sharedStore: com.gabstra.myworkoutassistant.shared.WorkoutStore) {
    // The repository owns migration plus the atomic temporary-file swap, so a full restore
    // writes the union shared library through the same path as normal saves.
    WorkoutStoreRepository(context.filesDir, context.filesDir).saveSharedContent(sharedStore)
}

fun restoreFullBackupPayloads(
    context: Context,
    fullBackup: FullBackup,
) {
    restoreExerciseMovementBackups(context, fullBackup.exerciseMovements)
    restoreMotionCaptureFiles(context, fullBackup.motionCaptureFiles)
}

fun restoreFullBackupSettings(context: Context, settings: FullBackupSettings?) {
    if (settings == null) return
    settings.mobileLlmEnabled?.let { WorkoutInsightsSettingsStore.setEnabled(context, it) }
    settings.workoutInsightsMode
        ?.let { WorkoutInsightsMode.fromStoredValue(it) }
        ?.let { WorkoutInsightsSettingsStore.setMode(context, it) }
    if (settings.remoteBaseUrl != null || settings.remoteApiKey != null || settings.remoteModel != null) {
        WorkoutInsightsSettingsStore.setRemoteConfig(
            context,
            RemoteOpenAiConfig(
                baseUrl = settings.remoteBaseUrl.orEmpty(),
                apiKey = settings.remoteApiKey.orEmpty(),
                model = settings.remoteModel.orEmpty(),
            ),
        )
    }
    settings.customInstructions?.let { WorkoutInsightsSettingsStore.setCustomInstructions(context, it) }
    settings.alertSoundEnabled?.let { AlertSoundPreferences.setEnabled(context, it) }
    settings.healthConnectProfileId?.let { Profiles.setHealthConnectProfile(context, it) }
}

private fun collectFullBackupSettings(context: Context): FullBackupSettings =
    FullBackupSettings(
        mobileLlmEnabled = WorkoutInsightsSettingsStore.isEnabled(context),
        workoutInsightsMode = WorkoutInsightsSettingsStore.getMode(context).name,
        remoteBaseUrl = WorkoutInsightsSettingsStore.getRemoteConfig(context).baseUrl,
        remoteApiKey = WorkoutInsightsSettingsStore.getRemoteConfig(context).apiKey,
        remoteModel = WorkoutInsightsSettingsStore.getRemoteConfig(context).model,
        customInstructions = WorkoutInsightsSettingsStore.getCustomInstructions(context),
        alertSoundEnabled = AlertSoundPreferences.isEnabled(context),
        healthConnectProfileId = Profiles.healthConnectProfileId(context),
    )

internal fun writeMotionCaptureFiles(filesDir: File, writer: Writer) {
    val root = File(filesDir, MOTION_CAPTURE_ROOT)
    if (!root.exists()) return
    val canonicalRoot = root.canonicalFile.toPath()
    var first = true
    val gson = com.google.gson.Gson()
    for (file in root.walkTopDown().onFail { _, error -> throw error }.filter { it.isFile }) {
        require(file.canonicalFile.toPath().startsWith(canonicalRoot)) { "Recording file is outside the capture directory" }
        if (!first) writer.write(",")
        first = false
        writer.write("{\"relativePath\":")
        gson.toJson(file.relativeTo(filesDir).invariantSeparatorsPath, writer)
        writer.write(",\"gzipBase64\":\"")
        val writerStream = object : OutputStream() {
            override fun write(value: Int) = writer.write(value)
            override fun write(bytes: ByteArray, offset: Int, length: Int) {
                writer.write(String(bytes, offset, length, StandardCharsets.US_ASCII))
            }
        }
        GZIPOutputStream(JavaBase64.getEncoder().wrap(writerStream)).use { gzip ->
            file.inputStream().use { input ->
                val buffer = ByteArray(DEFAULT_BUFFER_SIZE)
                while (true) {
                    val read = input.read(buffer)
                    if (read < 0) break
                    gzip.write(buffer, 0, read)
                }
            }
        }
        writer.write("\"}")
    }
}

private fun restoreMotionCaptureFiles(context: Context, files: List<MotionCaptureFileBackup>) {
    files.forEach { entry ->
        runCatching {
            val target = File(context.filesDir, entry.relativePath)
            if (!target.canonicalPath.startsWith(File(context.filesDir, MOTION_CAPTURE_ROOT).canonicalPath)) {
                Log.w(TAG, "Refusing to restore outside motion_capture: ${entry.relativePath}")
                return@runCatching
            }
            target.parentFile?.mkdirs()
            val compressed = Base64.decode(entry.gzipBase64, Base64.NO_WRAP)
            GZIPInputStream(compressed.inputStream()).use { input ->
                target.outputStream().use { output -> input.copyTo(output) }
            }
        }.onFailure { Log.w(TAG, "Could not restore ${entry.relativePath}", it) }
    }
}
