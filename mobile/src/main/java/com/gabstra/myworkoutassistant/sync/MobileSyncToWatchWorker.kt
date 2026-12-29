package com.gabstra.myworkoutassistant.sync

import android.content.Context
import android.net.Uri
import android.util.Log
import androidx.work.BackoffPolicy
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import com.gabstra.myworkoutassistant.ensureRestSeparatedByExercises
import com.gabstra.myworkoutassistant.ensureRestSeparatedBySets
import com.gabstra.myworkoutassistant.sendAppBackup
import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.AppDatabase
import androidx.room.withTransaction
import com.gabstra.myworkoutassistant.shared.sync.HistorySyncSnapshot
import com.gabstra.myworkoutassistant.shared.datalayer.DataLayerPaths
import com.gabstra.myworkoutassistant.shared.datalayer.syncProfileLabel
import com.gabstra.myworkoutassistant.shared.datalayer.SyncHistoryRetention
import com.gabstra.myworkoutassistant.shared.datalayer.WATCH_INSTALL_ID_KEY
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.WorkoutStoreValidationException
import com.gabstra.myworkoutassistant.shared.profile.UserProfile
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.shared.motion.collectExerciseMovementBackups
import com.gabstra.myworkoutassistant.shared.motion.InvalidExerciseMovementPayloadException
import com.gabstra.myworkoutassistant.shared.sortedLatestFirst
import com.gabstra.myworkoutassistant.shared.sync.PhoneToWearContentDigest
import com.gabstra.myworkoutassistant.shared.validateWorkoutStoreForRuntimeUse
import com.gabstra.myworkoutassistant.shared.workout.model.isNormallyCompleted
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Rest
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.DataMapItem
import com.google.android.gms.wearable.Wearable
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import java.util.UUID
import java.util.concurrent.TimeUnit

