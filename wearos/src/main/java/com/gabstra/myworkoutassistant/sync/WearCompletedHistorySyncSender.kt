package com.gabstra.myworkoutassistant.sync

import androidx.room.withTransaction
import android.content.Context
import android.util.Log
import com.gabstra.myworkoutassistant.MyApplication
import com.gabstra.myworkoutassistant.data.prepareWorkoutHistoryBatchSend
import com.gabstra.myworkoutassistant.data.sendWorkoutHistoryStore
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryStore
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.shared.findWorkoutForHistory
import com.google.android.gms.wearable.DataClient
import kotlinx.coroutines.sync.withLock
import java.util.UUID

internal data class WearCompletedHistorySyncResult(
    val attemptedHistoryIds: Set<UUID>,
    val failedHistoryIds: Set<UUID>,
    val sentBases: Map<UUID, List<String>?> = emptyMap()
) {
    fun acknowledge(context: Context) {
        (attemptedHistoryIds - failedHistoryIds).forEach { id ->
            PendingWorkoutHistorySyncTracker.acknowledge(context, id, sentBases[id])
        }
    }
}

internal object WearCompletedHistorySyncSender {
    private const val TAG = "WearCompletedHistorySyncSender"
    private const val LOG_TAG = "WorkoutSync"

    suspend fun send(
        context: Context,
        dataClient: DataClient,
        historyIds: Set<UUID>,
        reason: WearWorkoutHistorySyncReason,
        profileId: String,
        transactionRegistrar: ((transactionId: String, workoutHistoryId: UUID, bases: List<String>?) -> Unit)? = null
    ): WearCompletedHistorySyncResult {
        if (historyIds.isEmpty()) {
            return WearCompletedHistorySyncResult(emptySet(), emptySet())
        }

        val db = AppDatabase.getDatabase(context, profileId)
        val workoutHistoryDao = db.workoutHistoryDao()
        val setHistoryDao = db.setHistoryDao()
        val restHistoryDao = db.restHistoryDao()
        val workoutRecordDao = db.workoutRecordDao()
        val exerciseInfoDao = db.exerciseInfoDao()
        val exerciseSessionProgressionDao = db.exerciseSessionProgressionDao()
        val workoutStore = WorkoutStoreRepository(
            Profiles.directory(context, profileId),
            context.filesDir,
        ).getWorkoutStore()
        val completedById = workoutHistoryDao
            .getCompletedWorkoutHistoriesByIds(historyIds.toList())
            .associateBy { it.id }

        val sentBases = mutableMapOf<UUID, List<String>?>()
        val attemptedIds = linkedSetOf<UUID>()
        val failedIds = linkedSetOf<UUID>()

        if (completedById.isEmpty()) {
            return WearCompletedHistorySyncResult(
                attemptedHistoryIds = attemptedIds,
                failedHistoryIds = historyIds
            )
        }

        // A claimed history can disappear between the queue scan and this database read.
        // Never report an unattempted record as successfully delivered.
        failedIds.addAll(historyIds - completedById.keys)

        val batchPreflight = WorkoutHistoryTransferCoordinator.sendMutex.withLock {
            prepareWorkoutHistoryBatchSend(context, dataClient)
        }

        for (historyId in historyIds) {
            val workoutHistory = completedById[historyId] ?: continue
            attemptedIds += historyId
            try {
                val workout = workoutStore.findWorkoutForHistory(workoutHistory)
                if (workout == null) {
                    Log.w(TAG, "reason=${reason.wireValue} historyId=$historyId retained because workout was not found")
                    failedIds += historyId
                    continue
                }

                // Capture parent, children and correction ancestry from one revision.
                val payload = db.withTransaction {
                    val setHistories = setHistoryDao.getSetHistoriesByWorkoutHistoryId(historyId)
                    val exercises = workout.workoutComponents.flatMap { component ->
                        when (component) {
                            is com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise -> listOf(component)
                            is com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset -> component.exercises
                            else -> emptyList()
                        }
                    }
                    val exerciseInfos = if (exercises.isEmpty()) {
                        emptyList()
                    } else {
                        val exerciseInfosById = exerciseInfoDao
                            .getExerciseInfosByIds(exercises.map { it.id }.distinct())
                            .associateBy { it.id }
                        exercises.mapNotNull { exerciseInfosById[it.id] }
                    }
                    val workoutRecord = workoutRecordDao.getWorkoutRecordByWorkoutId(workout.id)
                    val exerciseSessionProgressions =
                        exerciseSessionProgressionDao.getByWorkoutHistoryId(historyId)
                    val correctionBaseDigests =
                        CompletionCorrectionLedger.baseDigests(context, historyId)
                    WorkoutHistoryStore(
                        WorkoutHistory = requireNotNull(workoutHistoryDao.getWorkoutHistoryById(historyId)),
                        SetHistories = setHistories,
                        ExerciseInfos = exerciseInfos,
                        WorkoutRecord = workoutRecord,
                        ExerciseSessionProgressions = exerciseSessionProgressions,
                        RestHistories = restHistoryDao.getByWorkoutHistoryIdOrdered(historyId),
                        correctionBaseDigests = correctionBaseDigests
                    )
                }
                sentBases[historyId] = payload.correctionBaseDigests
                val errorLogs = runCatching {
                    (context.applicationContext as? MyApplication)?.getErrorLogs() ?: emptyList()
                }.getOrElse {
                    Log.e(TAG, "reason=${reason.wireValue} historyId=$historyId failed to read error logs", it)
                    emptyList()
                }
                val transactionId = UUID.randomUUID().toString()
                transactionRegistrar?.invoke(transactionId, historyId, payload.correctionBaseDigests)

                Log.d(
                    LOG_TAG,
                    "SYNC_TRACE event=direct_send side=wear channel=history reason=${reason.wireValue} historyId=$historyId tx=$transactionId"
                )
                val success = sendWorkoutHistoryStore(
                    dataClient = dataClient,
                    profileId = profileId,
                    workoutHistoryStore = payload.copy(ErrorLogs = errorLogs),
                    context = context,
                    transactionId = transactionId,
                    batchPreflight = batchPreflight
                ).first

                if (!success) {
                    failedIds += historyId
                    Log.w(
                        LOG_TAG,
                        "SYNC_TRACE event=direct_send_failed side=wear channel=history reason=${reason.wireValue} historyId=$historyId tx=$transactionId"
                    )
                } else if (errorLogs.isNotEmpty()) {
                    runCatching {
                        (context.applicationContext as? MyApplication)?.clearErrorLogs()
                    }.onFailure {
                        Log.e(TAG, "reason=${reason.wireValue} historyId=$historyId failed to clear error logs", it)
                    }
                }
            } catch (exception: Exception) {
                failedIds += historyId
                Log.e(
                    TAG,
                    "reason=${reason.wireValue} historyId=$historyId failed during completed-history sync",
                    exception
                )
            }
        }

        return WearCompletedHistorySyncResult(
            attemptedHistoryIds = attemptedIds,
            failedHistoryIds = failedIds,
            sentBases = sentBases
        )
    }
}
