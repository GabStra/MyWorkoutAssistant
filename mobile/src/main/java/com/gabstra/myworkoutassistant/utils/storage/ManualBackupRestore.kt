package com.gabstra.myworkoutassistant

import android.content.Context
import com.gabstra.myworkoutassistant.sync.HistorySyncConflictStore
import androidx.room.withTransaction
import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.FullBackup
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryDeletion
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.mergedWithPersonalSettingsOf
import com.gabstra.myworkoutassistant.shared.motion.allReferencedMovementRefs
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementStorage
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.shared.sanitizeRestPlacementInSetHistoriesByWorkoutAndExercise
import com.gabstra.myworkoutassistant.shared.validateWorkoutStoreForRuntimeUse
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.withContext
import java.io.File

private class RollbackRestorePreview : RuntimeException()

/** Only for a confirmed file restore. Watch sync and automatic recovery still use history union. */
internal suspend fun replaceProfileSnapshot(db: AppDatabase, backup: AppBackup, preview: Boolean = false) {
    require(backup.IncludeWorkoutStore != false && backup.OmitCompletedHeartRateSamples != true) {
        "A compact watch sync is not a complete backup."
    }
    val histories = backup.WorkoutHistories
    val ids = histories.mapTo(hashSetOf()) { it.id }
    val deletions = backup.PhoneDeletedHistoryIds.orEmpty()
    require(deletions.none { it in ids }) { "Backup contains both a session and its deletion." }
    require(backup.PhoneCompletedHistoryIds.orEmpty().all { it in ids }) { "Incomplete session snapshot." }
    require(backup.SetHistories.all { it.workoutHistoryId in ids } &&
        backup.RestHistories.orEmpty().all { it.workoutHistoryId in ids } &&
        backup.ExerciseSessionProgressions.all { it.workoutHistoryId in ids }) {
        "Backup data references a missing workout session."
    }
    fun <T> unique(rows: List<T>, key: (T) -> Any) {
        require(rows.distinctBy(key).size == rows.size) { "Duplicate record IDs in backup." }
    }
    unique(histories) { it.id }
    unique(backup.SetHistories) { it.id }
    unique(backup.RestHistories.orEmpty()) { it.id }
    unique(backup.ExerciseSessionProgressions) { it.id }
    unique(backup.WorkoutRecords) { it.id }
    unique(backup.ExerciseInfos) { it.id }
    unique(backup.WorkoutSchedules) { it.id }
    unique(backup.ErrorLogs.orEmpty()) { it.id }

    try {
        db.withTransaction {
            val dao = db.workoutHistoryDao()
            dao.clearCompletionJournal()
            dao.clearCompletionRecovery()
            dao.getWorkoutHistoryDeletionIds().chunked(500).forEach { dao.deleteDeletionTombstones(it) }
            db.workoutRecordDao().deleteAll()
            db.workoutScheduleDao().deleteAll()
            db.exerciseSessionProgressionDao().deleteAll()
            db.restHistoryDao().deleteAll()
            db.setHistoryDao().deleteAll()
            db.exerciseInfoDao().deleteAll()
            dao.deleteAll()
            histories.chunked(80).forEach { dao.insertAll(*it.toTypedArray()) }
            dao.insertDeletionTombstones(deletions.map(::WorkoutHistoryDeletion))
            sanitizeRestPlacementInSetHistoriesByWorkoutAndExercise(backup.SetHistories)
                .chunked(80).forEach { db.setHistoryDao().insertAll(*it.toTypedArray()) }
            backup.RestHistories.orEmpty().chunked(80).forEach { db.restHistoryDao().insertAll(*it.toTypedArray()) }
            backup.ExerciseSessionProgressions.chunked(80).forEach {
                db.exerciseSessionProgressionDao().insertAll(*it.toTypedArray())
            }
            backup.ExerciseInfos.chunked(80).forEach { db.exerciseInfoDao().insertAll(*it.toTypedArray()) }
            backup.WorkoutSchedules.chunked(80).forEach { db.workoutScheduleDao().insertAll(*it.toTypedArray()) }
            backup.WorkoutRecords.chunked(80).forEach { db.workoutRecordDao().insertAll(*it.toTypedArray()) }
            backup.ErrorLogs?.let { logs ->
                db.errorLogDao().deleteAll()
                logs.chunked(80).forEach { db.errorLogDao().insertAll(*it.toTypedArray()) }
            }
            if (preview) throw RollbackRestorePreview()
        }
    } catch (_: RollbackRestorePreview) {
        // Exercise the same constraints on every profile before publishing any changes.
    }
}

internal suspend fun restoreSelectedSnapshot(
    context: Context,
    snapshot: FullBackup,
    staged: File,
    replaceAllProfiles: Boolean = false,
) {
    val ids = snapshot.profiles.map { it.profileId }.toSet()
    require(ids.isNotEmpty() && ids.size == snapshot.profiles.size &&
        ids.all { it.matches(Regex("[a-zA-Z0-9_-]+")) }) { "Invalid or duplicate backup profiles." }
    require(snapshot.activeProfileId == null || snapshot.activeProfileId in ids) { "Unknown active profile." }
    snapshot.settings?.healthConnectProfileId?.let { id ->
        require(id in ids || Profiles.profiles(context).any { it.id == id }) { "Unknown Health Connect profile." }
    }
    val repository = WorkoutStoreRepository(context.filesDir, context.filesDir)
    val shared = repository.migrateWorkoutStore(snapshot.sharedStoreForRestore())
    validateWorkoutStoreForRuntimeUse(shared)
    val supplied = snapshot.exerciseMovements.map { it.movementRef }.toSet()
    val missing = shared.allReferencedMovementRefs().filterNot { it in supplied }
    missing.forEach { ref ->
        requireNotNull(ExerciseMovementStorage.readMovementJson(context, ref)) { "Missing movement: ${ref.movementId}" }
    }
    val profiles = snapshot.profiles.map { profile ->
        val store = shared.mergedWithPersonalSettingsOf(profile.backup.WorkoutStore)
        validateWorkoutStoreForRuntimeUse(store)
        val db = AppDatabase.getDatabase(context, profile.profileId)
        replaceProfileSnapshot(db, profile.backup, preview = true)
        Triple(profile, store, db)
    }
    withContext(Dispatchers.IO + NonCancellable) {
        restoreFullBackupPayloads(
            context,
            snapshot,
            staged,
            replaceExisting = true,
            pruneUnlistedRecordings = replaceAllProfiles,
        )
        repository.saveSharedContent(shared)
        for ((profile, store, db) in profiles) {
            if (!Profiles.ensureProfile(context, profile.profileId, profile.profileName)) {
                Profiles.rename(context, profile.profileId, profile.profileName)
            }
            replaceProfileSnapshot(db, profile.backup)
            WorkoutStoreRepository(Profiles.directory(context, profile.profileId), context.filesDir)
                .savePersonalSettings(store)
        }
        val targetActiveId = snapshot.activeProfileId ?: snapshot.profiles.first().profileId
        if (replaceAllProfiles || snapshot.activeProfileId != null) {
            Profiles.setActiveProfile(context, targetActiveId)
        }
        if (replaceAllProfiles) {
            Profiles.profiles(context)
                .filterNot { it.id in ids }
                .forEach { stale -> Profiles.delete(context, stale.id) }
        }
        restoreFullBackupSettings(context, snapshot.settings)
        for (profile in snapshot.profiles) {
            HistorySyncConflictStore.restored(context, profile.profileId,
                profile.backup.WorkoutHistories.filter { it.isDone }.map { it.id })
        }
    }
}