class MobileSyncToWatchWorker(
    appContext: Context,
    workerParams: WorkerParameters
) : CoroutineWorker(appContext, workerParams) {

    override suspend fun doWork(): Result {
        val isManualSync = inputData.getBoolean(INPUT_IS_MANUAL_SYNC, false)
        val profilePosition = inputData.getString(INPUT_PROFILE_POSITION)
        val isFinalJob = inputData.getBoolean(INPUT_IS_FINAL_JOB, true)
        val isGlobalSync = inputData.getBoolean(INPUT_IS_GLOBAL_SYNC, true)
        val capturedFingerprint = inputData.getString(INPUT_SYNC_FINGERPRINT)
        // Push the profile this run targets, not necessarily the one the phone is showing.
        val targetProfileId = inputData.getString(INPUT_PROFILE_ID)
            ?: Profiles.activeProfileId(applicationContext)
        var transactionId: String? = null
        var capture: VerifiedManualSync.Capture? = null
        var payloadDigest: String? = null
        return runCatching {
            val context = applicationContext
            val dataClient = Wearable.getDataClient(context)
            val targetProfile = Profiles.profiles(context).firstOrNull { it.id == targetProfileId }
            if (targetProfile == null) {
                // A profile can be deleted between enqueue and execution. Skipping keeps the
                // remaining profile jobs alive and avoids recreating deleted data on the watch.
                Log.w(TAG, "Skipping sync for profile $targetProfileId: it is no longer on this phone")
                if (isGlobalSync && isFinalJob) {
                    PhoneToWatchSyncCoordinator.onWorkerSyncAttemptSucceeded(
                        context.applicationContext,
                        capturedFingerprint,
                        isManualSync,
                    )
                }
                return Result.success()
            }

            // Always sends the complete logical profile snapshot. Confirmation is bound to this
            // exact content, so the receiver must get the full store rather than a placeholder.
            if (isManualSync && isGlobalSync) capture = VerifiedManualSync.begin(context, targetProfileId)
            val appBackup = buildPhoneProfileSyncPayload(
                context = context,
                targetProfile = targetProfile,
                isManualSync = isManualSync,
                runAttemptCount = runAttemptCount,
                captureGeneration = true,
            ).appBackup

            workerSyncMutex.withLock {
                Log.d(
                    TAG,
                    "SYNC_TRACE event=worker_start side=mobile channel=full_backup"
                )
                sendAppBackup(
                    dataClient = dataClient,
                    appBackup = appBackup,
                    allowStoreReference = runAttemptCount == 0 && appBackup.PendingHistoryRestore == null,
                    context = context,
                    onProgress = { phase, acknowledgedProgress ->
                        transactionId?.let { activeTransactionId ->
                            if (isGlobalSync) {
                                PhoneToWatchSyncCoordinator.updateManualSyncState(
                                    transactionId = activeTransactionId,
                                    phase = phase,
                                    progress = acknowledgedProgress,
                                )
                            }
                        }
                    },
                    onTransactionStarted = { startedTransactionId ->
                        transactionId = startedTransactionId
                        capture?.register(startedTransactionId)
                        if (isGlobalSync) {
                            PhoneToWatchSyncCoordinator.onTransactionStarted(
                                startedTransactionId,
                                hasFollowUp = !isFinalJob,
                                profileName = syncProfileLabel(targetProfile.name, profilePosition)
                            )
                        }
                    },
                    // Later profiles follow as separate transactions; the watch must not
                    // drop its sync overlay between them.
                    hasFollowUp = !isFinalJob,
                    phoneDisplaysPhases = isGlobalSync,
                    profilePosition = profilePosition,
                    onPayloadDigest = { payloadDigest = it },
                    batchId = if (runAttemptCount == 0) inputData.getString(INPUT_BATCH) else null,
                    remainingProfiles = inputData.getStringArray(INPUT_REMAINING)?.toList().orEmpty(),
                )
                capture?.finish(appBackup.SyncSenderId, appBackup.SyncGeneration, payloadDigest)
                if (isGlobalSync) {
                    transactionId?.let {
                        PhoneToWatchSyncCoordinator.onProfileSyncFinished(it, hasFollowUp = !isFinalJob)
                    }
                }
            }
            Log.d(
                TAG,
                "SYNC_TRACE event=worker_complete side=mobile channel=full_backup"
            )
            if (isGlobalSync && isFinalJob) {
                PhoneToWatchSyncCoordinator.onWorkerSyncAttemptSucceeded(
                    context.applicationContext,
                    capturedFingerprint,
                    isManualSync
                )
            }
            Result.success()
        }.also { capture?.release() }.getOrElse { exception ->
            if (exception is CancellationException) {
                if (isGlobalSync) PhoneToWatchSyncCoordinator.onWorkerSyncStopped()
                throw exception
            }
            if (exception is WorkoutStoreValidationException) {
                Log.e(TAG, "Mobile sync worker aborted because workout-store validation failed: ${exception.userMessage}")
                if (isGlobalSync) PhoneToWatchSyncCoordinator.onWorkerSyncStopped()
                return Result.failure()
            }
            if (exception is InvalidExerciseMovementPayloadException) {
                Log.e(TAG, "Mobile sync cannot continue because movement payloads are missing or invalid: ${exception.movementIds}")
                if (isGlobalSync) PhoneToWatchSyncCoordinator.onWorkerSyncFailedDueToMovementPayload()
                return Result.failure()
            }
            // The watch refuses this exact data every time, so retrying only repeats the transfer.
            if (exception.message?.contains("workout changes conflict") == true) {
                Log.e(TAG, "Mobile sync stopped: the watch has conflicting workout changes")
                if (isGlobalSync) PhoneToWatchSyncCoordinator.onWorkerSyncStopped()
                return Result.failure()
            }
            Log.e(TAG, "SYNC_TRACE event=worker_retry side=mobile channel=full_backup", exception)
            Log.e(TAG, "Mobile sync worker failed", exception)
            val shouldRetry = !isGlobalSync ||
                PhoneToWatchSyncCoordinator.onWorkerSyncAttemptWillRetry(applicationContext)
            if (shouldRetry) {
                Result.retry()
            } else {
                // A user-triggered manual sync is being enqueued immediately, so avoid leaving the old
                // failed unique work in exponential backoff ahead of the replacement request.
                Result.success()
            }
        }
    }

    companion object {
        private const val TAG = "MobileSyncToWatchWorker"
        const val UNIQUE_WORK_NAME = "mobile_sync_to_watch"
        const val SYNC_TAG = "mobile_sync_to_watch_work"
        private const val INPUT_BATCH = "inventory_batch"
        private const val INPUT_REMAINING = "remaining_profiles"
        private const val INPUT_IS_MANUAL_SYNC = "is_manual_sync"
        private const val INPUT_PROFILE_ID = "profile_id"
        private const val INPUT_PROFILE_POSITION = "profile_position"
        private const val INPUT_IS_FINAL_JOB = "is_final_job"
        private const val INPUT_IS_GLOBAL_SYNC = "is_global_sync"
        private const val INPUT_SYNC_FINGERPRINT = "sync_fingerprint"
        private val workerSyncMutex = Mutex()

        /** Automatic sync: schedules only profiles that are not already confirmed on every watch. */
        suspend fun enqueue(context: Context, fingerprint: String? = null) {
            enqueueInternal(context, ExistingWorkPolicy.KEEP, fingerprint = fingerprint)
        }

        /** Only fresh two-sided proofs from this probe may skip a manual exchange. */
        suspend fun enqueueManual(
            context: Context, fingerprint: String? = null, inventoryId: String? = null,
            verifiedProfiles: Set<String> = emptySet(),
        ) {
            enqueueInternal(
                context,
                ExistingWorkPolicy.REPLACE,
                isManualSync = true,
                inventoryId = inventoryId,
                verifiedProfiles = verifiedProfiles,
                fingerprint = fingerprint,
            )
        }

        /** Pushes one profile's data, e.g. after a watch claims that profile. */
        fun enqueueForProfile(context: Context, profileId: String) {
            val request = OneTimeWorkRequestBuilder<MobileSyncToWatchWorker>()
                .setInputData(
                    workDataOf(
                        INPUT_IS_MANUAL_SYNC to false,
                        INPUT_PROFILE_ID to profileId,
                        INPUT_IS_FINAL_JOB to true,
                        INPUT_IS_GLOBAL_SYNC to false,
                    )
                )
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 10, TimeUnit.SECONDS)
                .build()
            // Its own chain per profile: sharing the active profile's unique name would let
            // KEEP drop this push and REPLACE (manual sync) cancel it.
            WorkManager.getInstance(context.applicationContext).enqueueUniqueWork(
                "${UNIQUE_WORK_NAME}_$profileId",
                ExistingWorkPolicy.KEEP,
                request,
            )
        }

        private suspend fun enqueueInternal(
            context: Context,
            policy: ExistingWorkPolicy,
            isManualSync: Boolean = false,
            inventoryId: String? = null,
            verifiedProfiles: Set<String> = emptySet(),
            fingerprint: String? = null,
        ) {
            val appContext = context.applicationContext
            val profiles = Profiles.profiles(appContext)
            val jobs = planAutomaticProfileSyncJobs(
                appContext, profiles.filterNot { it.id in verifiedProfiles }, isManualSync,
            )
            if (jobs.isEmpty()) {
                Log.w(TAG, "No phone profiles need a sync transfer")
                // Keep the automatic fingerprint bookkeeping consistent even when every profile
                // was already confirmed, so the coordinator does not retry this state forever.
                if (isManualSync) {
                    PhoneToWatchSyncCoordinator.onWorkerSyncAttemptSucceeded(appContext, fingerprint, true)
                } else {
                    PhoneToWatchSyncCoordinator.markAutomaticSyncCompleted(appContext, fingerprint)
                }
                return
            }
            // Manual runs already negotiated on the endpoint probe. Other chains piggyback
            // the remaining inventories on their first profile handshake.
            val remaining = jobs.drop(1).map { it.profileId }
                .takeIf { inventoryId == null && it.size in 1..32 && it.all { id -> id.length <= 64 } }
            val batchId = inventoryId ?: remaining?.let { UUID.randomUUID().toString() }
            val requests = jobs.mapIndexed { index, job ->
                OneTimeWorkRequestBuilder<MobileSyncToWatchWorker>()
                    .setInputData(
                        workDataOf(
                            INPUT_IS_MANUAL_SYNC to isManualSync,
                            INPUT_PROFILE_ID to job.profileId,
                            INPUT_BATCH to batchId,
                            INPUT_REMAINING to if (index == 0) remaining?.toTypedArray() else null,
                            INPUT_PROFILE_POSITION to "${index + 1}/${jobs.size}",
                            INPUT_IS_FINAL_JOB to job.isFinalJob,
                            INPUT_IS_GLOBAL_SYNC to true,
                            INPUT_SYNC_FINGERPRINT to fingerprint,
                        )
                    )
                    .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 10, TimeUnit.SECONDS)
                    .addTag(SYNC_TAG)
                    .build()
            }
            val workManager = WorkManager.getInstance(appContext)
            var continuation = workManager.beginUniqueWork(
                UNIQUE_WORK_NAME,
                policy,
                requests.first(),
            )
            requests.drop(1).forEach { request ->
                continuation = continuation.then(request)
            }
            continuation.enqueue()
        }
    }
}

