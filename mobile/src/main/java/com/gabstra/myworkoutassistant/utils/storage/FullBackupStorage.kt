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
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.calculateWorkoutStoreHash
import com.gabstra.myworkoutassistant.utils.storage.RestoreHistoryPreflight
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.mergedWithPersonalSettingsOf
import com.gabstra.myworkoutassistant.shared.motion.collectExerciseMovementBackups
import com.gabstra.myworkoutassistant.shared.motion.restoreExerciseMovementBackups
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementStorage
import com.gabstra.myworkoutassistant.shared.motion.resolveMovementJson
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
import java.util.UUID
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
            owner = profile,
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

/** Include profiles omitted from the backup as well as incoming, incomplete and scheduled work. */
internal suspend fun referencedWorkoutIds(context: Context, backup: FullBackup): Set<UUID> {
    val ids = mutableSetOf<UUID>()
    for (profile in Profiles.profiles(context)) {
        val db = AppDatabase.getDatabase(context, profile.id)
        db.workoutHistoryDao().getAllWorkoutHistories().forEach { ids.add(it.workoutId); ids.add(it.globalId) }
        db.workoutRecordDao().getAll().mapTo(ids) { it.workoutId }
        db.workoutScheduleDao().getAllSchedules().mapTo(ids) { it.workoutId }
    }
    for (profile in backup.profiles) {
        profile.backup.WorkoutHistories.forEach { ids.add(it.workoutId); ids.add(it.globalId) }
        profile.backup.WorkoutRecords.mapTo(ids) { it.workoutId }
        profile.backup.WorkoutSchedules.mapTo(ids) { it.workoutId }
    }
    return ids
}

internal fun writeSharedStore(
    context: Context,
    sharedStore: WorkoutStore,
    expectedLocal: WorkoutStore,
): WorkoutStore {
    return WorkoutStoreRepository(context.filesDir, context.filesDir).updateSharedContentAtomically { current ->
        if (expectedLocal.workoutPlans.all { old -> sharedStore.workoutPlans.any { it.id == old.id } }) {
            return@updateSharedContentAtomically RestoreHistoryPreflight.mergeStores(current, sharedStore)
        }
        // The preflight already merged the library. Re-unioning it here would resurrect retired plans.
        check(calculateWorkoutStoreHash(current.sharedContentOnly()) == calculateWorkoutStoreHash(expectedLocal)) { "Shared library changed during restore" }
        sharedStore
    }
}

fun restoreFullBackupPayloads(
    context: Context,
    fullBackup: FullBackup,
    stagedFiles: File,
    replaceExisting: Boolean = false,
    pruneUnlistedRecordings: Boolean = false,
) {
    validateMotionCaptureRestore(context.filesDir, stagedFiles, replaceExisting)
    val stagedMovements = stageExerciseMovementBackups(fullBackup.exerciseMovements)
    val root = File(context.filesDir, MOTION_CAPTURE_ROOT).canonicalFile.toPath()
    val stagedTargets = hashSetOf<java.nio.file.Path>()
    // All parsing, decompression, validation and conflict checks finish before the first
    // live write. Only a confirmed snapshot may replace a recording at the same path.
    stagedMovements.forEach { (ref, json) -> ExerciseMovementStorage.writeMovementJson(context, ref, json) }
    stagedFiles.walkTopDown().onFail { _, error -> throw error }.filter { it.isFile }.forEach { file ->
        val target = File(context.filesDir, file.relativeTo(stagedFiles).path).canonicalFile
        require(target.toPath().startsWith(root))
        stagedTargets.add(target.toPath())
        if (replaceExisting && target.exists()) {
            java.nio.file.Files.move(file.toPath(), target.toPath(), java.nio.file.StandardCopyOption.REPLACE_EXISTING)
        } else if (!target.exists()) {
            target.parentFile?.mkdirs()
            java.nio.file.Files.move(file.toPath(), target.toPath())
        }
    }
    if (replaceExisting && pruneUnlistedRecordings) {
        val rootDir = root.toFile()
        if (rootDir.exists()) {
            rootDir.walkBottomUp().forEach { existing ->
                val path = existing.canonicalFile.toPath()
                if (path == root) return@forEach
                if (existing.isFile && path !in stagedTargets) {
                    existing.delete()
                } else if (existing.isDirectory && existing.list().isNullOrEmpty()) {
                    existing.delete()
                }
            }
        }
    }
}

