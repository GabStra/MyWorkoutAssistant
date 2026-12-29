package com.gabstra.myworkoutassistant.sync

import android.content.Context
import android.util.Log
import androidx.work.BackoffPolicy
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.gabstra.myworkoutassistant.data.sendWorkoutHistoryStore
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryStore
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.google.android.gms.wearable.Wearable
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.withTimeout
import androidx.room.withTransaction
import java.util.UUID
import java.util.concurrent.TimeUnit

/** Persistent, union-safe queue. Entries are independently keyed by profile and history UUID. */
object HistoricalHistoryRecoveryQueue {
    private const val PREFS = "historical_history_recovery_queue"
    private val lock = Any()

    fun enqueue(context: Context, profileId: String, ids: Collection<UUID>) {
        require(profileId.isNotBlank())
        val prefs = context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        synchronized(lock) {
            val editor = prefs.edit()
            ids.forEach { id ->
                editor.putString(entryKey(profileId, id), "$profileId|$id|${UUID.randomUUID()}")
            }
            check(editor.commit()) { "Failed to persist historical history recovery queue" }
        }
    }

    internal data class Entry(val profileId: String, val id: UUID, val token: String)

    internal fun pending(context: Context): List<Entry> = synchronized(lock) {
        context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .all.values.mapNotNull { encoded ->
                val value = encoded as? String ?: return@mapNotNull null
                val parts = value.split('|')
                if (parts.size != 3 || parts[0].isBlank()) return@mapNotNull null
                runCatching { Entry(parts[0], UUID.fromString(parts[1]), parts[2]) }.getOrNull()
            }
    }

    /** Do not erase a newer enqueue for the same profile/session. */
    internal fun dequeueIfUnchanged(context: Context, entry: Entry) = synchronized(lock) {
        val prefs = context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val key = entryKey(entry.profileId, entry.id)
        val expected = "${entry.profileId}|${entry.id}|${entry.token}"
        if (prefs.getString(key, null) == expected) check(prefs.edit().remove(key).commit())
    }

    fun removeDeleted(context: Context, profileId: String, ids: Collection<UUID>) = synchronized(lock) {
        val prefs = context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val editor = prefs.edit()
        ids.forEach { editor.remove(entryKey(profileId, it)) }
        check(editor.commit()) { "Failed to remove deleted historical recovery entries" }
    }

    internal fun entryKey(profileId: String, id: UUID) =
        "history_${UUID.nameUUIDFromBytes("$profileId|$id".toByteArray()).toString().replace("-", "")}"
}

class HistoricalHistoryRecoveryWorker(
    appContext: Context,
    params: WorkerParameters
) : CoroutineWorker(appContext, params) {
    override suspend fun doWork(): Result = try {
        withTimeout(MAX_RUN_MS) {
            var failed = false
            for (entry in HistoricalHistoryRecoveryQueue.pending(applicationContext)) {
                val profileId = entry.profileId
                val historyId = entry.id
                try {
                    if (Profiles.profiles(applicationContext).none { it.id == profileId }) {
                        failed = true
                        continue
                    }
                    val db = AppDatabase.getDatabase(applicationContext, profileId)
                    suspend fun loadPayload(): WorkoutHistoryStore? = db.withTransaction {
                        val current = db.workoutHistoryDao().getWorkoutHistoryById(historyId)
                            ?.takeIf { it.isDone } ?: return@withTransaction null
                        val fence = db.workoutHistoryDao().getIncomingSyncFence()
                        WorkoutHistoryStore(
                            WorkoutHistory = current,
                            recoveryGeneration = fence?.generation ?: 0L,
                            recoverySender = fence?.sender,
                            correctionBaseDigests = CompletionCorrectionLedger.baseDigests(applicationContext, historyId),
                            SetHistories = db.setHistoryDao().getSetHistoriesByWorkoutHistoryId(historyId).sortedBy { it.id.toString() },
                            ExerciseInfos = emptyList(),
                            WorkoutRecord = null,
                            ExerciseSessionProgressions = db.exerciseSessionProgressionDao().getByWorkoutHistoryId(historyId).sortedBy { it.id.toString() },
                            ErrorLogs = emptyList(),
                            RestHistories = db.restHistoryDao().getByWorkoutHistoryIdOrdered(historyId).sortedBy { it.id.toString() },
                        )
                    }
                    val payload = loadPayload() ?: run { failed = true; continue }
                    val sent = sendWorkoutHistoryStore(
                        dataClient = Wearable.getDataClient(applicationContext),
                        workoutHistoryStore = payload,
                        context = applicationContext,
                        transactionId = UUID.randomUUID().toString(),
                        profileId = profileId,
                        reconciliationOnly = true
                    ).first
                    if (!sent) {
                        failed = true
                        continue
                    }
                    db.withTransaction {
                        if (loadPayload() != payload) failed = true
                        else HistoricalHistoryRecoveryQueue.dequeueIfUnchanged(applicationContext, entry)
                    }
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (error: Exception) {
                    Log.w("HistoryRecovery", "Recovery remains queued for profile=$profileId history=$historyId", error)
                    failed = true
                }
            }
            if (failed) Result.retry() else Result.success()
        }
    } catch (_: kotlinx.coroutines.TimeoutCancellationException) {
        Result.retry()
    }

    companion object {
        private const val MAX_RUN_MS = 5 * 60 * 1000L
        private const val UNIQUE_WORK_NAME = "historical_history_recovery"

        fun enqueue(context: Context) {
            val request = OneTimeWorkRequestBuilder<HistoricalHistoryRecoveryWorker>()
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 10, TimeUnit.SECONDS)
                .build()
            WorkManager.getInstance(context.applicationContext).enqueueUniqueWork(
                UNIQUE_WORK_NAME, ExistingWorkPolicy.APPEND_OR_REPLACE, request
            )
        }
    }
}