/** One profile's fully assembled, validated phone -> Wear payload. */
internal data class PhoneProfileSyncPayload(
    val profile: UserProfile,
    val appBackup: AppBackup,
)

/**
 * Builds the complete profile payload once so both the sender and the sync planner hash and
 * transmit exactly the same logical content.
 *
 * @param captureGeneration when true, reserves a fresh sync generation (a real transfer). When
 *   false, the payload is built read-only for digest comparison and never advances the fence.
 */
internal suspend fun buildPhoneProfileSyncPayload(
    context: Context,
    targetProfile: UserProfile,
    isManualSync: Boolean,
    runAttemptCount: Int,
    captureGeneration: Boolean,
    includeExerciseMovements: Boolean = true,
): PhoneProfileSyncPayload {
    val targetProfileId = targetProfile.id
    val db = AppDatabase.getDatabase(context, targetProfileId)
    val workoutStoreRepository = WorkoutStoreRepository(
        Profiles.directory(context, targetProfileId),
        context.filesDir,
    )
    val (syncSenderId, syncGeneration, workoutStore) = if (captureGeneration) {
        val captured = SyncCaptureGeneration.capture(context, targetProfileId) {
            workoutStoreRepository.getWorkoutStore()
        }
        Triple(captured.first, captured.second, captured.third)
    } else {
        Triple<String?, Long?, WorkoutStore>(null, null, workoutStoreRepository.getWorkoutStore())
    }
    validateWorkoutStoreForRuntimeUse(workoutStore)

    val workoutHistoryDao = db.workoutHistoryDao()
    val workoutRecordDao = db.workoutRecordDao()
    val exerciseInfoDao = db.exerciseInfoDao()
    val workoutScheduleDao = db.workoutScheduleDao()
    val errorLogDao = db.errorLogDao()

    val (snapshot, deletedHistoryIds) = db.withTransaction {
        HistorySyncSnapshot.load(db) to workoutHistoryDao.getWorkoutHistoryDeletionIds()
    }
    val workoutHistories = snapshot.histories
    val capturedSets = snapshot.sets
    val capturedRests = snapshot.rests
    val capturedProgressions = snapshot.progressions
    val completedHistoryDigests = snapshot.proofs.mapValues { it.value.full }
    val samplelessHistoryDigests = snapshot.proofs.mapValues { it.value.sampleless }
    val sampleComponents = snapshot.proofs.mapValues { it.value.components }
    val workoutIdsWithHistory = workoutHistories.asSequence().map { it.workoutId }.toHashSet()
    val allowedWorkouts = workoutStore.workouts.filter { workout ->
        workout.isActive || (!workout.isActive && workout.id in workoutIdsWithHistory)
    }

    val workoutRecords = workoutRecordDao.getAll()
    val workoutHistoryIdsWithRecords = workoutRecords.asSequence()
        .map { it.workoutHistoryId }
        .toHashSet()
    val allowedWorkoutIds = allowedWorkouts.asSequence().map { it.id }.toHashSet()
    val restore = HistorySyncConflictStore.pending(context, targetProfileId)
    val restoredIds = restore?.ids.orEmpty().toSet()
    val filteredWorkoutHistories = workoutHistories.filter { workoutHistory ->
        (workoutHistory.isDone && workoutHistory.id in restoredIds) ||
            (workoutHistory.workoutId in allowedWorkoutIds &&
                (workoutHistory.isDone || workoutHistory.id in workoutHistoryIdsWithRecords))
    }

    // Manual sends and retries must carry every eligible history as proof. Skip the automatic
    // retention indexes entirely for those paths rather than computing a selection we discard.
    val retainAllHistories = isManualSync || runAttemptCount > 0 || restore != null
    val validWorkoutHistories = if (retainAllHistories) {
        filteredWorkoutHistories
    } else {
        val historiesById = filteredWorkoutHistories.associateBy { it.id }
        val historyIdsByExercise = capturedSets.asSequence()
            .filter { it.workoutHistoryId != null }
            .groupBy({ it.exerciseId }, { it.workoutHistoryId!! })
            .mapValues { (_, ids) -> ids.toHashSet() }
        val selectedHistoryIds = HashSet<UUID>()
        val exercises = allowedWorkouts.asSequence().flatMap { workout ->
            workout.workoutComponents.asSequence().flatMap { component ->
                when (component) {
                    is Exercise -> sequenceOf(component)
                    is Superset -> component.exercises.asSequence()
                    is Rest -> emptySequence()
                }
            }
        }.distinctBy { it.id }
        exercises.forEach { exercise ->
            historyIdsByExercise[exercise.id]
                ?.asSequence()
                ?.mapNotNull(historiesById::get)
                ?.sortedByDescending { it.startTime }
                ?.take(SyncHistoryRetention.SESSIONS_PER_EXERCISE)
                ?.forEach { selectedHistoryIds += it.id }
        }

        // Preserve in-progress records even when no exercise set row placed the session in a
        // retention window. Records for excluded workouts remain excluded as before.
        workoutRecords.asSequence()
            .filter { it.workoutId in allowedWorkoutIds }
            .map { it.workoutHistoryId }
            .filter { it in historiesById }
            .forEach { selectedHistoryIds += it }

        // Keep the newest normally completed parent session for each active recurring family.
        selectedHistoryIds += requiredRecurringPrescriptionHistoryIds(
            allowedWorkouts = allowedWorkouts,
            histories = filteredWorkoutHistories,
        )
        filteredWorkoutHistories.filter { it.id in selectedHistoryIds }
    }
    val validWorkoutHistoryIds = validWorkoutHistories
        .map { it.id }
        .toHashSet()
    val setHistories = capturedSets.filter { setHistory ->
        setHistory.workoutHistoryId != null &&
            setHistory.workoutHistoryId in validWorkoutHistoryIds
    }
    val restHistories = capturedRests.filter { rest ->
        rest.workoutHistoryId != null && rest.workoutHistoryId in validWorkoutHistoryIds
    }
    val exerciseInfos = exerciseInfoDao.getAllExerciseInfos()
    val workoutSchedules = workoutScheduleDao.getAllSchedules()
    val exerciseSessionProgressions = capturedProgressions
        .filter { progression -> progression.workoutHistoryId in validWorkoutHistoryIds }
    val errorLogs = errorLogDao.getAllErrorLogs().first()

    val adjustedWorkoutStore = adjustedWorkoutStoreForPhoneSync(workoutStore)
    val appBackup = AppBackup(
        adjustedWorkoutStore,
        validWorkoutHistories,
        setHistories,
        exerciseInfos,
        workoutSchedules,
        workoutRecords,
        exerciseSessionProgressions,
        errorLogs.takeIf { it.isNotEmpty() },
        restHistories,
        ExerciseMovements = if (includeExerciseMovements) {
            collectExerciseMovementBackups(context, adjustedWorkoutStore)
        } else {
            null
        },
        ProfileId = targetProfileId,
        ProfileName = targetProfile.name,
        // Confirmation identity covers the full store; never send a placeholder when a receipt
        // might later be treated as proof that the watch holds this content.
        IncludeWorkoutStore = true,
        SyncSenderId = syncSenderId,
        SyncGeneration = syncGeneration,
        PhoneCompletedHistoryIds = workoutHistories.asSequence().filter { it.isDone }.map { it.id }.toList(),
        PhoneCompletedHistoryDigests = completedHistoryDigests,
        PhoneCompletedHistorySamplelessDigests = samplelessHistoryDigests,
        PhoneCompletedHistorySampleComponents = sampleComponents,
        PhoneDeletedHistoryIds = deletedHistoryIds,
        PendingHistoryRestore = restore?.let { request ->
            request.copy(ids = request.ids.filter { it in validWorkoutHistoryIds && it.toString() in completedHistoryDigests })
        },
    )
    return PhoneProfileSyncPayload(targetProfile, appBackup)
}