/** Fully validate movement backup data without touching the live movement directory. */
internal fun stageExerciseMovementBackups(
    movementBackups: List<com.gabstra.myworkoutassistant.shared.ExerciseMovementBackup>,
): List<Pair<com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementRef, String>> {
    val staged = movementBackups.map { backup -> backup.movementRef to requireNotNull(backup.resolveMovementJson()) }
    val conflicts = staged.groupBy { it.first.movementId }.values.any { versions ->
        versions.map { it.first.contentHash }.distinct().size > 1
    }
    require(!conflicts) { "Backup contains conflicting versions of the same exercise movement." }
    return staged.distinctBy { it.first.movementId to it.first.contentHash }
}

/** Fail before restore writes if an incoming recording would overwrite different local data. */
internal fun validateMotionCaptureRestore(filesDir: File, stagedFiles: File, replaceExisting: Boolean = false) {
    val root = File(filesDir, MOTION_CAPTURE_ROOT).canonicalFile.toPath()
    stagedFiles.walkTopDown().onFail { _, error -> throw error }.filter { it.isFile }.forEach { incoming ->
        val target = File(filesDir, incoming.relativeTo(stagedFiles).path).canonicalFile
        require(target.toPath().startsWith(root) && target.toPath() != root) { "Invalid motion capture path" }
        if (target.exists()) {
            require(target.isFile && (replaceExisting || incoming.length() == target.length() && streamsEqual(incoming, target))) {
                "Restore would overwrite a different motion recording"
            }
        }
    }
}

private fun streamsEqual(first: File, second: File): Boolean {
    first.inputStream().buffered().use { left ->
        second.inputStream().buffered().use { right ->
            val a = ByteArray(DEFAULT_BUFFER_SIZE)
            val b = ByteArray(DEFAULT_BUFFER_SIZE)
            while (true) {
                val count = left.read(a)
                if (count < 0) return right.read() < 0
                var read = 0
                while (read < count) {
                    val n = right.read(b, read, count - read)
                    if (n < 0) return false
                    read += n
                }
                if (!(0 until count).all { a[it] == b[it] }) return false
            }
        }
    }
}

fun restoreFullBackupSettings(context: Context, settings: FullBackupSettings?) {
    if (settings == null) return
    settings.mobileLlmEnabled?.let { WorkoutInsightsSettingsStore.setEnabled(context, it) }
    settings.workoutInsightsMode
        ?.let { WorkoutInsightsMode.fromStoredValue(it) }
        ?.let { WorkoutInsightsSettingsStore.setMode(context, it) }
    if (settings.remoteBaseUrl != null || settings.remoteApiKey != null || settings.remoteModel != null) {
        val current = WorkoutInsightsSettingsStore.getRemoteConfig(context)
        WorkoutInsightsSettingsStore.setRemoteConfig(
            context,
            RemoteOpenAiConfig(
                baseUrl = settings.remoteBaseUrl ?: current.baseUrl,
                apiKey = settings.remoteApiKey ?: current.apiKey,
                model = settings.remoteModel ?: current.model,
            ),
        )
    }
    settings.customInstructions?.let { WorkoutInsightsSettingsStore.setCustomInstructions(context, it) }
    settings.alertSoundEnabled?.let { AlertSoundPreferences.setEnabled(context, it) }
    settings.healthConnectProfileId?.let { Profiles.setHealthConnectProfile(context, it) }
}

internal fun validateFullBackupSettingsRestore(
    local: FullBackupSettings,
    incoming: FullBackupSettings?,
) {
    require(!com.gabstra.myworkoutassistant.utils.storage.RestoreHistoryPreflight.settingsConflict(local, incoming)) {
        "Restore contains device settings that differ from current settings."
    }
}

internal fun collectFullBackupSettings(context: Context): FullBackupSettings =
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

internal fun stageRecording(stagedFiles: File, entry: MotionCaptureFileBackup) {
    val root = File(stagedFiles, MOTION_CAPTURE_ROOT).canonicalFile.toPath()
    val target = File(stagedFiles, entry.relativePath).canonicalFile
    require(target.toPath().startsWith(root) && target.toPath() != root) {
        "Invalid motion capture path"
    }
    target.parentFile?.mkdirs()
    require(target.createNewFile()) { "Duplicate motion capture path" }
    val compressed = Base64.decode(entry.gzipBase64, Base64.NO_WRAP)
    GZIPInputStream(compressed.inputStream()).use { input ->
        target.outputStream().use { output -> input.copyTo(output) }
    }
}
