package com.gabstra.myworkoutassistant.sync

import android.content.Context
import android.util.Log
import androidx.work.BackoffPolicy
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkInfo
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSessionStatus
import com.google.android.gms.wearable.Wearable
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import java.util.UUID
import java.util.concurrent.TimeUnit

/**
 * Syncs captured sensor sessions and retries failed transfers. Eligible sessions are COMPLETED
 * sessions that are not yet marked as synced; the transfer itself is handled by
 * [SensorSessionSyncSender].
 *
 * A request with a session id transfers only that session. A request without one is a short
 * sweep that discovers pending sessions and schedules one uniquely named transfer per session.
 * Keeping transfers under per-session unique work means a retrying failed session cannot delay a
 * newly completed session, while [ExistingWorkPolicy.KEEP] still prevents duplicate chains for
 * the same session.
 */
class SensorSessionSyncWorker(
    appContext: Context,
    workerParams: WorkerParameters
) : CoroutineWorker(appContext, workerParams) {

    override suspend fun doWork(): Result {
        val rawSessionId = inputData.getString(INPUT_SESSION_ID)
        val profileId = inputData.getString(INPUT_PROFILE_ID)
        return runCatching {
            if (rawSessionId == null) {
                sweepPendingSessions(applicationContext)
            } else {
                val sessionId = runCatching { UUID.fromString(rawSessionId) }.getOrNull()
                if (sessionId == null) {
                    Log.w(TAG, "Ignoring sensor session sync request with invalid id: $rawSessionId")
                    return@runCatching Result.success()
                }
                sendQueuedSession(
                    context = applicationContext,
                    sessionId = sessionId,
                    profileId = profileId,
                )
            }
        }.getOrElse { throwable ->
            // A replaced sweep is intentionally cancelled; do not turn that into a retry.
            if (throwable is CancellationException) throw throwable
            Log.e(TAG, "Sensor session sync worker failed", throwable)
            Result.retry()
        }
    }

    private suspend fun sweepPendingSessions(context: Context): Result {
        // The session row is marked COMPLETED slightly before its chunks finish compressing;
        // give the capture pipeline a moment to settle before enumerating sessions.
        delay(COMPLETION_SETTLE_MS)

        val syncedIds = SensorSessionSyncedIdTracker.getSyncedIds(context)
        // Sessions can belong to a profile other than the active one after a switch.
        val profileBySessionId = buildMap {
            Profiles.profiles(context).forEach { profile ->
                AppDatabase.getDatabase(context, profile.id)
                    .motionCaptureSyncDao()
                    .getSessionsByStatus(MotionCaptureSessionStatus.COMPLETED.name)
                    .filterNot { it.id in syncedIds }
                    .filterNot { isCoolingDown(context, it.id) }
                    .forEach { put(it.id, profile.id) }
            }
        }

        if (profileBySessionId.isEmpty()) {
            Log.d(TAG, "SYNC_TRACE event=worker_noop side=wear channel=sensorSession reason=sweep")
            return Result.success()
        }

        Log.d(
            TAG,
            "SYNC_TRACE event=worker_sweep side=wear channel=sensorSession pending=${profileBySessionId.size}"
        )
        profileBySessionId.forEach { (sessionId, profileId) ->
            enqueueSession(context, sessionId, profileId)
        }
        return Result.success()
    }

    private suspend fun sendQueuedSession(
        context: Context,
        sessionId: UUID,
        profileId: String?
    ): Result {
        if (profileId == null) {
            Log.w(TAG, "Sensor session sync request for $sessionId has no profile; skipping")
            return Result.success()
        }
        if (sessionId in SensorSessionSyncedIdTracker.getSyncedIds(context)) {
            Log.d(TAG, "SYNC_TRACE event=worker_noop side=wear channel=sensorSession reason=already_synced sessionId=$sessionId")
            return Result.success()
        }

        if (isCoolingDown(context, sessionId)) {
            Log.d(TAG, "SYNC_TRACE event=worker_noop side=wear channel=sensorSession reason=rejected_cooldown sessionId=$sessionId")
            return Result.success()
        }

        val session = AppDatabase.getDatabase(context, profileId)
            .motionCaptureSessionDao()
            .getById(sessionId)
        if (session == null || session.status != MotionCaptureSessionStatus.COMPLETED.name) {
            Log.d(
                TAG,
                "SYNC_TRACE event=worker_noop side=wear channel=sensorSession " +
                    "reason=not_completed sessionId=$sessionId status=${session?.status}"
            )
            return Result.success()
        }

        Log.d(
            TAG,
            "SYNC_TRACE event=worker_send side=wear channel=sensorSession pending=1 sessionId=$sessionId"
        )
        // Per-session workers may overlap. Serialize the whole send so the synced-id
        // read-modify-write in the sender cannot race across sessions and lose an id.
        val result = transferLock.withLock {
            SensorSessionSyncSender.send(
                context = context,
                dataClient = Wearable.getDataClient(context),
                sessionIds = setOf(sessionId),
                profileId = profileId,
            )
        }
        if (result.rejectedSessionIds.isNotEmpty()) {
            // The phone refused it; a cooldown (not WorkManager backoff) governs the next attempt.
            return Result.success()
        }
        if (result.deferredSessionIds.isNotEmpty()) {
            // Phone unreachable: finish without retry so backoff is not spent while away. The
            // connect-triggered and periodic sweeps pick the session up when the phone returns.
            Log.d(TAG, "SYNC_TRACE event=worker_deferred side=wear channel=sensorSession sessionId=$sessionId")
            return Result.success()
        }
        return if (result.failedSessionIds.isEmpty()) {
            Result.success()
        } else {
            Log.w(TAG, "Sensor session sync failed for $sessionId; scheduling retry")
            Result.retry()
        }
    }

    companion object {
        private fun isCoolingDown(context: Context, sessionId: UUID): Boolean =
            SensorSessionRejectionPolicy.isCoolingDown(
                SensorSessionRejectionStore.get(context, sessionId),
                System.currentTimeMillis()
            )

        private const val TAG = "SensorSessionSyncWorker"
        private const val INPUT_SESSION_ID = "sessionId"
        private const val INPUT_PROFILE_ID = "profileId"
        private const val COMPLETION_SETTLE_MS = 10_000L
        private val transferLock = Mutex()

        /**
         * Schedules a short sweep. Replacing a sweep is safe because it only discovers work and
         * enqueues per-session transfers; it never owns an in-flight transfer itself.
         */
        fun enqueue(context: Context) {
            val spec = SensorSessionSyncWorkQueue.sweep()
            val request = OneTimeWorkRequestBuilder<SensorSessionSyncWorker>()
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS)
                .build()
            val workManager = WorkManager.getInstance(context.applicationContext)
            // Drop the pre-per-session APPEND_OR_REPLACE chain so its remaining delayed retries
            // cannot wake up later and duplicate this sweep. Transfers never use this legacy name
            // in this version, so no in-flight session transfer is cancelled.
            workManager.cancelUniqueWork(SensorSessionSyncWorkQueue.LEGACY_UNIQUE_WORK_NAME)
            workManager.enqueueUniqueWork(
                spec.uniqueName,
                spec.existingWorkPolicy,
                request
            )
        }

        /**
         * Safety net for a missed connect event: a sweep every few hours that resends sessions
         * not yet acknowledged by the phone. KEEP leaves an existing schedule untouched.
         */
        fun schedulePeriodicSweep(context: Context) {
            val request = PeriodicWorkRequestBuilder<SensorSessionSyncWorker>(
                SensorSessionSyncWorkQueue.PERIODIC_SWEEP_HOURS, TimeUnit.HOURS
            )
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS)
                .build()
            WorkManager.getInstance(context.applicationContext).enqueueUniquePeriodicWork(
                SensorSessionSyncWorkQueue.PERIODIC_SWEEP_UNIQUE_NAME,
                ExistingPeriodicWorkPolicy.KEEP,
                request
            )
        }

        private suspend fun enqueueSession(context: Context, sessionId: UUID, profileId: String) {
            val workManager = WorkManager.getInstance(context.applicationContext)
            // A failed transfer waits out an exponential backoff that grows to hours. A sweep runs
            // when the phone is known to be reachable, so a transfer that is only waiting (never
            // one in flight) is restarted now instead of being kept behind its backoff.
            val existing = withContext(Dispatchers.IO) {
                runCatching {
                    workManager.getWorkInfosForUniqueWork(
                        SensorSessionSyncWorkQueue.uniqueNameForSession(sessionId)
                    ).get()
                }.getOrDefault(emptyList())
            }
            val spec = SensorSessionSyncWorkQueue.forSession(
                sessionId,
                restartBackedOff = SensorSessionSyncWorkQueue.isWaitingInBackoff(
                    existing.map { it.state to it.runAttemptCount }
                ),
            )
            val request = OneTimeWorkRequestBuilder<SensorSessionSyncWorker>()
                .setInputData(
                    workDataOf(
                        INPUT_SESSION_ID to sessionId.toString(),
                        INPUT_PROFILE_ID to profileId,
                    )
                )
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS)
                .build()
            workManager.enqueueUniqueWork(spec.uniqueName, spec.existingWorkPolicy, request)
        }
    }
}