/** The actual receiving watch, identified by node and its current app install. */
internal data class WatchSyncTarget(
    val nodeId: String,
    val installId: String,
)

/**
 * Resolves every connected watch together with its persisted install id.
 *
 * Returns `null` when the set cannot be established with certainty (no node, unreadable identity
 * or missing install id). Callers must treat `null` as "unknown receiver" and send every profile;
 * never guess, because a wrong guess could suppress a needed transfer after a watch reset.
 */
internal suspend fun resolveWatchSyncTargets(context: Context): List<WatchSyncTarget>? {
    return try {
        val nodes = Tasks.await(Wearable.getNodeClient(context).connectedNodes)
        if (nodes.isEmpty()) return null
        val dataClient = Wearable.getDataClient(context)
        nodes.map { node ->
            val uri = Uri.Builder()
                .scheme("wear")
                .authority(node.id)
                .path(DataLayerPaths.WATCH_IDENTITY_PATH)
                .build()
            val identityItems = Tasks.await(dataClient.getDataItems(uri))
            val installId = identityItems.asSequence()
                .map { item -> DataMapItem.fromDataItem(item).dataMap.getString(WATCH_INSTALL_ID_KEY) }
                .firstOrNull { value -> !value.isNullOrBlank() }
            if (installId.isNullOrBlank()) return null
            WatchSyncTarget(node.id, installId)
        }
    } catch (exception: Exception) {
        Log.w(TAG_PLAN, "Unable to resolve watch sync targets; sending every profile", exception)
        null
    }
}

private const val TAG_PLAN = "MobileSyncPlan"

/**
 * Automatic sync plan: keeps only profiles that at least one connected watch has not confirmed
 * for its current install. Any uncertainty (unknown receiver, digest failure, read failure)
 * keeps the profile, so the optimization can never suppress a needed transfer.
 */
internal suspend fun planAutomaticProfileSyncJobs(
    context: Context,
    profiles: List<UserProfile>,
    isManualSync: Boolean = false,
): List<ProfileSyncJob> = withContext(Dispatchers.IO) {
    // A phone-side receipt proves what the watch received previously, not that the
    // watch has no newer or previously unqueued history. A manual sync must exchange
    // the inventory even if every phone-side digest is unchanged.
    if (isManualSync) return@withContext planProfileSyncJobs(profiles.distinctBy { it.id })
    val targets = resolveWatchSyncTargets(context)
    val confirmationStore = ProfileSyncConfirmationStore.forContext(context)
    val digests = if (targets.isNullOrEmpty()) emptyMap() else profiles.associate { profile ->
        profile.id to runCatching {
            buildPhoneProfileSyncPayload(
                context = context,
                targetProfile = profile,
                isManualSync = isManualSync,
                runAttemptCount = 0,
                captureGeneration = false,
                includeExerciseMovements = true,
            ).let { payload -> PhoneToWearContentDigest.of(payload.appBackup) }
        }.getOrNull()
    }
    // A previous manual sync or retry retains every completed history and therefore records a
    // different digest than the compact automatic payload. Compute that full digest lazily so an
    // already-synced watch is not sent a redundant automatic backup.
    val fullDigests = mutableMapOf<String, String?>()
    suspend fun fullDigestOf(profile: UserProfile): String? =
        if (profile.id in fullDigests) {
            fullDigests[profile.id]
        } else {
            runCatching {
                buildPhoneProfileSyncPayload(
                    context = context,
                    targetProfile = profile,
                    isManualSync = true,
                    runAttemptCount = 0,
                    captureGeneration = false,
                    includeExerciseMovements = true,
                ).let { payload -> PhoneToWearContentDigest.of(payload.appBackup) }
            }.getOrNull().also { fullDigests[profile.id] = it }
        }
    val needingSync = if (targets.isNullOrEmpty()) {
        profiles.distinctBy { it.id }
    } else {
        profiles.distinctBy { it.id }.filter { profile ->
            val compactDigest = digests[profile.id]
            if (compactDigest == null) {
                true
            } else {
                targets.any { target ->
                    !isAnyProfileDigestConfirmed(
                        confirmationStore = confirmationStore,
                        nodeId = target.nodeId,
                        installId = target.installId,
                        profileId = profile.id,
                        compactDigest = compactDigest,
                        fullDigestProvider = { fullDigestOf(profile) },
                    )
                }
            }
        }
    }
    planProfileSyncJobs(needingSync)
}