internal data class SensorSessionSyncWorkSpec(
    val uniqueName: String,
    val existingWorkPolicy: ExistingWorkPolicy
)

/**
 * WorkManager identity policy for sensor-session sync.
 *
 * Each session owns a stable unique name, so a retrying session can never be a predecessor of a
 * different session's work. [ExistingWorkPolicy.KEEP] collapses repeated discovery of the same
 * session into its existing chain instead of appending unbounded duplicate attempts. The sweep
 * itself uses a separate name and can be replaced because it performs no transfer.
 */
internal object SensorSessionSyncWorkQueue {
    const val LEGACY_UNIQUE_WORK_NAME = "wear_sensor_session_sync"
    const val PERIODIC_SWEEP_UNIQUE_NAME = "wear_sensor_session_sync_periodic"
    const val PERIODIC_SWEEP_HOURS = 3L
    private const val SWEEP_UNIQUE_WORK_NAME = "wear_sensor_session_sync_sweep"
    private const val SESSION_UNIQUE_WORK_NAME_PREFIX = "wear_sensor_session_sync_session_"

    fun sweep(): SensorSessionSyncWorkSpec = SensorSessionSyncWorkSpec(
        uniqueName = SWEEP_UNIQUE_WORK_NAME,
        existingWorkPolicy = ExistingWorkPolicy.REPLACE,
    )

    fun uniqueNameForSession(sessionId: UUID): String = SESSION_UNIQUE_WORK_NAME_PREFIX + sessionId

    /**
     * [restartBackedOff] replaces a transfer that is only waiting out a retry backoff; running
     * or first-attempt work is always kept so a live transfer is never cancelled.
     */
    fun forSession(sessionId: UUID, restartBackedOff: Boolean = false): SensorSessionSyncWorkSpec =
        SensorSessionSyncWorkSpec(
            uniqueName = uniqueNameForSession(sessionId),
            existingWorkPolicy = if (restartBackedOff) {
                ExistingWorkPolicy.REPLACE
            } else {
                ExistingWorkPolicy.KEEP
            },
        )

    /** True when work exists, is ENQUEUED after at least one failed attempt, and none runs. */
    fun isWaitingInBackoff(infos: List<Pair<WorkInfo.State, Int>>): Boolean =
        infos.none { it.first == WorkInfo.State.RUNNING } &&
            infos.any { it.first == WorkInfo.State.ENQUEUED && it.second > 0 }
}