/**
 * Checks whether [nodeId]/[installId] has confirmed either the compact automatic payload digest or
 * (when different) the full-history payload digest produced by a manual sync or retry. Both
 * payloads share the same store/inventory/deletion metadata; the full payload is a strict superset.
 */
internal suspend fun isAnyProfileDigestConfirmed(
    confirmationStore: ProfileSyncConfirmationStore,
    nodeId: String,
    installId: String,
    profileId: String,
    compactDigest: String,
    fullDigestProvider: suspend () -> String?,
): Boolean {
    if (confirmationStore.isContentConfirmed(nodeId, installId, profileId, compactDigest)) {
        return true
    }
    val fullDigest = fullDigestProvider() ?: return false
    return fullDigest != compactDigest &&
        confirmationStore.isContentConfirmed(nodeId, installId, profileId, fullDigest)
}

/**
 * Pure planning rule behind [planAutomaticProfileSyncJobs], separated so the decision can be
 * exercised without an Android device.
 *
 * A profile is skipped only when BOTH hold: the receiver set is known and non-empty, and every
 * receiver has durably confirmed the exact content digest for its current install. Anything else
 * (unknown receiver, digest failure, a single unconfirmed watch) keeps the profile. Final-only
 * completion follows from [planProfileSyncJobs] over the kept list.
 */
internal fun planProfileSyncJobsForTargets(
    profiles: List<UserProfile>,
    targets: List<WatchSyncTarget>?,
    digestOf: (UserProfile) -> String?,
    isConfirmed: (WatchSyncTarget, UserProfile, String) -> Boolean,
): List<ProfileSyncJob> {
    val distinctProfiles = profiles.distinctBy { it.id }
    if (targets.isNullOrEmpty()) {
        // No proven receiver: sending is the only safe choice.
        return planProfileSyncJobs(distinctProfiles)
    }
    val needingSync = distinctProfiles.filter { profile ->
        val digest = digestOf(profile)
        if (digest == null) {
            // No digest means no valid proof the watch has this content: send it.
            true
        } else {
            targets.any { target -> !isConfirmed(target, profile, digest) }
        }
    }
    return planProfileSyncJobs(needingSync)
}

/** Normalize the complete shared workout list; only history rows are profile-pruned. */
internal fun adjustedWorkoutStoreForPhoneSync(workoutStore: WorkoutStore): WorkoutStore =
    workoutStore.copy(workouts = workoutStore.workouts.map { workout ->
        val components = workout.workoutComponents.map { component ->
            when (component) {
                is Exercise -> component.copy(
                    sets = ensureRestSeparatedBySets(component.sets),
                    requiredAccessoryEquipmentIds = component.requiredAccessoryEquipmentIds ?: emptyList(),
                )
                is Superset -> component.copy(
                    exercises = component.exercises.map { exercise ->
                        exercise.copy(
                            sets = ensureRestSeparatedBySets(exercise.sets),
                            requiredAccessoryEquipmentIds = exercise.requiredAccessoryEquipmentIds ?: emptyList(),
                        )
                    },
                )
                is Rest -> component
            }
        }
        workout.copy(workoutComponents = ensureRestSeparatedByExercises(components))
    })

internal data class ProfileSyncJob(
    val profileId: String,
    val profileName: String,
    val isFinalJob: Boolean,
)

/**
 * Builds the ordered job chain from the profiles that will actually transfer. [isFinalJob] is
 * derived from this filtered list, so completion is published exactly once, after the last real
 * transfer, and never for a profile that was skipped.
 *
 * Freezes the profile set at enqueue time. Each job carries its own pinned source profile id,
 * so scheduling never depends on (or changes) the phone's active profile. Duplicate ids in a
 * corrupt index are collapsed to one job.
 */
internal fun planProfileSyncJobs(profiles: List<UserProfile>): List<ProfileSyncJob> {
    val distinctProfiles = profiles.distinctBy { it.id }
    return distinctProfiles.mapIndexed { index, profile ->
        ProfileSyncJob(
            profileId = profile.id,
            profileName = profile.name,
            isFinalJob = index == distinctProfiles.lastIndex,
        )
    }
}

/**
 * Parent history ids that must accompany the synced store so the watch can resolve the next
 * prescription for each active recurring family. Only normally completed sessions inside
 * [allowedWorkouts] are considered; set-row eligibility is intentionally irrelevant here.
 */
internal fun requiredRecurringPrescriptionHistoryIds(
    allowedWorkouts: List<Workout>,
    histories: List<WorkoutHistory>,
): Set<UUID> {
    val completedHistories = histories.filter { it.isNormallyCompleted() }
    val activeFamilies = allowedWorkouts
        .filter { it.isActive && it.enabled && it.recurringSessionId != null }
        .groupBy { it.recurringSessionId }

    return activeFamilies.values.flatMap { family ->
        val familyGlobalIds = family.map { it.globalId }.toSet()
        val sessionId = family.first().recurringSessionId
        completedHistories
            .filter { history ->
                history.globalId in familyGlobalIds &&
                    (history.recurringSessionId == null || history.recurringSessionId == sessionId)
            }
            .sortedLatestFirst()
            .take(1)
            .map { it.id }
    }.toSet()
}
