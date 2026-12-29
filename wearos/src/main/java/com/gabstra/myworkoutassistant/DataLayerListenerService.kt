package com.gabstra.myworkoutassistant

import com.gabstra.myworkoutassistant.shared.sync.SyncProof
import com.gabstra.myworkoutassistant.sync.WearVerification
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.util.Log
import androidx.core.content.edit
import com.gabstra.myworkoutassistant.data.combineChunks
import com.gabstra.myworkoutassistant.data.SyncAckHoldGate
import com.gabstra.myworkoutassistant.data.cancelSyncInProgressNotification
import com.gabstra.myworkoutassistant.data.showSyncCompleteNotification
import com.gabstra.myworkoutassistant.data.showSyncInProgressNotification
import com.gabstra.myworkoutassistant.llm.PhoneLlmOperationResultRegistry
import com.gabstra.myworkoutassistant.scheduling.WorkoutAlarmScheduler
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.RestHistoryDao
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryDao
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryDeletion
import com.gabstra.myworkoutassistant.shared.WorkoutRecordDao
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.CompletionSyncMutex
import com.gabstra.myworkoutassistant.shared.IncomingSyncFence
import com.gabstra.myworkoutassistant.shared.RetiredSyncSender
import com.gabstra.myworkoutassistant.shared.reconcileIncomingCompletionSync
import com.gabstra.myworkoutassistant.shared.sync.SharedStoreTransfer
import com.gabstra.myworkoutassistant.shared.sync.ValidatedStoreReference
import com.gabstra.myworkoutassistant.shared.sync.IncrementalTransfer
import com.gabstra.myworkoutassistant.shared.sync.SectionReferences
import com.gabstra.myworkoutassistant.sync.applySchedules
import com.gabstra.myworkoutassistant.sync.rowChanges
import com.gabstra.myworkoutassistant.shared.sync.ProfileInventoryBatch
import com.gabstra.myworkoutassistant.shared.sync.DeltaReplay
import kotlinx.coroutines.sync.withLock
import com.gabstra.myworkoutassistant.shared.datalayer.DataLayerPaths
import com.gabstra.myworkoutassistant.shared.datalayer.PROFILE_ID_KEY
import com.gabstra.myworkoutassistant.shared.datalayer.PROFILE_INDEX_JSON_KEY
import com.gabstra.myworkoutassistant.shared.datalayer.PROFILE_NAME_KEY
import com.gabstra.myworkoutassistant.shared.datalayer.SYNC_PROFILE_POSITION_KEY
import com.gabstra.myworkoutassistant.shared.datalayer.syncProfileLabel
import com.gabstra.myworkoutassistant.shared.datalayer.PAYLOAD_DIGEST_KEY
import com.gabstra.myworkoutassistant.shared.datalayer.WATCH_INSTALL_ID_KEY
import com.gabstra.myworkoutassistant.shared.datalayer.WatchInstallIdentity
import com.gabstra.myworkoutassistant.shared.datalayer.SYNC_GENERATION_KEY
import com.gabstra.myworkoutassistant.shared.datalayer.SYNC_OUTCOME_APPLIED
import com.gabstra.myworkoutassistant.shared.datalayer.SYNC_OUTCOME_PARTIAL
import com.gabstra.myworkoutassistant.shared.datalayer.SYNC_OUTCOME_KEY
import com.gabstra.myworkoutassistant.shared.datalayer.SYNC_SENDER_ID_KEY
import com.gabstra.myworkoutassistant.shared.datalayer.SyncPhase
import com.gabstra.myworkoutassistant.shared.datalayer.transferPercent
import com.gabstra.myworkoutassistant.shared.datalayer.SyncProgressUpdate
import com.gabstra.myworkoutassistant.shared.datalayer.AcknowledgedProgressSession
import com.gabstra.myworkoutassistant.shared.datalayer.WorkoutSessionCommand
import com.gabstra.myworkoutassistant.shared.datalayer.WorkoutSessionCommandKeys
import com.gabstra.myworkoutassistant.shared.datalayer.WorkoutSessionCommandType
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.shared.decompressToString
import com.gabstra.myworkoutassistant.shared.llm.DEFAULT_PHONE_LLM_OPERATION
import com.gabstra.myworkoutassistant.shared.llm.PhoneLlmDataMapKeys
import com.gabstra.myworkoutassistant.shared.llm.PhoneLlmOperationResult
import com.gabstra.myworkoutassistant.composables.MovementPreparationQueue
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementRef
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementStorage
import com.gabstra.myworkoutassistant.shared.motion.restoreExerciseMovementBackups
import com.gabstra.myworkoutassistant.shared.motion.requireExerciseMovementPayloads
import com.gabstra.myworkoutassistant.shared.normalizedWorkoutHistories
import com.gabstra.myworkoutassistant.shared.workout.model.mergeWorkoutRecordsForBackup
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import com.gabstra.myworkoutassistant.sync.mergeIncomingWorkoutHistory
import com.gabstra.myworkoutassistant.sync.phoneHistoryWasNotFullyApplied
import com.gabstra.myworkoutassistant.sync.HistoricalHistoryRecoveryQueue
import com.gabstra.myworkoutassistant.sync.HistoricalHistoryRecoveryWorker
import com.gabstra.myworkoutassistant.sync.PendingWorkoutHistorySyncTracker
import com.gabstra.myworkoutassistant.shared.sync.HistorySyncSnapshot
import com.gabstra.myworkoutassistant.shared.sync.HistoryInventorySnapshot
import com.gabstra.myworkoutassistant.sync.BackupFollowUpTransactionRegistry
import com.gabstra.myworkoutassistant.sync.SyncRequestStartDeadline
import com.gabstra.myworkoutassistant.sync.WearBackupSyncEventPolicy
import com.gabstra.myworkoutassistant.sync.publishProfileBinding
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.DataEventBuffer
import com.google.android.gms.wearable.DataMap
import com.google.android.gms.wearable.DataMapItem
import com.google.android.gms.wearable.MessageEvent
import com.gabstra.myworkoutassistant.sync.SensorSessionSyncWorker
import com.google.android.gms.wearable.CapabilityInfo
import com.google.android.gms.wearable.PutDataMapRequest
import com.google.android.gms.wearable.Wearable
import com.google.android.gms.wearable.WearableListenerService
import com.google.android.gms.wearable.NodeClient
import com.google.gson.Gson
import com.google.gson.reflect.TypeToken
import kotlin.coroutines.EmptyCoroutineContext
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.delay
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.coroutines.withContext
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.TimeUnit
import java.util.UUID
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.ProcessLifecycleOwner
import androidx.room.withTransaction
import kotlin.io.encoding.Base64
import kotlin.io.encoding.ExperimentalEncodingApi

private data class ExerciseMovementInboundTransfer(
    var movementRef: ExerciseMovementRef,
    var expectedChunks: Int,
    val chunks: MutableMap<Int, ByteArray> = mutableMapOf(),
)

/**
 * Process-scoped owner of the live backup-processing session.
 *
 * A [WearableListenerService] instance can be stopped and re-bound in the same process
 * (for example WorkManager's RescheduleReceiver toggling on a PACKAGE_CHANGED broadcast)
 * while the phone is still streaming a backup. The processing coroutine and the deferreds
 * that await per-phase phone acknowledgements must therefore outlive any single service
 * instance. Cancelling them from [DataLayerListenerService.onDestroy] aborted a live sync
 * and emitted a spurious SYNC_ERROR, so they are owned here and are cancelled only by
 * explicit sync cleanup or by process death.
 */
internal object DataLayerSyncSession {
    val scope = CoroutineScope(
        SupervisorJob() + Dispatchers.IO + CoroutineExceptionHandler { _, throwable ->
            Log.e("DataLayerSync", "Uncaught exception in backup processing session", throwable)
        }
    )

    @Volatile
    var backupProcessingJob: Job? = null

    private val pendingSyncPhaseAcks = ConcurrentHashMap<String, CompletableDeferred<Unit>>()

    /**
     * Publishes [phase] and waits up to [timeoutMillis] for the phone to acknowledge it.
     * Runs on the process-scoped session so a service re-bind cannot cancel the wait.
     */
    suspend fun publishAndAwaitAck(
        transactionId: String,
        phase: SyncPhase,
        timeoutMillis: Long,
        publish: suspend () -> Unit,
    ): Boolean {
        val key = ackKey(transactionId, phase)
        val acknowledgment = CompletableDeferred<Unit>()
        pendingSyncPhaseAcks.put(key, acknowledgment)?.cancel()
        return try {
            publish()
            val acknowledged = withTimeoutOrNull(timeoutMillis) {
                acknowledgment.await()
                true
            } ?: false
            if (!acknowledged) {
                Log.w(
                    "DataLayerSync",
                    "Phone did not acknowledge displayed phase=$phase transaction=$transactionId"
                )
            }
            acknowledged
        } finally {
            pendingSyncPhaseAcks.remove(key, acknowledgment)
        }
    }

    /**
     * Completes a pending phase acknowledgement. Reachable from whichever service
     * instance is currently bound, including the replacement in a re-bind, so the
     * acknowledgement reaches the wait started by the previous instance.
     */
    fun acknowledge(transactionId: String, phase: SyncPhase) {
        pendingSyncPhaseAcks.remove(ackKey(transactionId, phase))?.complete(Unit)
    }

    private fun ackKey(transactionId: String, phase: SyncPhase) = "$transactionId:${phase.name}"
}

class DataLayerListenerService : WearableListenerService() {
    private val dataClient by lazy { Wearable.getDataClient(this) }
    private val nodeClient by lazy { Wearable.getNodeClient(this) }
    @Volatile
    private var localNodeId: String? = null
    // Resolved per use: a profile switch must not leave the service on the old profile's data.
    private val workoutStoreRepository get() = WorkoutStoreRepository.forActiveProfile(this)

    private val appCeh get() = (application as? MyApplication)?.coroutineExceptionHandler ?: EmptyCoroutineContext

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO + appCeh)
    private val sharedPreferences by lazy {
        getSharedPreferences(
            "backup_state",
            Context.MODE_PRIVATE
        )
    }
    private val gson = Gson()
    private val exerciseMovementTransferLock = Any()
    private val exerciseMovementTransfers = mutableMapOf<String, ExerciseMovementInboundTransfer>()

    private val backupChunkStateLock = Any()
    private var backupChunkStateTransactionId: String? = null
    private var backupChunkStateLoaded = false
    private val receivedBackupChunkIndices = mutableSetOf<Int>()
    private val unscopedBackupChunks = mutableMapOf<Int, ByteArray>()
    @Volatile
    private var legacyBackupChunkMigrationDone = false

    private fun backupChunkKey(transactionId: String, index: Int) =
        "backup_chunk_${transactionId}_$index"

    private fun receivedChunkIndicesKey(transactionId: String) =
        "backup_chunk_indices_$transactionId"

    /**
     * One-time, defensive migration of the legacy combined `backup_chunks` JSON blob.
     * Chunks belonging to a still-active transaction are rewritten under their
     * per-chunk keys; anything else is discarded so old data cannot grow forever.
     */
    @OptIn(ExperimentalEncodingApi::class)
    private fun migrateLegacyBackupChunkStorageIfNeeded() {
        if (legacyBackupChunkMigrationDone) return
        synchronized(backupChunkStateLock) {
            if (legacyBackupChunkMigrationDone) return
            legacyBackupChunkMigrationDone = true
            val legacyJson = sharedPreferences.getString(LEGACY_BACKUP_CHUNKS_KEY, null)
            val activeTransactionId = currentTransactionId
            if (!legacyJson.isNullOrEmpty() && hasStartedSync && activeTransactionId != null) {
                try {
                    val typeToken = object : TypeToken<Map<String, String>>() {}.type
                    val base64Map: Map<String, String> = gson.fromJson(legacyJson, typeToken)
                    val editor = sharedPreferences.edit()
                    val indices = mutableSetOf<Int>()
                    base64Map.forEach { (indexStr, base64String) ->
                        try {
                            val index = indexStr.toInt()
                            editor.putString(
                                backupChunkKey(activeTransactionId, index),
                                Base64.encode(Base64.decode(base64String)),
                            )
                            indices.add(index)
                        } catch (e: Exception) {
                            Log.e(
                                "DataLayerListenerService",
                                "Failed to migrate chunk at index $indexStr: ${e.message}"
                            )
                        }
                    }
                    if (indices.isNotEmpty()) {
                        editor.putStringSet(
                            receivedChunkIndicesKey(activeTransactionId),
                            indices.map { it.toString() }.toSet(),
                        )
                    }
                    editor.apply()
                    Log.d(
                        "DataLayerListenerService",
                        "Migrated ${indices.size} legacy backup chunks for transaction $activeTransactionId"
                    )
                } catch (e: Exception) {
                    Log.e(
                        "DataLayerListenerService",
                        "Failed to migrate legacy backup chunks: ${e.message}",
                        e
                    )
                }
            }
            removeLegacyBackupChunkKeys()
        }
    }

    /** Hydrates the in-memory received-index cache for [transactionId] once per transaction. */
    private fun ensureBackupChunkStateLoaded(transactionId: String?) {
        migrateLegacyBackupChunkStorageIfNeeded()
        synchronized(backupChunkStateLock) {
            if (backupChunkStateLoaded && backupChunkStateTransactionId == transactionId) return
            backupChunkStateTransactionId = transactionId
            backupChunkStateLoaded = true
            receivedBackupChunkIndices.clear()
            unscopedBackupChunks.clear()
            if (transactionId == null) return
            sharedPreferences.getStringSet(receivedChunkIndicesKey(transactionId), null)
                ?.forEach { indexStr ->
                    indexStr.toIntOrNull()?.let(receivedBackupChunkIndices::add)
                }
        }
    }

    /**
     * Drops in-memory and persisted chunk state for the transaction being reset.
     * Persisted keys are deleted so a superseded/failed/expired transaction cannot
     * leave stale chunks behind.
     */
    private fun clearBackupChunkState() {
        val previousTransactionId: String?
        val activeTransactionId = currentTransactionId
        synchronized(backupChunkStateLock) {
            previousTransactionId = backupChunkStateTransactionId
            backupChunkStateTransactionId = null
            backupChunkStateLoaded = true
            receivedBackupChunkIndices.clear()
            unscopedBackupChunks.clear()
        }
        deletePersistedBackupChunks(previousTransactionId)
        if (activeTransactionId != previousTransactionId) {
            deletePersistedBackupChunks(activeTransactionId)
        }
        removeLegacyBackupChunkKeys()
        clearSyncProgressState(previousTransactionId)
        clearSyncProgressState(activeTransactionId)
    }

    /** Starts fresh chunk state for a new transaction, dropping any stale keys for it. */
    private fun resetBackupChunkState(transactionId: String?) {
        val activeTransactionId = currentTransactionId
        val previousTransactionId: String?
        synchronized(backupChunkStateLock) {
            previousTransactionId = backupChunkStateTransactionId
            backupChunkStateTransactionId = transactionId
            backupChunkStateLoaded = true
            receivedBackupChunkIndices.clear()
            unscopedBackupChunks.clear()
        }
        if (previousTransactionId != transactionId) {
            deletePersistedBackupChunks(previousTransactionId)
        }
        if (activeTransactionId != previousTransactionId &&
            activeTransactionId != transactionId
        ) {
            deletePersistedBackupChunks(activeTransactionId)
            clearSyncProgressState(activeTransactionId)
        }
        deletePersistedBackupChunks(transactionId)
        removeLegacyBackupChunkKeys()
        clearSyncProgressState(previousTransactionId)
        clearSyncProgressState(transactionId)
    }

    private fun removeLegacyBackupChunkKeys() {
        sharedPreferences.edit {
            remove(LEGACY_BACKUP_CHUNKS_KEY)
            remove(LEGACY_RECEIVED_CHUNK_INDICES_KEY)
        }
    }

    private fun deletePersistedBackupChunks(transactionId: String?) {
        if (transactionId == null) return
        synchronized(backupChunkStateLock) {
            val indices = mutableSetOf<Int>()
            if (backupChunkStateTransactionId == transactionId) {
                indices.addAll(receivedBackupChunkIndices)
            }
            sharedPreferences.getStringSet(receivedChunkIndicesKey(transactionId), null)
                ?.forEach { indexStr -> indexStr.toIntOrNull()?.let(indices::add) }
            val editor = sharedPreferences.edit()
            editor.remove(receivedChunkIndicesKey(transactionId))
            indices.forEach { index -> editor.remove(backupChunkKey(transactionId, index)) }
            editor.apply()
        }
    }

    /** Persists one chunk under its own key and updates the cached/persisted index set. */
    @OptIn(ExperimentalEncodingApi::class)
    private fun storeReceivedBackupChunk(
        transactionId: String?,
        chunkIndex: Int,
        chunk: ByteArray,
    ) {
        val effectiveTransactionId = transactionId ?: currentTransactionId
        ensureBackupChunkStateLoaded(effectiveTransactionId)
        synchronized(backupChunkStateLock) {
            if (effectiveTransactionId == null) {
                // Invalid/unscoped chunk: keep it in memory only; there is no transaction to recover.
                unscopedBackupChunks[chunkIndex] = chunk
                receivedBackupChunkIndices.add(chunkIndex)
                return
            }
            val indexAdded = receivedBackupChunkIndices.add(chunkIndex)
            sharedPreferences.edit {
                putString(
                    backupChunkKey(effectiveTransactionId, chunkIndex),
                    Base64.encode(chunk),
                )
                if (indexAdded) {
                    putStringSet(
                        receivedChunkIndicesKey(effectiveTransactionId),
                        receivedBackupChunkIndices.map { it.toString() }.toSet(),
                    )
                }
            }
        }
    }

    private fun nextBackupChunkIndex(transactionId: String?): Int {
        val effectiveTransactionId = transactionId ?: currentTransactionId
        ensureBackupChunkStateLoaded(effectiveTransactionId)
        synchronized(backupChunkStateLock) {
            return (receivedBackupChunkIndices.maxOrNull() ?: -1) + 1
        }
    }

    /** Reads each chunk key exactly once for final validation/combination. */
    @OptIn(ExperimentalEncodingApi::class)
    private fun snapshotBackupChunks(transactionId: String?): Map<Int, ByteArray> {
        val effectiveTransactionId = transactionId ?: currentTransactionId
        ensureBackupChunkStateLoaded(effectiveTransactionId)
        synchronized(backupChunkStateLock) {
            if (effectiveTransactionId == null) {
                return unscopedBackupChunks.toMap()
            }
            val snapshot = mutableMapOf<Int, ByteArray>()
            receivedBackupChunkIndices.forEach { index ->
                val encoded = sharedPreferences.getString(
                    backupChunkKey(effectiveTransactionId, index),
                    null,
                )
                if (encoded == null) {
                    Log.e(
                        "DataLayerListenerService",
                        "Missing persisted backup chunk $index for transaction $effectiveTransactionId"
                    )
                    return@forEach
                }
                runCatching { Base64.decode(encoded) }
                    .onSuccess { snapshot[index] = it }
                    .onFailure { e ->
                        Log.e(
                            "DataLayerListenerService",
                            "Failed to decode chunk $index for transaction $effectiveTransactionId: ${e.message}",
                            e
                        )
                    }
            }
            return snapshot
        }
    }

    private fun snapshotReceivedBackupChunkIndices(transactionId: String?): Set<Int> {
        val effectiveTransactionId = transactionId ?: currentTransactionId
        ensureBackupChunkStateLoaded(effectiveTransactionId)
        synchronized(backupChunkStateLock) {
            return receivedBackupChunkIndices.toSet()
        }
    }

    private fun receivedBackupChunkCount(transactionId: String?): Int {
        val effectiveTransactionId = transactionId ?: currentTransactionId
        ensureBackupChunkStateLoaded(effectiveTransactionId)
        synchronized(backupChunkStateLock) {
            return receivedBackupChunkIndices.size
        }
    }

    private var expectedChunks: Int
        get() = sharedPreferences.getInt("expectedChunks", 0)
        set(value) {
            sharedPreferences.edit() { putInt("expectedChunks", value) }
        }

    private var ignoreUntilStartOrEnd: Boolean
        get() = sharedPreferences.getBoolean("ignoreUntilStartOrEnd", false)
        set(value) {
            sharedPreferences.edit() { putBoolean("ignoreUntilStartOrEnd", value) }
        }

    private var hasStartedSync: Boolean
        get() = sharedPreferences.getBoolean("hasStartedSync", false)
        set(value) {
            sharedPreferences.edit() { putBoolean("hasStartedSync", value) }
        }

    private var currentTransactionId: String?
        get() = sharedPreferences.getString("currentTransactionId", null)
        set(value) {
            if (value == null) {
                sharedPreferences.edit() { remove("currentTransactionId") }
            } else {
                sharedPreferences.edit() { putString("currentTransactionId", value) }
            }
        }

    private val completedTransactionIdsLock = Any()
    private var completedTransactionIdsCache: LinkedHashSet<String>? = null

    private fun loadCompletedTransactionIds(): MutableList<String> {
        val json = sharedPreferences.getString(PREFS_COMPLETED_ORDERED, null)
        if (!json.isNullOrEmpty()) {
            return try {
                val typeToken = object : TypeToken<MutableList<String>>() {}.type
                gson.fromJson<MutableList<String>>(json, typeToken) ?: mutableListOf()
            } catch (e: Exception) {
                Log.e("DataLayerListenerService", "Failed to parse completedTransactionIds list", e)
                mutableListOf()
            }
        }
        val legacy = sharedPreferences.getStringSet("completedTransactionIds", emptySet()) ?: emptySet()
        return legacy.toList().takeLast(MAX_COMPLETED_TRANSACTION_IDS).toMutableList()
    }

    /** Caller must hold [completedTransactionIdsLock]. */
    private fun completedTransactionIds(): LinkedHashSet<String> {
        completedTransactionIdsCache?.let { return it }
        return LinkedHashSet(loadCompletedTransactionIds()).also {
            completedTransactionIdsCache = it
        }
    }

    private fun saveCompletedTransactionIds(ids: Collection<String>) {
        val trimmed =
            if (ids.size > MAX_COMPLETED_TRANSACTION_IDS) {
                ids.toList().takeLast(MAX_COMPLETED_TRANSACTION_IDS)
            } else {
                ids.toList()
            }
        sharedPreferences.edit {
            putString(PREFS_COMPLETED_ORDERED, gson.toJson(trimmed))
            remove("completedTransactionIds")
        }
    }

    private fun completedTransactionIdsContains(transactionId: String): Boolean =
        synchronized(completedTransactionIdsLock) {
            transactionId in completedTransactionIds()
        }

    private lateinit var context: WearableListenerService

    override fun onCreate() {
        super.onCreate()
        // Deadlines scheduled by a previous instance must reach this one: a re-bind replaces
        // the instance while its pending timeout can still be in the queue.
        activeService = this
        initializeStartDeadline(applicationContext)
        // Foreground before any onDataChanged: otherwise GMS can tear down the service before
        // SYNC_REQUEST / chunks are delivered (see WearableService "disconnected before delivering").
        DataLayerSyncForegroundHelper.startFromServiceCreated(this)
        context = this
        scope.launch {
            resolveLocalNodeIdInBackground()
        }
        scope.launch {
            publishWatchIdentity()
        }

        // Detect service restart and handle incomplete syncs. A re-bind within the
        // same process is not a restart: the sync state is not stale and transfer
        // or processing may be mid-flight, so auto-heal must not fire.
        if (serviceCreatedInThisProcess) {
            Log.d(
                "DataLayerSync",
                "Service re-bound within the same process; skipping restart auto-heal."
            )
        } else {
            serviceCreatedInThisProcess = true
            detectAndHandleServiceRestart()
        }
        reconcileBackupSyncStateIfNeeded()
    }
    
    /**
     * Publishes this install's persisted identity so the phone can bind per-profile confirmations
     * to the actual receiving watch. Republished on every service start because a reinstall/reset
     * changes the id, which must invalidate the phone's old confirmations for this node.
     */
    private suspend fun publishWatchIdentity() {
        try {
            val installId = WatchInstallIdentity.get(this)
            val request = PutDataMapRequest.create(DataLayerPaths.WATCH_IDENTITY_PATH).apply {
                dataMap.putString(WATCH_INSTALL_ID_KEY, installId)
                dataMap.putString("timestamp", System.currentTimeMillis().toString())
            }.asPutDataRequest().setUrgent()
            Tasks.await(dataClient.putDataItem(request))
            Log.d("DataLayerSync", "Published watch install identity")
        } catch (exception: Exception) {
            Log.w("DataLayerSync", "Failed to publish watch install identity", exception)
        }
    }

    /**
     * Detects if the service was restarted during an active sync and handles incomplete syncs.
     * Attempts auto-healing by sending missing chunks error to phone for retry.
     */
    private fun detectAndHandleServiceRestart() {
        val lastServiceStartTime = sharedPreferences.getLong("last_service_start_time", 0L)
        val currentTime = System.currentTimeMillis()
        val serviceRestartThreshold = 5000L // 5 seconds - if last start was more than 5 seconds ago, likely a restart
        
        // Check if there's an incomplete sync
        val hasIncompleteSync = hasStartedSync && currentTransactionId != null

        if (hasIncompleteSync && currentTransactionId == activeProcessingTransactionId) {
            // The service was re-bound while backup processing from this process is
            // still running; the persisted state only looks stale. Do not heal.
            Log.i(
                "DataLayerSync",
                "Service re-bound during active sync; processing still running for transaction: $currentTransactionId. Skipping auto-heal."
            )
        } else if (hasIncompleteSync && (currentTime - lastServiceStartTime > serviceRestartThreshold)) {
            val transactionId = currentTransactionId
            Log.w(
                "DataLayerSync",
                "Detected service restart during active sync. Transaction: $transactionId. Attempting auto-heal."
            )
            
            // Attempt auto-healing by sending missing chunks error to phone
            scope.launch(Dispatchers.IO) {
                try {
                    // Check connection before attempting recovery
                    val isConnected = checkConnectionDuringSync(transactionId)
                    if (!isConnected) {
                        Log.w(
                            "DataLayerSync",
                            "Connection lost during service restart recovery for transaction: $transactionId. Cleaning up."
                        )
                        // Connection lost - clean up immediately
                        cleanupIncompleteSyncState()
                        return@launch
                    }
                    
                    // Calculate missing chunks
                    val receivedIndices = snapshotReceivedBackupChunkIndices(transactionId)
                    val missingIndices = (0 until expectedChunks).filter { it !in receivedIndices }
                    
                    if (missingIndices.isEmpty() && receivedIndices.size == expectedChunks) {
                        // All chunks received but processing may have failed - different error
                        Log.w(
                            "DataLayerSync",
                            "All chunks received but sync incomplete for transaction: $transactionId. May have failed during processing."
                        )
                        // Send generic error to trigger phone retry
                        sendSyncErrorForRecovery(
                            transactionId ?: return@launch,
                            "SYNC_INCOMPLETE: All chunks received but sync did not complete. Transaction: $transactionId"
                        )
                    } else if (missingIndices.isNotEmpty()) {
                        // Missing chunks - send error to trigger phone retry
                        Log.d(
                            "DataLayerSync",
                            "Attempting auto-heal for transaction: $transactionId. Missing ${missingIndices.size} chunks: $missingIndices"
                        )
                        sendMissingChunksError(
                            transactionId ?: return@launch,
                            missingIndices,
                            expectedChunks,
                            receivedIndices.size,
                        )
                        postRetryTimeout(maxOf(expectedChunks, 1))
                    } else {
                        // No chunks received yet - request full retry
                        Log.d(
                            "DataLayerSync",
                            "No chunks received yet for transaction: $transactionId. Requesting full retry."
                        )
                        sendSyncErrorForRecovery(
                            transactionId ?: return@launch,
                            "MISSING_CHUNKS: Expected $expectedChunks chunks, received 0. Missing indices: ${(0 until expectedChunks).toList()}"
                        )
                        postRetryTimeout(maxOf(expectedChunks, 1))
                    }
                    
                    // Keep state to allow phone retry - don't clean up yet
                    // State will be cleaned up when:
                    // 1. Phone retries successfully (normal completion)
                    // 2. New sync starts with different transaction ID (handled in onDataChanged)
                    // 3. Connection is lost (handled above)
                } catch (e: Exception) {
                    Log.e(
                        "DataLayerSync",
                        "Error during auto-heal recovery for transaction: $transactionId",
                        e
                    )
                    // If recovery attempt fails, clean up
                    cleanupIncompleteSyncState()
                }
            }
        }
        
        // Update last service start time
        sharedPreferences.edit {
            putLong("last_service_start_time", currentTime)
        }
    }
    
    /**
     * Cleans up incomplete sync state and notifies UI.
     * This clears sync state when sync fails or times out.
     */
    private fun cleanupIncompleteSyncState() {
        acknowledgedProgressSession.clear(currentTransactionId)
        syncRequestStartDeadline.cancel()
        DataLayerSyncSession.backupProcessingJob?.cancel()
        DataLayerSyncSession.backupProcessingJob = null
        removeTimeout()
        removeRetryTimeout()
        clearSyncInProgressNotification()
        clearBackupChunkState()
        expectedChunks = 0
        hasStartedSync = false
        ignoreUntilStartOrEnd = false
        currentTransactionId?.let(followUpTransactions::forget)
        acknowledgedProgressSession.clear(currentTransactionId)
        currentTransactionId = null
        
        // Notify UI that sync was interrupted - this will reset sync state in AppViewModel
        val intent = Intent(INTENT_ID).apply {
            putExtra(APP_BACKUP_FAILED, APP_BACKUP_FAILED)
            setPackage(packageName)
        }
        sendBroadcast(intent)
        Log.d("DataLayerSync", "Cleaned up incomplete sync state and notified UI")
    }

    private fun cancelBackupTransaction(transactionId: String) {
        val pendingRequestCancellation = syncRequestStartDeadline.cancel(transactionId)
        val activeTransactionId = currentTransactionId
        if (activeTransactionId != null && activeTransactionId != transactionId) {
            Log.d(
                "DataLayerSync",
                "Ignoring cancellation for inactive transaction: $transactionId"
            )
            return
        }
        if (activeTransactionId == null) {
            when (pendingRequestCancellation) {
                is SyncRequestStartDeadline.Cancellation.Cancelled -> {
                    incomingBackupProfiles.remove(transactionId)
                    rememberRejectedBackupTransaction(transactionId)
                    sendBackupFailedBroadcast()
                    DataLayerSyncForegroundHelper.startFromServiceCreated(this)
                    Log.d(
                        "DataLayerSync",
                        "Cancelled pending sync request before backup start: $transactionId",
                    )
                    return
                }
                is SyncRequestStartDeadline.Cancellation.DifferentPendingRequest -> {
                    Log.d(
                        "DataLayerSync",
                        "Ignoring cancellation for stale sync request: $transactionId; pending=${pendingRequestCancellation.transactionId}",
                    )
                    return
                }
                SyncRequestStartDeadline.Cancellation.None -> Unit
            }
        }
        incomingBackupProfiles.remove(transactionId)
        rememberRejectedBackupTransaction(transactionId)
        cleanupIncompleteSyncState()
        DataLayerSyncForegroundHelper.startFromServiceCreated(this)
        Log.d("DataLayerSync", "Cancelled app backup transaction: $transactionId")
    }

    private fun sendBackupFailedBroadcast() {
        clearSyncInProgressNotification()
        sendBroadcast(Intent(INTENT_ID).apply {
            putExtra(APP_BACKUP_FAILED, APP_BACKUP_FAILED)
            setPackage(packageName)
        })
    }

    private fun manualProof(): SyncProof.Manifest? {
        if (!CompletionSyncMutex.mutex.tryLock()) return null
        return try {
            val app = applicationContext
            if (hasStartedSync || currentTransactionId != null ||
                HistoricalHistoryRecoveryQueue.pending(app).isNotEmpty() ||
                PendingWorkoutHistorySyncTracker.getPendingIds(app).isNotEmpty()
            ) return null
            val install = WatchInstallIdentity.get(app)
            SyncProof.manifest(app) { receipt, node ->
                node.isEmpty() && receipt.install == install
            }
        } catch (failure: Exception) {
            Log.w("DataLayerSync", "Manual verification unavailable; requesting normal sync", failure)
            null
        } finally {
            CompletionSyncMutex.mutex.unlock()
        }
    }

    /**
     * The phone app becoming reachable is the moment missed sensor sessions can finally be
     * delivered. The sweep only enqueues sessions not yet acknowledged, so repeated or flapping
     * connect events never resend a delivered session.
     */
    override fun onCapabilityChanged(capabilityInfo: CapabilityInfo) {
        super.onCapabilityChanged(capabilityInfo)
        if (capabilityInfo.name != DataLayerPaths.PHONE_APP_CAPABILITY) return
        if (capabilityInfo.nodes.isEmpty()) return
        Log.d("SensorSessionSync", "Phone app reachable; sweeping unsent sensor sessions")
        SensorSessionSyncWorker.enqueue(applicationContext)
    }

    override fun onMessageReceived(messageEvent: MessageEvent) {
        val path = messageEvent.path
        if (path.startsWith(SyncProof.RESULT_PATH)) {
            WearVerification.completed(path.removePrefix(SyncProof.RESULT_PATH), messageEvent.sourceNodeId)
            return
        }
        if (DataLayerPaths.matchesPrefix(path, DataLayerPaths.HISTORY_INVENTORY_RESPONSE_PATH)) {
            val bytes = messageEvent.data.copyOf()
            val nodeId = messageEvent.sourceNodeId
            DataLayerSyncSession.scope.launch {
                try {
                    require(bytes.size <= 64 * 1024)
                    val decoded = java.util.zip.GZIPInputStream(bytes.inputStream()).use { stream ->
                        val output = java.io.ByteArrayOutputStream()
                        val buffer = ByteArray(8192)
                        while (true) {
                            val count = stream.read(buffer)
                            if (count < 0) break
                            require(output.size() + count <= 4 * 1024 * 1024) { "Inventory exceeds size limit" }
                            output.write(buffer, 0, count)
                        }
                        output.toString(Charsets.UTF_8.name())
                    }
                    val inventory = Gson().fromJson(decoded, HistoryInventorySnapshot::class.java)
                    require(Profiles.profiles(applicationContext).any { it.id == inventory.profileId })
                    Log.d("HistoryRecovery", "Received compact history inventory profile=${inventory.profileId}")
                    val deleted = inventory.deletedIds.map(UUID::fromString).toSet()
                    val database = AppDatabase.getDatabase(applicationContext, inventory.profileId)
                    val needsFull = database.withTransaction {
                        val snapshot = HistorySyncSnapshot.load(database)
                        if (snapshot.histories.any { it.id in deleted }) return@withTransaction true
                        val missing = snapshot.histories.filter { history ->
                            val id = history.id.toString()
                            history.isDone && !snapshot.proofs.getValue(id).coveredBy(
                                inventory.completedDigests[id], inventory.samplelessDigests?.get(id),
                                inventory.sampleComponents?.get(id),
                            )
                        }.map { it.id }
                        if (missing.isNotEmpty()) HistoricalHistoryRecoveryQueue.enqueue(applicationContext, inventory.profileId, missing)
                        // A known phone row differs from the watch. A fenced full backup is
                        // needed to revoke any old full-application receipt and reconcile it.
                        missing.any { it.toString() in inventory.completedDigests }
                    }
                    if (needsFull) {
                        Tasks.await(Wearable.getMessageClient(applicationContext).sendMessage(
                            nodeId, DataLayerPaths.HISTORY_INVENTORY_REQUEST_PATH,
                            inventory.profileId.toByteArray(Charsets.UTF_8),
                        ), 15, TimeUnit.SECONDS)
                    }
                    if (HistoricalHistoryRecoveryQueue.pending(applicationContext).isNotEmpty()) {
                        HistoricalHistoryRecoveryWorker.enqueue(applicationContext)
                    }
                } catch (error: Exception) {
                    if (error is kotlinx.coroutines.CancellationException) throw error
                    Log.w("HistoryRecovery", "Compact inventory could not be processed; requesting full inventories", error)
                    Profiles.profiles(applicationContext).forEach { profile ->
                        runCatching { Tasks.await(Wearable.getMessageClient(applicationContext).sendMessage(
                            nodeId, DataLayerPaths.HISTORY_INVENTORY_REQUEST_PATH, profile.id.toByteArray(Charsets.UTF_8),
                        ), 15, TimeUnit.SECONDS) }
                    }
                }
            }
            return
        }
        if (DataLayerPaths.matchesPrefix(path, DataLayerPaths.SYNC_CANCEL_PREFIX)) {
            val transactionId = DataLayerPaths.parseTransactionId(
                path,
                DataLayerPaths.SYNC_CANCEL_PREFIX
            ) ?: messageEvent.data.toString(Charsets.UTF_8).takeIf { it.isNotBlank() }
            transactionId?.let(::cancelBackupTransaction)
            return
        }

        if (DataLayerPaths.matchesPrefix(path, DataLayerPaths.SYNC_PROGRESS_ACK_PREFIX)) {
            receiveProgressAck(applicationContext, messageEvent)
            return
        }

        if (DataLayerPaths.matchesPrefix(path, DataLayerPaths.SYNC_PHASE_ACK_PREFIX)) {
            val transactionId = DataLayerPaths.parseTransactionId(
                path,
                DataLayerPaths.SYNC_PHASE_ACK_PREFIX
            ) ?: return
            val phase = SyncPhase.fromWireValue(messageEvent.data.toString(Charsets.UTF_8)) ?: return
            DataLayerSyncSession.acknowledge(transactionId, phase)
            return
        }
    }

    private fun publishProcessingPhase(transactionId: String) {
        val app = applicationContext
        // Submit the phase before the commit receipt, but never block validation,
        // database work or the next profile on the phone rendering a frame.
        DataLayerSyncSession.scope.launch(start = kotlinx.coroutines.CoroutineStart.UNDISPATCHED) {
            DataLayerSyncSession.publishAndAwaitAck(
                transactionId, SyncPhase.PROCESSING, DataLayerPaths.SYNC_PHASE_ACK_TIMEOUT_MS,
            ) {
                val path = DataLayerPaths.buildPath(DataLayerPaths.SYNC_PHASE_PREFIX, transactionId)
                val payload = SyncPhase.PROCESSING.name.toByteArray()
                val client = Wearable.getMessageClient(app)
                for (node in connectedNodeIdsForSyncProgress(transactionId)) {
                    client.sendMessage(node, path, payload).addOnFailureListener {
                        Log.w("DataLayerSync", "Unable to announce processing for $transactionId", it)
                    }
                }
            }
        }
    }

    /**
     * If persisted prefs are mutually inconsistent (e.g. process death mid-write), reset to a clean state.
     */
    private fun reconcileBackupSyncStateIfNeeded() {
        val inconsistent =
            (hasStartedSync && currentTransactionId == null) ||
                (!hasStartedSync && currentTransactionId != null && expectedChunks > 0)
        if (inconsistent) {
            Log.w(
                "DataLayerSync",
                "Reconciling inconsistent backup sync prefs (hasStartedSync=$hasStartedSync, currentTransactionId=$currentTransactionId, expectedChunks=$expectedChunks)"
            )
            cleanupIncompleteSyncState()
        }
    }
    
    /**
     * Sends SYNC_ERROR with missing chunks information to trigger phone retry.
     */
    private suspend fun sendMissingChunksError(
        transactionId: String,
        missingIndices: List<Int>,
        expectedChunks: Int,
        receivedChunks: Int
    ) {
        val errorMessage = "MISSING_CHUNKS: Expected $expectedChunks chunks, received $receivedChunks. Missing indices: $missingIndices"
        sendSyncErrorForRecovery(transactionId, errorMessage)
    }
    
    private suspend fun sendSyncErrorForRecovery(transactionId: String, errorMessage: String) {
        publishRecoveryError(applicationContext, transactionId, errorMessage)
    }

    /**
     * A running sync must be visible when the app is not in front of the athlete: the
     * foreground-service notification is IMPORTANCE_LOW and never surfaces on Wear.
     */
    private fun notifySyncStarted() {
        if (ProcessLifecycleOwner.get().lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) {
            return
        }
        showSyncInProgressNotification(this)
    }

    private fun clearSyncInProgressNotification() {
        cancelSyncInProgressNotification(this)
    }

    private val handler = syncHandler
    /**
     * Runs on the process-wide timeout scheduler. Late retry chunks can re-arm this timeout
     * after the sync already completed and cleaned up; without an active sync there is nothing
     * to fail and the success screen must not be overwritten.
     */
    private fun handleCompletionTimeout() {
        if (!hasStartedSync || currentTransactionId == null) {
            Log.d(
                "DataLayerListenerService",
                "Timeout triggered after sync end; ignoring (no active sync)"
            )
            return
        }
        Log.d("DataLayerListenerService", "Timeout triggered")

        clearSyncInProgressNotification()
        val intent = Intent(INTENT_ID).apply {
            putExtra(APP_BACKUP_FAILED, APP_BACKUP_FAILED)
            setPackage(packageName)
        }
        sendBroadcast(intent)

        removeRetryTimeout()
        clearBackupChunkState()
        expectedChunks = 0
        hasStartedSync = false
        currentTransactionId?.let(followUpTransactions::forget)
        currentTransactionId = null
        ignoreUntilStartOrEnd = true
    }

    private fun handleRetryTimeout() {
        Log.w("DataLayerSync", "Retry timeout triggered - aborting stuck backup sync")
        cleanupIncompleteSyncState()
    }

    private fun postTimeout(chunksCount: Int = expectedChunks) {
        // Use dynamic timeout calculation based on chunk count
        val timeoutMs = if (chunksCount > 0) {
            calculateCompletionTimeout(chunksCount)
        } else {
            // Fallback to default if chunksCount not available yet
            BASE_COMPLETION_TIMEOUT_MS + PER_CHUNK_TIMEOUT_MS
        }
        Log.d("DataLayerSync", "Posting timeout: ${timeoutMs}ms for $chunksCount chunks")
        syncHandler.postDelayed(completionTimeoutRunnable, timeoutMs)
    }

    /**
     * Receiving is done; the only remaining work is local. The transfer budget above only models
     * chunk delivery, so it must be replaced by a deadline sized to the payload being parsed.
     */
    private fun postProcessingTimeout(jsonChars: Int) {
        val timeoutMs = minOf(
            PROCESSING_BASE_TIMEOUT_MS + PROCESSING_TIMEOUT_PER_MEGACHAR_MS * (jsonChars / 1_000_000),
            MAX_COMPLETION_TIMEOUT_MS,
        )
        Log.d("DataLayerSync", "Posting processing timeout: ${timeoutMs}ms for $jsonChars chars")
        syncHandler.postDelayed(completionTimeoutRunnable, timeoutMs)
    }

    private fun postRetryTimeout(chunksCount: Int = expectedChunks) {
        val baseTimeout = if (chunksCount > 0) {
            calculateCompletionTimeout(chunksCount)
        } else {
            BASE_COMPLETION_TIMEOUT_MS
        }
        val retryTimeoutMs = minOf(baseTimeout * 2, MAX_COMPLETION_TIMEOUT_MS)
        Log.d("DataLayerSync", "Posting retry timeout: ${retryTimeoutMs}ms for $chunksCount chunks")
        syncHandler.postDelayed(retryTimeoutRunnable, retryTimeoutMs)
    }

    private fun removeTimeout() {
        syncHandler.removeCallbacks(completionTimeoutRunnable)
    }

    private fun removeRetryTimeout() {
        syncHandler.removeCallbacks(retryTimeoutRunnable)
    }

    private fun markTransactionCompleted(transactionId: String?) {
        if (transactionId.isNullOrBlank()) return
        followUpTransactions.forget(transactionId)
        incomingBackupProfiles.remove(transactionId)
        rejectedBackupTransactions.remove(transactionId)
        synchronized(completedTransactionIdsLock) {
            val updated = completedTransactionIds()
            val changed = updated.add(transactionId)
            var trimmed = false
            while (updated.size > MAX_COMPLETED_TRANSACTION_IDS) {
                updated.remove(updated.first())
                trimmed = true
            }
            if (changed || trimmed) {
                saveCompletedTransactionIds(updated)
            }
        }
    }

    /** Resolve and pin the named backup target, without changing this watch's active selection. */
    private fun pinIncomingBackupProfile(transactionId: String?, dataMap: DataMap): Boolean {
        if (transactionId.isNullOrBlank()) return true
        if (transactionId in rejectedBackupTransactions) return false

        dataMap.getString(PROFILE_INDEX_JSON_KEY)?.let { remoteIndexJson ->
            if (!Profiles.applyRemoteIndexJson(this, remoteIndexJson)) {
                rejectIncomingBackupProfile(transactionId, "Phone profile index is invalid")
                return false
            }
        }

        val requestedId = dataMap.getString(PROFILE_ID_KEY)
        val requestedName = dataMap.getString(PROFILE_NAME_KEY)
        val requestedDigest = dataMap.getString(PAYLOAD_DIGEST_KEY)
        val existing = incomingBackupProfiles[transactionId]
        if (existing != null) {
            if ((requestedId != null && requestedId != existing.id) ||
                (requestedName != null && requestedName.trim() != existing.name) ||
                (requestedDigest != null && existing.payloadDigest != null &&
                    requestedDigest != existing.payloadDigest)
            ) {
                rejectIncomingBackupProfile(transactionId, "Backup profile metadata changed during transfer")
                return false
            }
            return true
        }

        val profileId = Profiles.ensureIncomingBackupProfile(this, requestedId, requestedName)
        if (profileId == null) {
            rejectIncomingBackupProfile(
                transactionId,
                "Backup names an unknown profile without a valid profile name/id",
            )
            return false
        }
        val profileName = Profiles.profiles(this).firstOrNull { it.id == profileId }?.name
        if (profileName.isNullOrBlank()) {
            rejectIncomingBackupProfile(transactionId, "Backup target profile could not be resolved")
            return false
        }
        incomingBackupProfiles.putIfAbsent(
            transactionId,
            IncomingBackupProfile(profileId, profileName, requestedDigest?.takeIf { it.isNotBlank() }),
        )
        return true
    }

    private fun rejectIncomingBackupProfile(transactionId: String, reason: String) {
        if (transactionId in rejectedBackupTransactions) return
        rememberRejectedBackupTransaction(transactionId)
        incomingBackupProfiles.remove(transactionId)
        Log.e("DataLayerSync", "Rejecting backup transaction $transactionId: $reason")
        scope.launch(Dispatchers.IO) {
            runCatching { sendSyncErrorForRecovery(transactionId, "INVALID_PROFILE: $reason") }
        }
    }

    private fun shouldIgnoreBackupEvent(
        transactionId: String?,
        timestampStr: String?,
        isRetry: Boolean,
        eventType: String,
        ignoreUntilStartOrEnd: Boolean
    ): Boolean {
        val staleThresholdMs = getSharedPreferences("sync_timeouts", Context.MODE_PRIVATE)
            .getLong("stale_backup_event_threshold_ms", 300000L)
        val nowMs = System.currentTimeMillis()
        val ignore = WearBackupSyncEventPolicy.shouldIgnoreBackupEvent(
            isTransactionCompleted = { completedTransactionIdsContains(it) },
            transactionId = transactionId,
            timestampStr = timestampStr,
            isRetry = isRetry,
            eventType = eventType,
            ignoreUntilStartOrEnd = ignoreUntilStartOrEnd,
            nowMs = nowMs,
            staleThresholdMs = staleThresholdMs
        )
        if (!ignore && ignoreUntilStartOrEnd && eventType == "app_backup_start") {
            val ts = timestampStr?.toLongOrNull()
            if (ts != null && nowMs - ts > staleThresholdMs) {
                Log.d(
                    "DataLayerSync",
                    "Stale-age exempt for app_backup_start while gated (recovery), tx=$transactionId"
                )
            }
        }
        return ignore
    }
    
    /**
     * Checks connection state and throws exception if disconnected.
     * Used during sync operations to fail fast on disconnection.
     */
    private suspend fun checkConnectionDuringSync(transactionId: String?): Boolean {
        return try {
            val nodeClient = Wearable.getNodeClient(this)
            val nodes = Tasks.await(nodeClient.connectedNodes, 2, java.util.concurrent.TimeUnit.SECONDS)
            val isConnected = nodes.isNotEmpty()
            
            if (!isConnected) {
                Log.e(
                    "DataLayerSync",
                    "Connection lost during sync for transaction: $transactionId - failing fast"
                )
            } else {
                Log.d(
                    "DataLayerSync",
                    "Connection verified during sync for transaction: $transactionId - ${nodes.size} node(s) connected"
                )
            }
            
            isConnected
        } catch (e: Exception) {
            Log.w("DataLayerSync", "Could not check connection state during sync: ${e.message}")
            // If we can't check, assume connection is still there (don't fail on check errors)
            true
        }
    }

    /**
     * Resolves the local node on a background scope, retrying a few times so the
     * main-thread fallback in [isSelfOriginatedEvent] stays genuinely rare.
     */
    private suspend fun resolveLocalNodeIdInBackground() {
        repeat(LOCAL_NODE_RESOLUTION_ATTEMPTS) { attempt ->
            val resolved = runCatching {
                Tasks.await(
                    nodeClient.localNode,
                    LOCAL_NODE_RESOLUTION_TIMEOUT_MS,
                    TimeUnit.MILLISECONDS,
                ).id
            }.getOrNull()
            if (resolved != null) {
                localNodeId = resolved
                return
            }
            if (attempt < LOCAL_NODE_RESOLUTION_ATTEMPTS - 1) {
                delay(LOCAL_NODE_RESOLUTION_RETRY_DELAY_MS)
            }
        }
        Log.w(
            "DataLayerSync",
            "Could not resolve local node id in background; self-event detection will use the fallback await"
        )
    }

    private fun resolveLocalNodeId(): String? {
        localNodeId?.let { return it }
        return runCatching {
            // Bounded so a stuck GMS task cannot block the caller indefinitely.
            Tasks.await(
                nodeClient.localNode,
                LOCAL_NODE_RESOLUTION_TIMEOUT_MS,
                TimeUnit.MILLISECONDS,
            ).id
        }.getOrNull()?.also { resolved ->
            localNodeId = resolved
        }
    }

    private fun isSelfOriginatedEvent(uri: Uri): Boolean {
        val sourceNodeId = uri.host ?: return false
        val ownNodeId = resolveLocalNodeId() ?: return false
        return sourceNodeId == ownNodeId
    }

    private fun handlePhoneLlmOperationResult(
        path: String,
        dataMap: com.google.android.gms.wearable.DataMap,
    ) {
        val requestId = DataLayerPaths.parseTransactionId(
            path,
            DataLayerPaths.PHONE_LLM_OPERATION_RESULT_PREFIX
        ) ?: dataMap.getString(PhoneLlmDataMapKeys.REQUEST_ID)

        if (requestId.isNullOrBlank()) {
            Log.w("PhoneLlmOperation", "Received LLM operation result without requestId")
            return
        }

        val resultJson = dataMap.getString(PhoneLlmDataMapKeys.RESULT_JSON)
        val result = if (resultJson.isNullOrBlank()) {
            PhoneLlmOperationResult.error(
                requestId = requestId,
                operation = DEFAULT_PHONE_LLM_OPERATION,
                errorMessage = "Missing LLM operation result payload."
            )
        } else {
            runCatching {
                val parsedResult = gson.fromJson(
                    resultJson,
                    PhoneLlmOperationResult::class.java
                ) ?: error("Invalid LLM operation result payload.")
                parsedResult.copy(requestId = requestId)
            }.getOrElse { exception ->
                PhoneLlmOperationResult.error(
                    requestId = requestId,
                    operation = DEFAULT_PHONE_LLM_OPERATION,
                    errorMessage = exception.message ?: "Failed to parse LLM operation result."
                )
            }
        }

        PhoneLlmOperationResultRegistry.completeResult(requestId, result)
        Log.d(
            "PhoneLlmOperation",
            "Received LLM operation result for request: $requestId, status: ${result.status}"
        )
    }

    private fun handleExerciseMovementDataItem(path: String, dataMap: DataMap) {
        val isStartPath = DataLayerPaths.matchesPrefix(path, DataLayerPaths.EXERCISE_MOVEMENT_START_PREFIX)
        val isChunkPath = DataLayerPaths.matchesPrefix(path, DataLayerPaths.EXERCISE_MOVEMENT_CHUNK_PREFIX)
        val transactionId = if (isStartPath) {
            DataLayerPaths.parseTransactionId(path, DataLayerPaths.EXERCISE_MOVEMENT_START_PREFIX)
        } else {
            DataLayerPaths.parseTransactionId(path, DataLayerPaths.EXERCISE_MOVEMENT_CHUNK_PREFIX)
        } ?: dataMap.getString("transactionId")

        if (transactionId == null) {
            Log.w("DataLayerSync", "Received exercise movement data without transactionId")
            return
        }

        val movementRef = readExerciseMovementRef(dataMap)
        if (movementRef == null) {
            scope.launch {
                sendExerciseMovementSyncError(transactionId, "Invalid exercise movement metadata")
            }
            return
        }

        val expectedChunks = if (dataMap.containsKey("chunksCount")) {
            dataMap.getInt("chunksCount")
        } else {
            0
        }
        val chunkIndex = if (isChunkPath) {
            DataLayerPaths.parseChunkIndex(path, DataLayerPaths.EXERCISE_MOVEMENT_CHUNK_PREFIX)
                ?: if (dataMap.containsKey("chunkIndex")) dataMap.getInt("chunkIndex") else -1
        } else {
            -1
        }
        val chunk = dataMap.getByteArray("chunk")

        val completedTransfer = synchronized(exerciseMovementTransferLock) {
            val transfer = exerciseMovementTransfers.getOrPut(transactionId) {
                ExerciseMovementInboundTransfer(
                    movementRef = movementRef,
                    expectedChunks = expectedChunks,
                )
            }
            transfer.movementRef = movementRef
            if (expectedChunks > 0) {
                transfer.expectedChunks = expectedChunks
            }
            if (chunk != null && chunkIndex >= 0) {
                transfer.chunks[chunkIndex] = chunk
            }

            if (transfer.expectedChunks > 0 && transfer.chunks.size >= transfer.expectedChunks) {
                exerciseMovementTransfers.remove(transactionId)
                ExerciseMovementInboundTransfer(
                    movementRef = transfer.movementRef,
                    expectedChunks = transfer.expectedChunks,
                    chunks = transfer.chunks.toMutableMap(),
                )
            } else {
                null
            }
        }

        if (completedTransfer != null) {
            scope.launch(Dispatchers.IO) {
                processCompletedExerciseMovementTransfer(transactionId, completedTransfer)
            }
        }
    }

    private fun readExerciseMovementRef(dataMap: DataMap): ExerciseMovementRef? {
        val movementId = dataMap.getString("movementId")?.takeIf { it.isNotBlank() } ?: return null
        val contentHash = dataMap.getString("contentHash")?.takeIf { it.isNotBlank() } ?: return null
        val format = dataMap.getString("format") ?: ExerciseMovementRef.FORMAT_WEAR_SKELETON_JSON
        val version = if (dataMap.containsKey("version")) dataMap.getInt("version") else 1
        return ExerciseMovementRef(
            movementId = movementId,
            contentHash = contentHash,
            format = format,
            version = version,
        )
    }

    private suspend fun processCompletedExerciseMovementTransfer(
        transactionId: String,
        transfer: ExerciseMovementInboundTransfer,
    ) {
        try {
            val sortedChunks = (0 until transfer.expectedChunks).mapNotNull { index ->
                transfer.chunks[index]
            }
            if (sortedChunks.size != transfer.expectedChunks) {
                sendExerciseMovementSyncError(
                    transactionId,
                    "Missing exercise movement chunks: expected ${transfer.expectedChunks}, received ${sortedChunks.size}"
                )
                return
            }

            val compressedMovementJson = combineChunks(sortedChunks)
            val movementJson = decompressToString(compressedMovementJson)
            ExerciseMovementStorage.writeMovementJson(
                context = this@DataLayerListenerService,
                movementRef = transfer.movementRef,
                json = movementJson,
            )
            MovementPreparationQueue.prepare(this@DataLayerListenerService, transfer.movementRef)

            Log.d(
                "DataLayerSync",
                "Stored exercise movement ${transfer.movementRef.movementId} for transaction: $transactionId"
            )
            sendExerciseMovementSyncComplete(transactionId)
        } catch (exception: Exception) {
            Log.e("DataLayerSync", "Failed to process exercise movement transaction: $transactionId", exception)
            sendExerciseMovementSyncError(
                transactionId,
                exception.message ?: "Unknown error processing exercise movement"
            )
        }
    }

    private suspend fun sendExerciseMovementSyncComplete(transactionId: String) {
        val completePath = DataLayerPaths.buildPath(DataLayerPaths.SYNC_COMPLETE_PREFIX, transactionId)
        val completeDataMapRequest = PutDataMapRequest.create(completePath)
        completeDataMapRequest.dataMap.putString("transactionId", transactionId)
        completeDataMapRequest.dataMap.putString("timestamp", System.currentTimeMillis().toString())
        val completeRequest = completeDataMapRequest.asPutDataRequest().setUrgent()
        Tasks.await(dataClient.putDataItem(completeRequest))
    }

    private suspend fun sendExerciseMovementSyncError(transactionId: String, errorMessage: String) {
        val errorPath = DataLayerPaths.buildPath(DataLayerPaths.SYNC_ERROR_PREFIX, transactionId)
        val errorDataMapRequest = PutDataMapRequest.create(errorPath)
        errorDataMapRequest.dataMap.putString("transactionId", transactionId)
        errorDataMapRequest.dataMap.putString("errorMessage", errorMessage)
        errorDataMapRequest.dataMap.putString("timestamp", System.currentTimeMillis().toString())
        val errorRequest = errorDataMapRequest.asPutDataRequest().setUrgent()
        Tasks.await(dataClient.putDataItem(errorRequest))
    }

    private fun parseWorkoutSessionCommand(dataMap: DataMap): WorkoutSessionCommand? {
        val type = WorkoutSessionCommandType.fromWireValue(
            dataMap.getString(WorkoutSessionCommandKeys.COMMAND)
        ) ?: return null
        val workoutId = dataMap.getString(WorkoutSessionCommandKeys.WORKOUT_ID)
            ?.let { runCatching { UUID.fromString(it) }.getOrNull() }
        val sentAtEpochMs = dataMap.getLong(WorkoutSessionCommandKeys.SENT_AT_EPOCH_MS, -1L)
        if (sentAtEpochMs <= 0L) return null
        return WorkoutSessionCommand(
            type = type,
            workoutId = workoutId,
            enabled = dataMap.getBoolean(WorkoutSessionCommandKeys.ENABLED, false),
            sentAtEpochMs = sentAtEpochMs,
        )
    }

    override fun onDataChanged(dataEvents: DataEventBuffer) {
        try {
            // Collect events first to avoid multiple iterations
            val eventsList = mutableListOf<com.google.android.gms.wearable.DataEvent>()
            dataEvents.forEach { eventsList.add(it) }

            // Process sync handshake messages first
            eventsList.forEach { dataEvent ->
                val uri = dataEvent.dataItem.uri
                val eventType = dataEvent.type

                // Only process CHANGED events, ignore DELETED
                if (eventType != com.google.android.gms.wearable.DataEvent.TYPE_CHANGED) {
                    return@forEach
                }
                if (isSelfOriginatedEvent(uri)) {
                    Log.d("DataLayerSync", "Ignoring self-originated data event: ${uri.path}")
                    return@forEach
                }

                val path = uri.path ?: return@forEach
                when {
                    path == DataLayerPaths.WORKOUT_SESSION_COMMAND_PATH -> {
                        val dataMap = DataMapItem.fromDataItem(dataEvent.dataItem).dataMap
                        // A command for another profile's session is not ours to apply.
                        val commandProfileId = dataMap.getString(PROFILE_ID_KEY)
                        val commandIsForThisWatch = commandProfileId == null ||
                            commandProfileId == Profiles.activeProfileId(this@DataLayerListenerService)
                        val command = if (commandIsForThisWatch) {
                            parseWorkoutSessionCommand(dataMap)
                        } else {
                            null
                        }
                        if (command != null) {
                            Log.d(
                                "WorkoutSessionCommand",
                                "Received ${command.type} workoutId=${command.workoutId} " +
                                    "enabled=${command.enabled}"
                            )
                            com.gabstra.myworkoutassistant.data.WorkoutSessionCommandBus.publish(command)
                        }
                        // Consume the item so a reconnect cannot replay an old toggle.
                        scope.launch(Dispatchers.IO) {
                            runCatching { dataClient.deleteDataItems(uri) }
                        }
                    }

                    DataLayerPaths.matchesPrefix(
                        path,
                        DataLayerPaths.PHONE_LLM_OPERATION_RESULT_PREFIX
                    ) -> {
                        val dataMap = DataMapItem.fromDataItem(dataEvent.dataItem).dataMap
                        // JSON parse can be large; keep it off the listener callback thread.
                        scope.launch(Dispatchers.IO) {
                            handlePhoneLlmOperationResult(path, dataMap)
                        }
                    }

                    DataLayerPaths.matchesPrefix(path, DataLayerPaths.SYNC_ACK_PREFIX) -> {
                        val transactionId =
                            DataLayerPaths.parseTransactionId(path, DataLayerPaths.SYNC_ACK_PREFIX)

                        // Ignore ACKs without transactionId
                        transactionId?.let { tid ->
                            Log.d("DataLayerSync", "Received SYNC_ACK for transaction: $tid")
                            com.gabstra.myworkoutassistant.data.SyncHandshakeManager.completeAck(tid)
                        } ?: Log.w(
                            "DataLayerSync",
                            "Received SYNC_ACK without transactionId - ignoring stale message"
                        )
                    }

                    DataLayerPaths.matchesPrefix(path, DataLayerPaths.SYNC_COMPLETE_PREFIX) -> {
                        val transactionId = DataLayerPaths.parseTransactionId(
                            path,
                            DataLayerPaths.SYNC_COMPLETE_PREFIX
                        )
                        val dataMap = DataMapItem.fromDataItem(dataEvent.dataItem).dataMap
                        val timestamp = dataMap.getString("timestamp", "unknown")
                        transactionId?.let { tid ->
                            Log.d(
                                "DataLayerSync",
                                "Received SYNC_COMPLETE for transaction: $tid, timestamp: $timestamp"
                            )
                            Log.d(
                                "WorkoutSync",
                                "SYNC_TRACE event=complete side=wear direction=recv tx=$tid timestamp=$timestamp"
                            )
                            com.gabstra.myworkoutassistant.data.SyncHandshakeManager.completeCompletion(
                                tid
                            )
                            Log.d(
                                "DataLayerSync",
                                "Completed completion waiter for transaction: $tid"
                            )
                            // Send broadcast to MainActivity to handle toast and mark history synced (with syncStatus check)
                            val intent = Intent(INTENT_ID).apply {
                                putExtra(SYNC_COMPLETE, SYNC_COMPLETE)
                                putExtra(TRANSACTION_ID, tid)
                                setPackage(packageName)
                            }
                            sendBroadcast(intent)
                        } ?: run {
                            Log.w(
                                "DataLayerSync",
                                "Received SYNC_COMPLETE without transactionId, timestamp: $timestamp"
                            )
                        }
                    }

                    DataLayerPaths.matchesPrefix(path, DataLayerPaths.SYNC_ERROR_PREFIX) -> {
                        val transactionId = DataLayerPaths.parseTransactionId(
                            path,
                            DataLayerPaths.SYNC_ERROR_PREFIX
                        )
                        val dataMap = DataMapItem.fromDataItem(dataEvent.dataItem).dataMap
                        val errorMessage = dataMap.getString("errorMessage", "Unknown error")
                        transactionId?.let { tid ->
                            Log.e(
                                "DataLayerSync",
                                "Received SYNC_ERROR for transaction: $tid, error: $errorMessage"
                            )
                            Log.d(
                                "WorkoutSync",
                                "SYNC_TRACE event=error side=wear direction=recv tx=$tid message=$errorMessage"
                            )
                            com.gabstra.myworkoutassistant.data.SyncHandshakeManager.completeError(
                                tid,
                                errorMessage
                            )
                        } ?: run {
                            Log.w(
                                "DataLayerSync",
                                "Received SYNC_ERROR without transactionId, error: $errorMessage"
                            )
                        }
                    }
                }
            }

            // Process other data events
            eventsList.forEach { dataEvent ->
                // Ignore DataItem deletions here as well. Deletion events (e.g., after phone uninstall
                // or sender-side cleanup) must not be interpreted as new backup/sync starts.
                if (dataEvent.type != com.google.android.gms.wearable.DataEvent.TYPE_CHANGED) {
                    return@forEach
                }

                val uri = dataEvent.dataItem.uri
                if (isSelfOriginatedEvent(uri)) {
                    Log.d("DataLayerSync", "Ignoring self-originated data event: ${uri.path}")
                    return@forEach
                }
                val path = uri.path ?: return@forEach
                when {
                    path == SyncAckHoldGate.ARM_PATH -> {
                        val armMap = DataMapItem.fromDataItem(dataEvent.dataItem).dataMap
                        val nonce = armMap.getString("nonce")
                        val delayMs = armMap.getLong("delayMs", 0L)
                        if (nonce != null && SyncAckHoldGate.arm(this@DataLayerListenerService, nonce, delayMs)) {
                            val hold = SyncAckHoldGate.Hold(nonce, delayMs)
                            scope.launch {
                                SyncAckHoldGate.publishArmed(this@DataLayerListenerService, hold)
                            }
                        }
                    }

                    DataLayerPaths.matchesPrefix(path, DataLayerPaths.SYNC_CANCEL_PREFIX) -> {
                        val cancelledTransactionId = DataLayerPaths.parseTransactionId(
                            path,
                            DataLayerPaths.SYNC_CANCEL_PREFIX
                        )
                        cancelledTransactionId?.let(::cancelBackupTransaction)
                    }

                    DataLayerPaths.matchesPrefix(path, DataLayerPaths.SYNC_REQUEST_PREFIX) -> {
                        val transactionId = DataLayerPaths.parseTransactionId(
                            path,
                            DataLayerPaths.SYNC_REQUEST_PREFIX
                        )
                        val dataMap = DataMapItem.fromDataItem(dataEvent.dataItem).dataMap
                        // Also try to get from DataMap as fallback
                        val transactionIdFromMap = dataMap.getString("transactionId")
                        val finalTransactionId = transactionId ?: transactionIdFromMap

                        finalTransactionId?.let { tid ->
                            Log.d("DataLayerSync", "Received SYNC_REQUEST for transaction: $tid")

                            if (tid in rejectedBackupTransactions) {
                                Log.w("DataLayerSync", "Ignoring SYNC_REQUEST for rejected transaction: $tid")
                                return@forEach
                            }

                            val isEndpointProbe = dataMap.getBoolean("endpointProbe", false)
                            val challenge = if (isEndpointProbe) dataMap.getString(SyncProof.KEY) else null
                            if (isEndpointProbe && !hasStartedSync && currentTransactionId == null) {
                                uri.host?.let { source ->
                                    if (challenge != null) WearVerification.checking(tid, source)
                                    else if (dataMap.containsKey(ProfileInventoryBatch.KEY)) {
                                        sendBroadcast(Intent(INTENT_ID).apply {
                                            putExtra(APP_BACKUP_PREPARING, true)
                                            setPackage(packageName)
                                        })
                                    }
                                }
                            }
                            if (!isEndpointProbe) {
                                WearVerification.clear()
                                // More profile transactions follow this one: the sync overlay must
                                // stay up instead of dropping back to the watch UI between them.
                                val hasFollowUp = dataMap.getBoolean("hasFollowUp", false)
                                followUpTransactions.remember(tid, hasFollowUp)
                                // Keep the service alive while a real backup is being received.
                                DataLayerSyncForegroundHelper.startIfNeeded(this@DataLayerListenerService)
                                notifySyncStarted()
                                if (!hasStartedSync && currentTransactionId == null) {
                                    syncRequestStartDeadline.onRequest(tid)
                                }
                                // A follow-up DataItem can spend time queued behind the previous
                                // profile. Announce actual receipt without waiting on the UI.
                                if (dataMap.getBoolean(DataLayerPaths.SYNC_SCHEDULED_PROGRESS_KEY, false)) {
                                    uri.host?.let { source ->
                                        Wearable.getMessageClient(applicationContext).sendMessage(
                                            source, DataLayerPaths.buildPath(DataLayerPaths.SYNC_PHASE_PREFIX, tid),
                                            SyncPhase.CONNECTING.name.toByteArray(),
                                        ).addOnFailureListener {
                                            Log.d(TAG, "Connecting cue unavailable; using handshake ACK", it)
                                        }
                                    }
                                }
                                sendBroadcast(
                                    Intent(INTENT_ID).apply {
                                        putExtra(APP_BACKUP_PROGRESS_UPDATE, "0.0")
                                        putExtra(APP_BACKUP_PHASE_UPDATE, SyncPhase.CONNECTING.name)
                                        putExtra(TRANSACTION_ID, tid)
                                        putExtra(
                                            APP_BACKUP_ACKNOWLEDGED_PROGRESS,
                                            dataMap.getBoolean(
                                                DataLayerPaths.SYNC_PROGRESS_CAPABILITY_KEY,
                                                false,
                                            ),
                                        )
                                        dataMap.getString(PROFILE_ID_KEY)?.let {
                                            putExtra(PROFILE_ID_KEY, it)
                                        }
                                        syncProfileLabel(
                                            dataMap.getString(PROFILE_NAME_KEY),
                                            dataMap.getString(SYNC_PROFILE_POSITION_KEY),
                                        )?.let {
                                            putExtra(PROFILE_NAME_KEY, it)
                                        }
                                        putExtra(
                                            APP_BACKUP_MORE_COMING,
                                            hasFollowUp
                                        )
                                        setPackage(packageName)
                                    }
                                )
                            }
                            val hold = SyncAckHoldGate.beginHold(
                                this@DataLayerListenerService,
                                tid,
                                isEndpointProbe,
                            )
                            // Inventory queries can outlive the transient WearableListenerService binding.
                            // The process session owns the reply, just like backup processing and phase ACKs.
                            (if (hold != null) SyncAckHoldGate.holdScope else DataLayerSyncSession.scope).launch {
                                var ackSent = false
                                try {
                                    if (hold != null) {
                                        // Test-only: publish the "genuinely held" marker
                                        // before blocking the real ACK send.
                                        SyncAckHoldGate.recordHeld(
                                            this@DataLayerListenerService,
                                            hold,
                                            tid,
                                        )
                                        delay(hold.delayMs)
                                    }
                                    val ackPath = DataLayerPaths.buildPath(
                                        DataLayerPaths.SYNC_ACK_PREFIX,
                                        tid
                                    )
                                    val ackDataMapRequest = PutDataMapRequest.create(ackPath)
                                    val proof = if (challenge?.startsWith(SyncProof.MANIFEST_PREFIX) == true) manualProof() else null
                                    val verified = proof?.fullyMatches(challenge) == true
                                    if (proof != null) {
                                        ackDataMapRequest.dataMap.putString(SyncProof.KEY, proof.wire)
                                    }
                                    ackDataMapRequest.dataMap.putString("transactionId", tid)
                                    ackDataMapRequest.dataMap.putBoolean(DataLayerPaths.SYNC_SCHEDULED_PROGRESS_KEY, true)
                                    if (!verified && dataMap.getBoolean(SharedStoreTransfer.ACK_KEY, false)) {
                                        SharedStoreTransfer.advertisedHash(WorkoutStoreRepository.sharedFile(applicationContext))?.let {
                                            ackDataMapRequest.dataMap.putByteArray(SharedStoreTransfer.ACK_KEY, it)
                                        }
                                    }
                                    if (!isEndpointProbe && dataMap.getBoolean(IncrementalTransfer.KEY, false)) {
                                        val profile = dataMap.getString(PROFILE_ID_KEY)
                                        if (profile != null && Profiles.profiles(applicationContext).any { it.id == profile }) {
                                            try {
                                                val db = AppDatabase.getDatabase(applicationContext, profile)
                                                val offer = IncrementalTransfer.offer(
                                                    applicationContext, db, dataMap.getBoolean(SectionReferences.KEY, false),
                                                )
                                                val hint = dataMap.getByteArray(DeltaReplay.KEY)
                                                ackDataMapRequest.dataMap.putByteArray(
                                                    IncrementalTransfer.KEY, DeltaReplay.offerReply(hint, offer),
                                                )
                                                if (hint != null) {
                                                    ackDataMapRequest.dataMap.putByteArray(
                                                        DeltaReplay.KEY, DeltaReplay.advertisedPacket(profile),
                                                    )
                                                }
                                            } catch (e: Exception) {
                                                if (e is kotlinx.coroutines.CancellationException) throw e
                                                Log.w(TAG, "Cannot offer history proofs; use full sync", e)
                                            }
                                        }
                                    }
                                    ackDataMapRequest.dataMap.putString(
                                        "timestamp",
                                        System.currentTimeMillis().toString()
                                    )
                                    ackDataMapRequest.dataMap.putString(
                                        WATCH_INSTALL_ID_KEY,
                                        WatchInstallIdentity.get(this@DataLayerListenerService),
                                    )

                                    if (!verified) {
                                        dataMap.getByteArray(ProfileInventoryBatch.KEY)?.let { request ->
                                            val ack = ackDataMapRequest.dataMap
                                            val used = ack.getByteArray(IncrementalTransfer.KEY)?.size ?: 0
                                            inventoryReply(request)?.takeIf { it.size + used <= 80 * 1024 }?.let {
                                                ack.putByteArray(ProfileInventoryBatch.KEY, it)
                                            }
                                        }
                                    }
                                    val ackRequest =
                                        ackDataMapRequest.asPutDataRequest().setUrgent()
                                    val task = dataClient.putDataItem(ackRequest)
                                    Tasks.await(task)
                                    ackSent = true
                                    Log.d(
                                        "DataLayerSync",
                                        "Sent sync acknowledgment for transaction: $tid"
                                    )
                                } catch (exception: Exception) {
                                    Log.e(
                                        "DataLayerSync",
                                        "Error sending sync acknowledgment for transaction: $tid",
                                        exception
                                    )
                                    exception.printStackTrace()
                                } finally {
                                    SyncAckHoldGate.recordSent(
                                        this@DataLayerListenerService,
                                        hold,
                                        tid,
                                        ackSent,
                                    )
                                }
                            }
                        } ?: Log.w("DataLayerSync", "Received SYNC_REQUEST without transactionId")
                    }

                    DataLayerPaths.matchesPrefix(path, DataLayerPaths.EXERCISE_MOVEMENT_START_PREFIX) ||
                        DataLayerPaths.matchesPrefix(path, DataLayerPaths.EXERCISE_MOVEMENT_CHUNK_PREFIX) -> {
                        val dataMap = DataMapItem.fromDataItem(dataEvent.dataItem).dataMap
                        handleExerciseMovementDataItem(path, dataMap)
                    }

                    // Profile list and selection published by the phone.
                    DataLayerPaths.matchesPrefix(path, DataLayerPaths.PROFILE_INDEX_PATH) -> {
                        val dataMap = DataMapItem.fromDataItem(dataEvent.dataItem).dataMap
                        dataMap.getString("indexJson")?.let { indexJson ->
                            scope.launch(Dispatchers.IO) {
                                Profiles.applyRemoteIndexJson(applicationContext, indexJson)
                                // A watch with nothing stored yet has no state to invalidate, so
                                // it adopts the phone's selection instead of binding to its own
                                // empty default profile.
                                if (!Profiles.hasStoredData(
                                        applicationContext,
                                        Profiles.activeProfileId(applicationContext),
                                    )
                                ) {
                                    Profiles.alignActiveProfileWithPhone(applicationContext)
                                }
                                // The phone only pushes the profile it is showing, so tell it
                                // which profile this watch follows. A freshly installed watch
                                // has never done that, and otherwise receives nothing.
                                val localProfileId = Profiles.activeProfileId(applicationContext)
                                val hasData = Profiles.hasStoredData(applicationContext, localProfileId)
                                // Announce when we disagree, and also when we have nothing yet:
                                // the phone only pushes in response to a binding, so a fresh watch
                                // would otherwise wait for the next unrelated phone edit.
                                if (!hasData || localProfileId != Profiles.remoteActiveProfileId(applicationContext)) {
                                    publishProfileBinding(applicationContext, localProfileId)
                                }
                            }
                        }
                    }

                    // Handle transaction-scoped workout store path
                    DataLayerPaths.matchesPrefix(path, DataLayerPaths.WORKOUT_STORE_PREFIX) -> {
                        val transactionId = DataLayerPaths.parseTransactionId(
                            path,
                            DataLayerPaths.WORKOUT_STORE_PREFIX
                        )
                        val dataMap = DataMapItem.fromDataItem(dataEvent.dataItem).dataMap
                        val compressedJson = dataMap.getByteArray("compressedJson")
                        // Fallback to DataMap if path parsing fails
                        val finalTransactionId = transactionId ?: dataMap.getString("transactionId")

                        scope.launch(Dispatchers.IO) {
                            try {
                                val workoutStoreJson = decompressToString(compressedJson!!)
                                val payloadProfileId = dataMap.getString(PROFILE_ID_KEY)
                                val appliesToThisWatch = payloadProfileId == null ||
                                    payloadProfileId == Profiles.activeProfileId(this@DataLayerListenerService)
                                if (appliesToThisWatch) {
                                    CompletionSyncMutex.mutex.withLock {
                                        val historyDao = AppDatabase.getDatabase(this@DataLayerListenerService, Profiles.activeProfileId(this@DataLayerListenerService)).workoutHistoryDao()
                                        check(historyDao.getIncomingSyncFence() == null && historyDao.getCompletionSyncJournal().isEmpty()) {
                                            "Legacy workout sync cannot safely replace this watch data"
                                        }
                                        workoutStoreRepository.saveWorkoutStoreFromJson(workoutStoreJson)
                                    }
                                    val intent = Intent(INTENT_ID).apply {
                                        putExtra(WORKOUT_STORE_JSON, workoutStoreJson)
                                        setPackage(packageName)
                                    }
                                    sendBroadcast(intent)
                                } else {
                                    Log.d(
                                        "DataLayerSync",
                                        "Ignoring workout store for profile $payloadProfileId; this watch uses " +
                                            Profiles.activeProfileId(this@DataLayerListenerService)
                                    )
                                }

                                // Send completion acknowledgment
                                finalTransactionId?.let { tid ->
                                    try {
                                        Log.d(
                                            "DataLayerSync",
                                            "Preparing to send SYNC_COMPLETE for transaction: $tid (workout store processed)"
                                        )
                                        val completePath = DataLayerPaths.buildPath(
                                            DataLayerPaths.SYNC_COMPLETE_PREFIX,
                                            tid
                                        )
                                        val completeDataMapRequest =
                                            PutDataMapRequest.create(completePath)
                                        completeDataMapRequest.dataMap.putString(
                                            "transactionId",
                                            tid
                                        )
                                        val timestamp = System.currentTimeMillis().toString()
                                        completeDataMapRequest.dataMap.putString(
                                            "timestamp",
                                            timestamp
                                        )

                                        val completeRequest =
                                            completeDataMapRequest.asPutDataRequest().setUrgent()
                                        Log.d(
                                            "DataLayerSync",
                                            "Sending SYNC_COMPLETE for transaction: $tid, timestamp: $timestamp"
                                        )
                                        val task = dataClient.putDataItem(completeRequest)
                                        Tasks.await(task)
                                        Log.d(
                                            "DataLayerSync",
                                            "Successfully sent SYNC_COMPLETE for transaction: $tid (workout store)"
                                        )
                                    } catch (exception: Exception) {
                                        Log.e(
                                            "DataLayerSync",
                                            "Failed to send SYNC_COMPLETE for transaction: $tid",
                                            exception
                                        )
                                    }
                                }
                            } catch (exception: Exception) {
                                Log.e("DataLayerSync", "Error processing workout store", exception)
                                exception.printStackTrace()

                                // Send error response back to sender
                                finalTransactionId?.let { tid ->
                                    try {
                                        Log.e(
                                            "DataLayerSync",
                                            "Sending SYNC_ERROR for transaction: $tid due to processing error"
                                        )
                                        val errorMessage = exception.message
                                            ?: "Unknown error processing workout store"
                                        val errorPath = DataLayerPaths.buildPath(
                                            DataLayerPaths.SYNC_ERROR_PREFIX,
                                            tid
                                        )
                                        val errorDataMapRequest =
                                            PutDataMapRequest.create(errorPath)
                                        errorDataMapRequest.dataMap.putString("transactionId", tid)
                                        errorDataMapRequest.dataMap.putString(
                                            "errorMessage",
                                            errorMessage
                                        )
                                        errorDataMapRequest.dataMap.putString(
                                            "timestamp",
                                            System.currentTimeMillis().toString()
                                        )

                                        val errorRequest =
                                            errorDataMapRequest.asPutDataRequest().setUrgent()
                                        val task = dataClient.putDataItem(errorRequest)
                                        Tasks.await(task)
                                        Log.e(
                                            "DataLayerSync",
                                            "Successfully sent SYNC_ERROR for transaction: $tid"
                                        )
                                    } catch (sendErrorException: Exception) {
                                        Log.e(
                                            "DataLayerSync",
                                            "Failed to send SYNC_ERROR for transaction: $tid",
                                            sendErrorException
                                        )
                                    }
                                }
                            }
                        }
                    }

                    // Handle transaction-scoped backup paths
                    DataLayerPaths.matchesPrefix(path, DataLayerPaths.APP_BACKUP_START_PREFIX) ||
                            DataLayerPaths.matchesPrefix(
                                path,
                                DataLayerPaths.APP_BACKUP_CHUNK_PREFIX
                            ) -> {
                        val isStartPath = DataLayerPaths.matchesPrefix(
                            path,
                            DataLayerPaths.APP_BACKUP_START_PREFIX
                        )
                        val isChunkPath = DataLayerPaths.matchesPrefix(
                            path,
                            DataLayerPaths.APP_BACKUP_CHUNK_PREFIX
                        )

                        if (isStartPath || isChunkPath) {
                            val dataMap = DataMapItem.fromDataItem(dataEvent.dataItem).dataMap

                            // Parse transactionId from path
                            val transactionIdFromPath = if (isStartPath) {
                                DataLayerPaths.parseTransactionId(
                                    path,
                                    DataLayerPaths.APP_BACKUP_START_PREFIX
                                )
                            } else {
                                DataLayerPaths.parseTransactionId(
                                    path,
                                    DataLayerPaths.APP_BACKUP_CHUNK_PREFIX
                                )
                            }

                            // Parse chunkIndex from path (if chunk path)
                            val chunkIndexFromPath = if (isChunkPath) {
                                DataLayerPaths.parseChunkIndex(
                                    path,
                                    DataLayerPaths.APP_BACKUP_CHUNK_PREFIX
                                )
                            } else {
                                null
                            }

                            // Fallback to DataMap values if path parsing fails
                            val transactionId =
                                transactionIdFromPath ?: dataMap.getString("transactionId")
                            val chunkIndex = chunkIndexFromPath
                                ?: (if (dataMap.containsKey("chunkIndex")) dataMap.getInt(
                                    "chunkIndex",
                                    -1
                                ) else -1)

                            val isStart = isStartPath || dataMap.getBoolean("isStart", false)
                            val isLastChunk = dataMap.getBoolean("isLastChunk", false)
                            val backupChunk = dataMap.getByteArray("chunk")
                            val isRetry = dataMap.getBoolean("isRetry", false)
                            val isLastRetryChunk = dataMap.getBoolean("isLastRetryChunk", false)
                            val timestampStr = dataMap.getString("timestamp")

                            val eventType = if (isStart) "app_backup_start" else "app_backup_chunk"
                            if (shouldIgnoreBackupEvent(
                                    transactionId = transactionId,
                                    timestampStr = timestampStr,
                                    isRetry = isRetry,
                                    eventType = eventType,
                                    ignoreUntilStartOrEnd = ignoreUntilStartOrEnd
                                ) || !pinIncomingBackupProfile(transactionId, dataMap)
                            ) {
                                return@forEach
                            }

                            // Retry chunks with same transaction ID should not trigger shouldStop
                            val shouldStop = !isRetry && (
                                    (isStart && hasStartedSync) ||
                                            (!isStart && backupChunk != null && !hasStartedSync) ||
                                            (currentTransactionId != null && currentTransactionId != transactionId)
                                    )

                            Log.d(
                                "DataLayerListenerService",
                                "ignoreUntilStartOrEnd: $ignoreUntilStartOrEnd hasBackupChunk: ${backupChunk != null} isStart: $isStart isLastChunk: $isLastChunk isRetry: $isRetry chunkIndex: $chunkIndex transactionId: $transactionId shouldStop: $shouldStop"
                            )

                            if (!ignoreUntilStartOrEnd && shouldStop && !isRetry) {
                                removeTimeout()
                                removeRetryTimeout()

                                if (isStart) {
                                    // A new transaction supersedes the active one. Reset old state and
                                    // fall through: the start handling below must initialize this sync,
                                    // otherwise its chunks are ignored waiting for a start that was
                                    // already consumed here.
                                    currentTransactionId?.takeIf { it != transactionId }?.let { supersededId ->
                                        incomingBackupProfiles.remove(supersededId)
                                        rememberRejectedBackupTransaction(supersededId)
                                    }
                                    Log.d(
                                        "DataLayerSync",
                                        "Superseding active sync $currentTransactionId with new transaction: $transactionId"
                                    )
                                    clearBackupChunkState()
                                    expectedChunks = 0
                                    hasStartedSync = false
                                    acknowledgedProgressSession.clear(currentTransactionId)
                                    currentTransactionId = null
                                } else {
                                    val intent = Intent(INTENT_ID).apply {
                                        putExtra(APP_BACKUP_FAILED, APP_BACKUP_FAILED)
                                        setPackage(packageName)
                                    }

                                    sendBroadcast(intent)

                                    clearBackupChunkState()
                                    expectedChunks = 0
                                    hasStartedSync = false
                                    acknowledgedProgressSession.clear(currentTransactionId)
                                    currentTransactionId = null

                                    ignoreUntilStartOrEnd = true
                                    return
                                }
                            }

                            var inlineStart: Intent? = null
                            if (isStart) {
                                // Explicit capability negotiation keeps an older phone on local
                                // receipt progress instead of waiting for a channel it lacks.
                                val requestNegotiatedCapability =
                                    acknowledgedProgressSession.isNegotiated(transactionId)
                                acknowledgedProgressSession.begin(
                                    transactionId,
                                    dataMap.getBoolean(
                                        DataLayerPaths.SYNC_PROGRESS_CAPABILITY_KEY,
                                        requestNegotiatedCapability,
                                    ),
                                )
                                DataLayerSyncForegroundHelper.startIfNeeded(this@DataLayerListenerService)
                                notifySyncStarted()
                                if (dataMap.containsKey("chunksCount")) {
                                    expectedChunks = dataMap.getInt("chunksCount", 0)
                                }

                                // If starting a new sync with different transaction ID, clean up old incomplete sync
                                if (hasStartedSync && currentTransactionId != null && currentTransactionId != transactionId) {
                                    Log.d(
                                    "DataLayerSync",
                                    "New sync starting with transaction: $transactionId. Cleaning up old incomplete sync: $currentTransactionId"
                                )
                                // Clean up old incomplete sync state
                                removeTimeout()
                                removeRetryTimeout()
                                clearBackupChunkState()
                                expectedChunks = 0
                                }

                                Log.d(
                                    "DataLayerSync",
                                    "Backup started with expected chunks: $expectedChunks, transactionId: $transactionId"
                                )

                                resetBackupChunkState(transactionId)
                                val batched = dataMap.getBoolean(ProfileInventoryBatch.KEY, false)
                                if (batched && transactionId != null) {
                                    WearVerification.clear()
                                    followUpTransactions.remember(transactionId, dataMap.getBoolean("hasFollowUp", false))
                                }
                                if (transactionId != null && dataMap.getBoolean(DataLayerPaths.SYNC_RECEIPT_CLOCK_KEY, false)) {
                                    synchronized(syncProgressDispatchLock) {
                                        syncProgressEchoStateByTransaction[transactionId] = SyncProgressEchoState(useReceiptClock = true)
                                    }
                                }
                                headlessBackupId = transactionId?.takeUnless {
                                    dataMap.getBoolean(DataLayerPaths.SYNC_PHASE_DISPLAY_KEY, true)
                                }
                                syncRequestStartDeadline.onBackupStarted()
                                hasStartedSync = true
                                ignoreUntilStartOrEnd = false
                                currentTransactionId = transactionId

                                // Send backup start broadcast (may be duplicate if sync request already triggered it, but that's okay)
                                val intent = Intent(INTENT_ID).apply {
                                    putExtra(APP_BACKUP_START_JSON, APP_BACKUP_START_JSON)
                                    putExtra(APP_BACKUP_START_ACCEPTED, true)
                                    putExtra(ProfileInventoryBatch.KEY, batched)
                                    putExtra(TRANSACTION_ID, transactionId)
                                    putExtra(
                                        APP_BACKUP_ACKNOWLEDGED_PROGRESS,
                                        acknowledgedProgressSession.isNegotiated(transactionId),
                                    )
                                    incomingBackupProfiles[transactionId]?.let { profile ->
                                        putExtra(PROFILE_ID_KEY, profile.id)
                                        putExtra(PROFILE_NAME_KEY, syncProfileLabel(
                                            profile.name, dataMap.getString(SYNC_PROFILE_POSITION_KEY),
                                        ))
                                    }
                                    putExtra(
                                        APP_BACKUP_MORE_COMING,
                                        followUpTransactions.hasFollowUp(transactionId)
                                    )
                                }.apply { setPackage(packageName) }
                                // A one-packet start already contains the entire transfer. Publish
                                // only after accepting the chunk, not a fictitious zero followed by
                                // 100% that the two Compose frame clocks can sample differently.
                                if (backupChunk != null && expectedChunks == 1 && chunkIndex == 0 && isLastChunk) {
                                    inlineStart = intent
                                } else {
                                    sendBroadcast(intent)
                                    if (transactionId != null && transactionId != headlessBackupId &&
                                        acknowledgedProgressSession.isNegotiated(transactionId)) {
                                        enqueueSyncProgress(transactionId, 0f)
                                    }
                                }

                                removeTimeout()
                                removeRetryTimeout()
                                // Post initial timeout based on expected chunks (fallback to 1)
                                postTimeout(maxOf(expectedChunks, 1))
                            }

                            if (backupChunk != null && (!ignoreUntilStartOrEnd || isRetry)) {
                                // Extend timeout dynamically based on remaining chunks
                                removeTimeout()
                                val chunkTransactionId = transactionId ?: currentTransactionId
                                val remainingChunks =
                                    expectedChunks - receivedBackupChunkCount(chunkTransactionId)
                                postTimeout(maxOf(remainingChunks, 1)) // At least 1 to ensure timeout is set
                                if (isRetry) {
                                    removeRetryTimeout()
                                    postRetryTimeout(maxOf(expectedChunks, 1))
                                }

                                // Handle chunk with index
                                if (chunkIndex >= 0) {
                                    storeReceivedBackupChunk(
                                        chunkTransactionId,
                                        chunkIndex,
                                        backupChunk,
                                    )
                                    Log.d(
                                        "DataLayerSync",
                                        "Received chunk at index $chunkIndex. Total chunks: " +
                                            "${receivedBackupChunkCount(chunkTransactionId)}, " +
                                            "expected: $expectedChunks, isRetry: $isRetry"
                                    )
                                } else {
                                    // Fallback for backwards compatibility - should not happen with new implementation
                                    Log.w(
                                        "DataLayerSync",
                                        "Received chunk without index! Falling back to append behavior."
                                    )
                                    storeReceivedBackupChunk(
                                        chunkTransactionId,
                                        nextBackupChunkIndex(chunkTransactionId),
                                        backupChunk,
                                    )
                                }

                                val progress =
                                    receivedBackupChunkCount(chunkTransactionId).toFloat() /
                                        expectedChunks

                                inlineStart?.let { start ->
                                    sendBroadcast(start.putExtra(APP_BACKUP_START_FRACTION, progress))
                                }
                                if (chunkTransactionId != null &&
                                    acknowledgedProgressSession.isNegotiated(chunkTransactionId)) {
                                    // Publish a single receipt for the two displays.
                                    enqueueSyncProgress(chunkTransactionId, progress)
                                } else {
                                    sendBroadcast(Intent(INTENT_ID).apply {
                                        putExtra(APP_BACKUP_PROGRESS_UPDATE, "$progress")
                                        putExtra(APP_BACKUP_LOCAL_RECEIPT, true)
                                        putExtra(APP_BACKUP_PHASE_UPDATE, SyncPhase.TRANSFERRING.name)
                                        putExtra(TRANSACTION_ID, chunkTransactionId)
                                        incomingBackupProfiles[chunkTransactionId]?.let { profile ->
                                            putExtra(PROFILE_ID_KEY, profile.id)
                                            putExtra(PROFILE_NAME_KEY, profile.name)
                                        }
                                        setPackage(packageName)
                                    })
                                }
                            }

                            if (isLastChunk || isLastRetryChunk) {
                                Log.d(
                                    "DataLayerSync",
                                    "Received last backup chunk (isLastChunk: $isLastChunk, " +
                                        "isLastRetryChunk: $isLastRetryChunk). Total chunks received: " +
                                        "${receivedBackupChunkCount(transactionId ?: currentTransactionId)}, " +
                                        "expected: $expectedChunks"
                                )
                                if (!ignoreUntilStartOrEnd) {
                                    removeTimeout()

                                    val processingIntent = Intent(INTENT_ID).apply {
                                        putExtra(APP_BACKUP_PROGRESS_UPDATE, "1.0")
                                        putExtra(
                                            APP_BACKUP_PHASE_UPDATE,
                                            SyncPhase.PROCESSING.name
                                        )
                                        putExtra(TRANSACTION_ID, transactionId)
                                        incomingBackupProfiles[transactionId]?.let { profile ->
                                            putExtra(PROFILE_ID_KEY, profile.id)
                                            putExtra(PROFILE_NAME_KEY, profile.name)
                                        }
                                        setPackage(packageName)
                                    }
                                    DataLayerSyncSession.backupProcessingJob =
                                        DataLayerSyncSession.scope.launch(Dispatchers.IO) {
                                        // Snapshot the transaction's transfer state so a superseding
                                        // sync resetting it mid-processing cannot corrupt validation
                                        // or chunk combination.
                                        val processingChunks = snapshotBackupChunks(transactionId)
                                        val processingReceivedIndices =
                                            snapshotReceivedBackupChunkIndices(transactionId)
                                        val processingExpectedChunks = expectedChunks
                                        activeProcessingTransactionId = transactionId
                                        var processingStep = "initialization"
                                        try {
                                            val pendingProgress = synchronized(syncProgressDispatchLock) {
                                                syncProgressDispatchJob
                                            }
                                            pendingProgress?.join()
                                            sendBroadcast(processingIntent)
                                            transactionId?.let { tid ->
                                                if (tid == headlessBackupId) {
                                                    Log.d("DataLayerSync", "Processing profile push without phone display gate: $tid")
                                                    return@let
                                                }
                                                publishProcessingPhase(tid)
                                            }
                                            processingStep = "validating chunks"
                                            
                                            // Log chunk reception details
                                            val chunkReceptionStartTime = System.currentTimeMillis()
                                            val receivedIndicesList = processingReceivedIndices.sorted()
                                            Log.d(
                                                "DataLayerSync",
                                                "Chunk validation for transaction: $transactionId - Expected: $processingExpectedChunks, Received: ${processingChunks.size}, Received indices: $receivedIndicesList"
                                            )
                                            
                                            // Check connection state during validation - fail fast if disconnected
                                            val isConnected = checkConnectionDuringSync(transactionId)
                                            if (!isConnected) {
                                                throw IllegalStateException("Connection lost during chunk validation for transaction: $transactionId")
                                            }

                                            // Validate that all expected chunks are present
                                            val missingIndices = mutableListOf<Int>()
                                            for (i in 0 until processingExpectedChunks) {
                                                if (i !in processingReceivedIndices) {
                                                    missingIndices.add(i)
                                                }
                                            }
                                            
                                            // Log timing information
                                            val validationTime = System.currentTimeMillis() - chunkReceptionStartTime
                                            Log.d(
                                                "DataLayerSync",
                                                "Chunk validation completed in ${validationTime}ms for transaction: $transactionId"
                                            )

                                            if (missingIndices.isNotEmpty()) {
                                                Log.e(
                                                    "DataLayerSync",
                                                    "Validation failed: Missing chunks. Expected: $processingExpectedChunks, Received: ${processingChunks.size}, Missing indices: $missingIndices, Validation time: ${validationTime}ms"
                                                )
                                                // Log chunk delivery metrics
                                                val deliveryRate = (processingChunks.size.toFloat() / processingExpectedChunks * 100).toInt()
                                                Log.e(
                                                    "DataLayerSync",
                                                    "Chunk delivery metrics - Delivery rate: $deliveryRate%, Missing: ${missingIndices.size}, Transaction: $transactionId"
                                                )

                                                // Send SYNC_ERROR with missing chunk information
                                                transactionId?.let { tid ->
                                                    try {
                                                        val errorMessage =
                                                            "MISSING_CHUNKS: Expected $processingExpectedChunks chunks, received ${processingChunks.size}. Missing indices: $missingIndices"
                                                        Log.e(
                                                            "DataLayerSync",
                                                            "Sending SYNC_ERROR for transaction: $tid due to missing chunks"
                                                        )
                                                        val errorPath = DataLayerPaths.buildPath(
                                                            DataLayerPaths.SYNC_ERROR_PREFIX,
                                                            tid
                                                        )
                                                        val errorDataMapRequest =
                                                            PutDataMapRequest.create(errorPath)
                                                        errorDataMapRequest.dataMap.putString(
                                                            "transactionId",
                                                            tid
                                                        )
                                                        errorDataMapRequest.dataMap.putString(
                                                            "errorMessage",
                                                            errorMessage
                                                        )
                                                        errorDataMapRequest.dataMap.putString(
                                                            "timestamp",
                                                            System.currentTimeMillis().toString()
                                                        )

                                                        val errorRequest =
                                                            errorDataMapRequest.asPutDataRequest()
                                                                .setUrgent()
                                                        val task =
                                                            dataClient.putDataItem(errorRequest)
                                                        Tasks.await(task)
                                                        Log.e(
                                                            "DataLayerSync",
                                                            "Successfully sent SYNC_ERROR for transaction: $tid"
                                                        )
                                                    } catch (sendErrorException: Exception) {
                                                        Log.e(
                                                            "DataLayerSync",
                                                            "Failed to send SYNC_ERROR for transaction: $tid",
                                                            sendErrorException
                                                        )
                                                    }
                                                }

                                                // Don't clear chunk state yet - may receive retry chunks
                                                // Don't send APP_BACKUP_FAILED - keep syncing screen visible for retry
                                                removeRetryTimeout()
                                                postRetryTimeout(maxOf(processingExpectedChunks, 1))
                                                return@launch
                                            }

                                            // Check connection again before processing - fail fast if disconnected
                                            val isConnectedBeforeProcessing = checkConnectionDuringSync(transactionId)
                                            if (!isConnectedBeforeProcessing) {
                                                throw IllegalStateException("Connection lost before processing for transaction: $transactionId")
                                            }
                                            
                                            // All chunks present - proceed with processing
                                            processingStep = "combining chunks"
                                            Log.d(
                                                "DataLayerSync",
                                                "All chunks validated. Combining ${processingChunks.size} chunks for transaction: $transactionId"
                                            )

                                            // Combine chunks in index order
                                            val sortedChunks =
                                                (0 until processingExpectedChunks).mapNotNull { index ->
                                                    processingChunks[index]
                                                }

                                            if (sortedChunks.size != processingExpectedChunks) {
                                                throw IllegalStateException("Expected $processingExpectedChunks chunks but only ${sortedChunks.size} found after validation")
                                            }

                                            processingStep = "parsing JSON backup"
                                            // Gzip ISIZE is a conservative upper bound for the UTF-8 character count.
                                            // It only sizes the deadline; the decoder still reads through the CRC trailer.
                                            val footer = sortedChunks.takeLast(2).flatMap { it.takeLast(4) }.takeLast(4)
                                            require(footer.size == 4)
                                            val uncompressedBytes = footer.foldRight(0L) { byte, size ->
                                                (size shl 8) or (byte.toLong() and 255)
                                            }
                                            postProcessingTimeout(uncompressedBytes.coerceAtMost(Int.MAX_VALUE.toLong()).toInt())
                                            val stream = java.io.SequenceInputStream(
                                                java.util.Collections.enumeration(sortedChunks.map { it.inputStream() })
                                            )
                                            val parseStart = android.os.SystemClock.elapsedRealtime()
                                            val pinnedProfile = transactionId?.let(incomingBackupProfiles::get)
                                            val body = SharedStoreTransfer.open(stream, pinnedProfile?.id)
                                            val wireBackup = body.readBackup().normalizedWorkoutHistories()
                                            Log.d("DataLayerSync", "applyTiming decode ${android.os.SystemClock.elapsedRealtime() - parseStart}ms " +
                                                "sharedReference=${body.referencesSharedStore} tx=$transactionId")
                                            val targetProfileId = if (pinnedProfile != null) {
                                                val backupProfileName = wireBackup.ProfileName
                                                require(wireBackup.ProfileId == null || wireBackup.ProfileId == pinnedProfile.id) {
                                                    "Backup body profile ID does not match the transaction start"
                                                }
                                                require(backupProfileName == null ||
                                                    backupProfileName.trim() == pinnedProfile.name
                                                ) { "Backup body profile name does not match the transaction start" }
                                                pinnedProfile.id
                                            } else {
                                                Profiles.ensureIncomingBackupProfile(
                                                    this@DataLayerListenerService,
                                                    wireBackup.ProfileId,
                                                    wireBackup.ProfileName,
                                                ) ?: error("Backup profile ID/name is missing or invalid")
                                            }
                                            Log.d(
                                                "DataLayerSync",
                                                "Applying backup tx=$transactionId to profile=$targetProfileId " +
                                                    "activeProfile=${Profiles.activeProfileId(this@DataLayerListenerService)}",
                                            )
                                            val targetDatabase = AppDatabase.getDatabase(
                                                this@DataLayerListenerService,
                                                targetProfileId,
                                            )
                                            val targetWorkoutHistoryDao = targetDatabase.workoutHistoryDao()
                                            val targetExerciseInfoDao = targetDatabase.exerciseInfoDao()
                                            val targetWorkoutRecordDao = targetDatabase.workoutRecordDao()
                                            val targetWorkoutStoreRepository = WorkoutStoreRepository(
                                                Profiles.directory(this@DataLayerListenerService, targetProfileId),
                                                filesDir,
                                            )

                                            CompletionSyncMutex.mutex.withLock {
                                            processingStep = "validating workout sync snapshot"
                                            val sections = body.sections
                                            val appBackup = body.references?.let { refs ->
                                                require(wireBackup.ProfileId == targetProfileId && pinnedProfile != null)
                                                require(wireBackup.SyncSenderId != null && wireBackup.SyncGeneration != null)
                                                require(wireBackup.IncludeWorkoutStore != false)
                                                targetDatabase.withTransaction {
                                                    val verified = sections?.verify(targetDatabase, wireBackup) ?: wireBackup
                                                    refs.verify(targetDatabase, verified)
                                                    verified
                                                }
                                            } ?: wireBackup
                                            if (sections != null) Log.d("DataLayerSync",
                                                "Reused sections info=${sections.exerciseInfos} schedules=${sections.schedules} records=${sections.records}")
                                            val restore = appBackup.PendingHistoryRestore
                                            if (restore != null) {
                                                require(body.references == null && pinnedProfile?.id == targetProfileId &&
                                                    appBackup.ProfileId == targetProfileId && pinnedProfile.payloadDigest != null)
                                            }
                                            val payloadHasWorkoutStore = appBackup.IncludeWorkoutStore != false
                                            val previousFence = targetWorkoutHistoryDao.getIncomingSyncFence()
                                            val phoneHistoryIds = appBackup.PhoneCompletedHistoryIds?.toSet()
                                            val phoneDigests = appBackup.PhoneCompletedHistoryDigests
                                            val phoneSamplelessDigests = appBackup.PhoneCompletedHistorySamplelessDigests
                                            val phoneSampleComponents = appBackup.PhoneCompletedHistorySampleComponents
                                            val deletedHistoryIds = appBackup.PhoneDeletedHistoryIds?.toSet().orEmpty()
                                            require(phoneDigests == null || phoneHistoryIds != null &&
                                                phoneDigests.keys == phoneHistoryIds.map { it.toString() }.toSet()) {
                                                "Phone history content inventory is incomplete"
                                            }
                                            require(phoneSamplelessDigests == null || phoneHistoryIds != null &&
                                                phoneSamplelessDigests.keys == phoneHistoryIds.map { it.toString() }.toSet()) {
                                                "Phone sampleless history inventory is incomplete"
                                            }
                                            require(phoneSampleComponents == null || phoneHistoryIds != null &&
                                                phoneSampleComponents.keys == phoneHistoryIds.map { it.toString() }.toSet()) {
                                                "Phone sample component inventory is incomplete"
                                            }
                                            require(phoneHistoryIds == null || phoneHistoryIds.intersect(deletedHistoryIds).isEmpty()) {
                                                "Phone history inventory contains deleted sessions"
                                            }
                                            require(appBackup.WorkoutHistories.none { it.id in deletedHistoryIds }) {
                                                "Phone backup contains deleted sessions"
                                            }
                                            for (id in deletedHistoryIds) {
                                                val local = targetWorkoutHistoryDao.getWorkoutHistoryById(id)
                                                require(local == null || local.isDone) {
                                                    "Cannot delete an incomplete local workout"
                                                }
                                            }
                                            val pendingJournal = targetWorkoutHistoryDao.getCompletionSyncJournal()
                                                .filterNot { it.historyId in deletedHistoryIds }
                                            val senderRetired = appBackup.SyncSenderId?.let { targetWorkoutHistoryDao.isRetiredSyncSender(it) } ?: false
                                            if (appBackup.SyncSenderId == null && appBackup.SyncGeneration == null) {
                                                check(targetWorkoutHistoryDao.getCompletedWorkoutHistoryIds().isEmpty()) {
                                                    "Legacy sync cannot safely replace watch workout history"
                                                }
                                            }
                                            val incomingHistoryIds = appBackup.WorkoutHistories.mapTo(mutableSetOf()) { it.id }
                                            val orphanIds = targetWorkoutHistoryDao.getOrphanedCompletionIds().toSet()
                                            val restoringOrphans = appBackup.WorkoutHistories
                                                .filter { it.isDone && it.id in orphanIds && it.id !in deletedHistoryIds }
                                                .associate { it.id to it.workoutId }
                                            var phoneHistoryNotFullyApplied = false
                                            var journalIds = emptyList<UUID>()
                                            var journalRetained = false
                                            require(!body.referencesSharedStore || payloadHasWorkoutStore)
                                            val reference = ValidatedStoreReference.prepare(
                                                this@DataLayerListenerService, body, appBackup,
                                                previousFence, pendingJournal, senderRetired,
                                            )
                                            val beforeFiles = SyncProof.files(applicationContext, targetProfileId)
                                            val reusedStore = targetWorkoutStoreRepository.applySyncSnapshot(
                                                reference, hasFollowUp = followUpTransactions.hasFollowUp(transactionId),
                                            ) { currentStore ->
                                                val incoming = if (payloadHasWorkoutStore) body.resolve(currentStore, appBackup.WorkoutStore) else null
                                                val reconciliation = reconcileIncomingCompletionSync(
                                                    previousFence, appBackup.SyncSenderId, appBackup.SyncGeneration,
                                                    pendingJournal, currentStore, incoming, incomingHistoryIds,
                                                    senderRetired, appBackup.SetHistories, restoringOrphans,
                                                )
                                                journalIds = reconciliation.journalIds
                                                journalRetained = reconciliation.retainedPendingJournal
                                                if (incoming == null) return@applySyncSnapshot null
                                                processingStep = "saving workout store"
                                                restoreExerciseMovementBackups(
                                                    context = this@DataLayerListenerService,
                                                    movementBackups = appBackup.ExerciseMovements.orEmpty()
                                                )
                                                val resolved = reconciliation.storeToApply ?: incoming
                                                requireExerciseMovementPayloads(this@DataLayerListenerService, resolved)
                                                resolved
                                            }
                                            Log.d("DataLayerSync", "applyTiming decoded+store ${android.os.SystemClock.elapsedRealtime() - parseStart}ms reusedStore=$reusedStore tx=$transactionId")
                                            val stableFiles = beforeFiles?.takeIf {
                                                it == SyncProof.files(applicationContext, targetProfileId)
                                            }
                                            processingStep = "database operations"
                                            runBlocking {
                                                var applyLap = System.currentTimeMillis()
                                                fun lap(name: String) {
                                                    val now = System.currentTimeMillis()
                                                    Log.d("DataLayerSync", "applyTiming $name ${now - applyLap}ms")
                                                    applyLap = now
                                                }
                                                // Single DB transaction: parallel scope jobs could leave readers
                                                // (e.g. deleteOrphanedRecords) not seeing workout_history rows yet, which
                                                // wiped all workout_record rows and hid Resume on Wear.
                                                withContext(NonCancellable) {
                                                    targetDatabase.withTransaction {
                                                        sections?.verify(targetDatabase, wireBackup)
                                                        val snapshot = if (body.references != null) {
                                                            HistorySyncSnapshot.forMerge(targetDatabase, appBackup)
                                                        } else HistorySyncSnapshot.load(targetDatabase)
                                                        val proofs = snapshot.proofs
                                                        lap("history snapshot (cached=${snapshot.reused}/${proofs.size})")
                                                        val protectedIds = mutableSetOf<UUID>()
                                                        for ((id, proof) in proofs) {
                                                            val uuid = UUID.fromString(id)
                                                            if (uuid !in deletedHistoryIds && !proof.coveredBy(
                                                                    phoneDigests?.get(id), phoneSamplelessDigests?.get(id),
                                                                    phoneSampleComponents?.get(id),
                                                                )
                                                            ) protectedIds.add(uuid)
                                                        }
                                                        val replacements = com.gabstra.myworkoutassistant.sync.restoredHistoryReplacements(
                                                            targetDatabase, appBackup, snapshot, protectedIds,
                                                        )
                                                        protectedIds.removeAll(replacements)
                                                        mergeIncomingWorkoutHistory(targetDatabase, appBackup, protectedIds, snapshot, replacements)
                                                        if (restore != null) {
                                                            val merged = HistorySyncSnapshot.load(targetDatabase)
                                                            for (id in restore.ids) {
                                                                val key = id.toString()
                                                                if (merged.proofs[key]?.coveredBy(phoneDigests?.get(key),
                                                                        phoneSamplelessDigests?.get(key), phoneSampleComponents?.get(key)) != true
                                                                ) protectedIds.add(id)
                                                            }
                                                        }
                                                        phoneHistoryNotFullyApplied = phoneHistoryWasNotFullyApplied(
                                                            protectedIds, incomingHistoryIds, phoneHistoryIds,
                                                        )
                                                        if (deletedHistoryIds.isNotEmpty()) {
                                                            val deleted = deletedHistoryIds.toList()
                                                            for (id in deleted) {
                                                                val local = targetWorkoutHistoryDao.getWorkoutHistoryById(id)
                                                                require(local == null || local.isDone) { "Cannot delete an incomplete local workout" }
                                                            }
                                                            targetWorkoutHistoryDao.insertDeletionTombstones(
                                                                deleted.map(::WorkoutHistoryDeletion)
                                                            )
                                                            targetWorkoutHistoryDao.deleteHistoriesByIds(deleted)
                                                            targetWorkoutHistoryDao.deleteCompletionSyncJournal(deleted)
                                                        }
                                                        if (phoneHistoryIds != null) {
                                                            val missing = protectedIds.filter { id -> id !in phoneHistoryIds || phoneDigests != null }
                                                            if (missing.isNotEmpty()) HistoricalHistoryRecoveryQueue.enqueue(
                                                                this@DataLayerListenerService, targetProfileId, missing
                                                            )
                                                        }
                                                        lap("histories+sets+progressions")

                                                        if (sections?.exerciseInfos != true) {
                                                            targetExerciseInfoDao.insertAllWithVersionCheck(
                                                                *appBackup.ExerciseInfos.toTypedArray()
                                                            )
                                                        }
                                                        lap("exerciseInfos")

                                                        if (sections?.schedules != true) {
                                                            applySchedules(
                                                                targetDatabase, appBackup.WorkoutSchedules,
                                                                targetProfileId == Profiles.activeProfileId(applicationContext),
                                                            )
                                                        }
                                                        lap("schedules")
                                                        // A phone backup is not proof that watch-only histories
                                                        // reached the phone. Keep local history until an explicit,
                                                        // acknowledged retention protocol can safely remove it.
                                                        mergeIncomingWorkoutRecords(
                                                            appBackup,
                                                            targetWorkoutHistoryDao,
                                                            targetWorkoutRecordDao,
                                                        )
                                                        lap("mergeRecords")
                                                        targetWorkoutRecordDao.deleteOrphanedRecords()
                                                        lap("deleteOrphaned")
                                                        reconcileActiveRecordsWithHistories(
                                                            targetWorkoutHistoryDao,
                                                            targetWorkoutRecordDao,
                                                        )
                                                        for ((id, workoutId) in restoringOrphans) {
                                                            val restored = targetWorkoutHistoryDao.getWorkoutHistoryById(id)
                                                            check(restored?.isDone == true && restored.workoutId == workoutId) {
                                                                "Completed workout was not restored; retaining sync journal"
                                                            }
                                                        }
                                                        // Catch changes since the handshake, including child reparenting
                                                        // by this merge. A failed proof rolls back the entire DB apply.
                                                        body.references?.verify(targetDatabase, appBackup)
                                                        val acknowledgedJournalIds = journalIds.filterNot { it in protectedIds }
                                                        if (acknowledgedJournalIds.isNotEmpty() && !journalRetained) targetWorkoutHistoryDao.deleteCompletionSyncJournal(acknowledgedJournalIds)
                                                        if (appBackup.SyncSenderId != null && appBackup.SyncGeneration != null) {
                                                            if (previousFence != null && previousFence.sender != appBackup.SyncSenderId) {
                                                                targetWorkoutHistoryDao.retireSyncSender(RetiredSyncSender(previousFence.sender))
                                                            }
                                                            targetWorkoutHistoryDao.saveIncomingSyncFence(
                                                                IncomingSyncFence(sender = requireNotNull(appBackup.SyncSenderId), generation = requireNotNull(appBackup.SyncGeneration))
                                                            )
                                                            val digest = pinnedProfile?.payloadDigest
                                                            if (stableFiles != null && digest != null &&
                                                                payloadHasWorkoutStore && !phoneHistoryNotFullyApplied && !journalRetained
                                                            ) {
                                                                SyncProof.applied(
                                                                    targetDatabase.openHelper.writableDatabase,
                                                                    SyncProof.Receipt(
                                                                        targetProfileId, requireNotNull(appBackup.SyncSenderId),
                                                                        requireNotNull(appBackup.SyncGeneration), digest,
                                                                        transactionId, WatchInstallIdentity.get(applicationContext),
                                                                    ),
                                                                    stableFiles,
                                                                )
                                                            }
                                                        }
                                                    }
                                                    lap("reconcile+commit")
                                                }
                                                if (restore != null && !phoneHistoryNotFullyApplied && !journalRetained) {
                                                    HistoricalHistoryRecoveryQueue.removeDeleted(
                                                        this@DataLayerListenerService, targetProfileId, restore.ids
                                                    )
                                                }
                                                if (deletedHistoryIds.isNotEmpty()) {
                                                    HistoricalHistoryRecoveryQueue.removeDeleted(
                                                        this@DataLayerListenerService, targetProfileId, deletedHistoryIds
                                                    )
                                                    // The older queue is keyed only by UUID, not profile. Do not
                                                    // discard an entry that still belongs to another profile.
                                                    val owned = Profiles.profiles(this@DataLayerListenerService).flatMap { profile ->
                                                        AppDatabase.getDatabase(this@DataLayerListenerService, profile.id)
                                                            .workoutHistoryDao().getWorkoutHistoryIndex().map { it.id }
                                                    }.toSet()
                                                    val unowned = deletedHistoryIds.filterNot { it in owned }
                                                    PendingWorkoutHistorySyncTracker.dequeue(this@DataLayerListenerService, unowned)
                                                }
                                                if (HistoricalHistoryRecoveryQueue.pending(this@DataLayerListenerService).isNotEmpty()) {
                                                    HistoricalHistoryRecoveryWorker.enqueue(this@DataLayerListenerService)
                                                }

                                                WorkoutAlarmScheduler(applicationContext).reconcilePending(targetDatabase)
                                                lap("reconcileAlarms")

                                                val moreTransactionsFollow =
                                                    followUpTransactions.hasFollowUp(transactionId)
                                                val legacyAppInForeground = MyApplication.isAppInForeground()
                                                val processLifecycleState =
                                                    ProcessLifecycleOwner.get().lifecycle.currentState
                                                val shouldPostSyncCompleteNotification =
                                                    !moreTransactionsFollow &&
                                                        !processLifecycleState.isAtLeast(Lifecycle.State.RESUMED)
                                                Log.d(
                                                    TAG,
                                                    "syncCompleteNotification policy show=$shouldPostSyncCompleteNotification " +
                                                        "moreTransactionsFollow=$moreTransactionsFollow " +
                                                        "legacyAppInForeground=$legacyAppInForeground " +
                                                        "processLifecycleState=$processLifecycleState tx=$transactionId"
                                                )
                                                removeTimeout()
                                                if (!moreTransactionsFollow) {
                                                    clearSyncInProgressNotification()
                                                }
                                                if (shouldPostSyncCompleteNotification) {
                                                    showSyncCompleteNotification(this@DataLayerListenerService)
                                                }

                                                // Send completion acknowledgment
                                                val completionPublished = transactionId?.let { tid ->
                                                    try {
                                                        Log.d(
                                                            "DataLayerSync",
                                                            "Preparing to send SYNC_COMPLETE for transaction: $tid (backup processed)"
                                                        )
                                                        val completePath = DataLayerPaths.buildPath(
                                                            DataLayerPaths.SYNC_COMPLETE_PREFIX,
                                                            tid
                                                        )
                                                        val completeDataMapRequest =
                                                            PutDataMapRequest.create(completePath)
                                                        completeDataMapRequest.dataMap.putString(
                                                            "transactionId",
                                                            tid
                                                        )
                                                        val timestamp =
                                                            System.currentTimeMillis().toString()
                                                        completeDataMapRequest.dataMap.putString(
                                                            "timestamp",
                                                            timestamp
                                                        )
                                                        completeDataMapRequest.dataMap.putFloat(
                                                            "progress",
                                                            1f
                                                        )
                                                        completeDataMapRequest.dataMap.putBoolean(
                                                            "moreComing",
                                                            moreTransactionsFollow
                                                        )
                                                        completeDataMapRequest.dataMap.putString(
                                                            "phase",
                                                            SyncPhase.COMPLETED.name
                                                        )
                                                        // Attest which exact payload this watch
                                                        // applied, for which install, so the phone
                                                        // can record a device-bound confirmation.
                                                        completeDataMapRequest.dataMap.putString(
                                                            WATCH_INSTALL_ID_KEY,
                                                            WatchInstallIdentity.get(this@DataLayerListenerService),
                                                        )
                                                        completeDataMapRequest.dataMap.putString(
                                                            SYNC_OUTCOME_KEY,
                                                            if (phoneHistoryNotFullyApplied || journalRetained) SYNC_OUTCOME_PARTIAL else SYNC_OUTCOME_APPLIED,
                                                        )
                                                        if (restore != null && !phoneHistoryNotFullyApplied && !journalRetained) {
                                                            completeDataMapRequest.dataMap.putString(
                                                                com.gabstra.myworkoutassistant.shared.HistoryRestore.RECEIPT_KEY,
                                                                restore.token.toString(),
                                                            )
                                                        }
                                                        (pinnedProfile?.payloadDigest)?.let { digest ->
                                                            completeDataMapRequest.dataMap.putString(
                                                                PAYLOAD_DIGEST_KEY,
                                                                digest,
                                                            )
                                                        }
                                                        (pinnedProfile?.id ?: appBackup.ProfileId)?.let { profile ->
                                                            completeDataMapRequest.dataMap.putString(
                                                                PROFILE_ID_KEY,
                                                                profile,
                                                            )
                                                        }
                                                        appBackup.SyncSenderId?.let { sender ->
                                                            completeDataMapRequest.dataMap.putString(
                                                                SYNC_SENDER_ID_KEY,
                                                                sender,
                                                            )
                                                        }
                                                        appBackup.SyncGeneration?.let { generation ->
                                                            completeDataMapRequest.dataMap.putLong(
                                                                SYNC_GENERATION_KEY,
                                                                generation,
                                                            )
                                                        }

                                                        val completeRequest =
                                                            completeDataMapRequest.asPutDataRequest()
                                                                .setUrgent()
                                                        Log.d(
                                                            "DataLayerSync",
                                                            "Sending SYNC_COMPLETE for transaction: $tid, timestamp: $timestamp"
                                                        )
                                                        Tasks.await(
                                                            dataClient.putDataItem(completeRequest)
                                                        )
                                                        Log.d(
                                                            "DataLayerSync",
                                                            "Successfully sent SYNC_COMPLETE for transaction: $tid (backup)"
                                                        )
                                                        SyncAckHoldGate.recordCompletion(
                                                            this@DataLayerListenerService,
                                                            tid,
                                                        )
                                                        true
                                                    } catch (exception: Exception) {
                                                        Log.e(
                                                            "DataLayerSync",
                                                            "Failed to send SYNC_COMPLETE for transaction: $tid",
                                                            exception
                                                        )
                                                        false
                                                    }
                                                } ?: false

                                                check(completionPublished) {
                                                    "Failed to publish SYNC_COMPLETE for transaction: $transactionId"
                                                }

                                                // Dismiss the Wear sync screen only after the processed-data
                                                // acknowledgment has been successfully published to the phone.
                                                syncRequestStartDeadline.cancel(transactionId)
                                                followUpTransactions.consume(transactionId)
                                                acknowledgedProgressSession.clear(transactionId)
                                                val intent = Intent(INTENT_ID).apply {
                                                    putExtra(APP_BACKUP_END_JSON, APP_BACKUP_END_JSON)
                                                    putExtra(APP_BACKUP_MORE_COMING, moreTransactionsFollow)
                                                    putExtra(TRANSACTION_ID, transactionId)
                                                    setPackage(packageName)
                                                }
                                                sendBroadcast(intent)
                                                Log.d(
                                                    "DataLayerSync",
                                                    "Backup completion acknowledged and broadcast sent for transaction: $transactionId"
                                                )

                                                markTransactionCompleted(transactionId)
                                                // Only clear if this transaction is still the active one;
                                                // a superseding sync owns the shared state now.
                                                if (currentTransactionId == transactionId) {
                                                    clearBackupChunkState()
                                                    expectedChunks = 0
                                                    hasStartedSync = false
                                                    ignoreUntilStartOrEnd = false
                                                    acknowledgedProgressSession.clear(transactionId)
                                                    currentTransactionId = null
                                                }
                                                removeRetryTimeout()
                                            }
                                            } // completion/sync serialization
                                        } catch (exception: Exception) {
                                            // Build comprehensive error message
                                            val exceptionClassName = exception.javaClass.simpleName
                                            val exceptionMessage = exception.message

                                            // Build error message with safe length limit (DataMap has ~100KB limit, but keep errors reasonable)
                                            val fullErrorMessage = when {
                                                exceptionMessage != null && exceptionMessage.isNotEmpty() -> {
                                                    "$exceptionClassName at $processingStep: $exceptionMessage"
                                                }

                                                else -> {
                                                    "$exceptionClassName at $processingStep: Unknown error processing backup"
                                                }
                                            }

                                            // Truncate if too long (keep under 1000 chars to be safe, leaving room for other DataMap fields)
                                            val errorMessage = if (fullErrorMessage.length > 1000) {
                                                fullErrorMessage.take(997) + "..."
                                            } else {
                                                fullErrorMessage
                                            }

                                            Log.e(
                                                "DataLayerSync",
                                                "Error processing backup at step: $processingStep",
                                                exception
                                            )
                                            Log.e(
                                                "DataLayerSync",
                                                "Exception type: $exceptionClassName, message: $exceptionMessage"
                                            )
                                            Log.e(
                                                "DataLayerSync",
                                                "Full error message to send: $fullErrorMessage"
                                            )
                                            Log.e(
                                                "DataLayerSync",
                                                "Truncated error message (if needed): $errorMessage"
                                            )
                                            exception.printStackTrace()

                                            // Log additional context for common error types
                                            when (exception) {
                                                is com.google.gson.JsonSyntaxException -> {
                                                    Log.e(
                                                        "DataLayerSync",
                                                        "JSON parsing error - backup data may be corrupted or incompatible"
                                                    )
                                                    Log.e(
                                                        "DataLayerSync",
                                                        "JSON error details: ${exception.cause?.message ?: "No cause available"}"
                                                    )
                                                }

                                                is java.util.zip.DataFormatException -> {
                                                    Log.e(
                                                        "DataLayerSync",
                                                        "Data decompression error - compressed backup data may be corrupted"
                                                    )
                                                }

                                                is NullPointerException -> {
                                                    Log.e(
                                                        "DataLayerSync",
                                                        "NullPointerException - possible missing data in backup"
                                                    )
                                                    Log.e(
                                                        "DataLayerSync",
                                                        "Stack trace may indicate which field was null"
                                                    )
                                                }

                                                is IllegalStateException -> {
                                                    Log.e(
                                                        "DataLayerSync",
                                                        "IllegalStateException - possible state corruption or invalid data"
                                                    )
                                                }
                                            }

                                            // Send error response back to sender
                                            transactionId?.let { tid ->
                                                try {
                                                    Log.e(
                                                        "DataLayerSync",
                                                        "Sending SYNC_ERROR for transaction: $tid due to backup processing error"
                                                    )
                                                    Log.e(
                                                        "DataLayerSync",
                                                        "Error message being sent: $errorMessage"
                                                    )
                                                    val errorPath = DataLayerPaths.buildPath(
                                                        DataLayerPaths.SYNC_ERROR_PREFIX,
                                                        tid
                                                    )
                                                    val errorDataMapRequest =
                                                        PutDataMapRequest.create(errorPath)
                                                    errorDataMapRequest.dataMap.putString(
                                                        "transactionId",
                                                        tid
                                                    )
                                                    errorDataMapRequest.dataMap.putString(
                                                        "errorMessage",
                                                        errorMessage
                                                    )
                                                    errorDataMapRequest.dataMap.putString(
                                                        "timestamp",
                                                        System.currentTimeMillis().toString()
                                                    )

                                                    val errorRequest =
                                                        errorDataMapRequest.asPutDataRequest()
                                                            .setUrgent()
                                                    val task = dataClient.putDataItem(errorRequest)
                                                    Tasks.await(task)
                                                    Log.e(
                                                        "DataLayerSync",
                                                        "Successfully sent SYNC_ERROR for transaction: $tid"
                                                    )
                                                    Log.e(
                                                        "DataLayerSync",
                                                        "Sent error message: $errorMessage"
                                                    )
                                                } catch (sendErrorException: Exception) {
                                                    Log.e(
                                                        "DataLayerSync",
                                                        "Failed to send SYNC_ERROR for transaction: $tid",
                                                        sendErrorException
                                                    )
                                                    Log.e(
                                                        "DataLayerSync",
                                                        "Original error was: $errorMessage"
                                                    )
                                                }
                                            }

                                            // Clean up state and notify UI of failure
                                            transactionId?.let { failedId ->
                                                incomingBackupProfiles.remove(failedId)
                                                rememberRejectedBackupTransaction(failedId)
                                            }
                                            removeRetryTimeout()
                                            // Only clear if this transaction is still the active one;
                                            // a superseding sync owns the shared state now.
                                            if (currentTransactionId == transactionId) {
                                                clearBackupChunkState()
                                                expectedChunks = 0
                                                hasStartedSync = false
                                                ignoreUntilStartOrEnd = false
                                                acknowledgedProgressSession.clear(transactionId)
                                                currentTransactionId = null
                                            }

                                            // Send broadcast to reset UI state (dismiss loading screen)
                                            val failedIntent = Intent(INTENT_ID).apply {
                                                putExtra(APP_BACKUP_FAILED, APP_BACKUP_FAILED)
                                                setPackage(packageName)
                                            }
                                            sendBroadcast(failedIntent)
                                            Log.d(
                                                "DataLayerSync",
                                                "Sent APP_BACKUP_FAILED broadcast to reset UI state"
                                            )
                                        } finally {
                                            if (activeProcessingTransactionId == transactionId) {
                                                activeProcessingTransactionId = null
                                            }
                                        }
                                    }
                                }
                            }
                        } // End of backup path handling
                    }

                    path == CLEAR_ERROR_LOGS_PATH -> {
                        try {
                            val app = applicationContext as? MyApplication
                            app?.clearErrorLogs()
                            Log.d("DataLayerListenerService", "Error logs cleared from Wear OS")
                        } catch (e: Exception) {
                            Log.e("DataLayerListenerService", "Error clearing error logs", e)
                        }
                    }
                }
            }
        } catch (exception: Exception) {
            exception.printStackTrace()
            Log.e("DataLayerListenerService", "Error processing data", exception)
            cleanupIncompleteSyncState()
        }
    }

    private fun enqueueSyncProgress(
        transactionId: String,
        progress: Float,
    ) {
        // The watch UI only displays whole percent, so echoing more often than a
        // percent change is pure Data Layer/broadcast cost on a weak CPU.
        val percent = SyncPhase.TRANSFERRING.transferPercent(progress) ?: return
        synchronized(syncProgressDispatchLock) {
            val state = syncProgressEchoStateByTransaction.getOrPut(transactionId) {
                SyncProgressEchoState()
            }
            if (percent <= state.lastEnqueuedPercent) {
                return
            }
            state.lastEnqueuedPercent = percent
            val previous = syncProgressDispatchJob
            syncProgressDispatchJob = DataLayerSyncSession.scope.launch {
                previous?.join()
                publishSyncProgress(transactionId, progress)
            }
        }
    }

    private suspend fun publishSyncProgress(
        transactionId: String,
        progress: Float
    ) {
        val normalizedProgress = progress.coerceIn(0f, 1f)
        synchronized(syncProgressDispatchLock) {
            val previousProgress = lastPublishedProgressByTransaction[transactionId]
            if (previousProgress != null && normalizedProgress <= previousProgress) {
                return
            }
            if (normalizedProgress >= 1f) {
                lastPublishedProgressByTransaction.remove(transactionId)
            } else {
                lastPublishedProgressByTransaction[transactionId] = normalizedProgress
            }
        }

        val progressPath = DataLayerPaths.buildPath(
            DataLayerPaths.SYNC_PROGRESS_PREFIX,
            transactionId
        )
        try {
            val targetNodeIds = connectedNodeIdsForSyncProgress(transactionId)
            check(targetNodeIds.isNotEmpty()) {
                "No phone node available for sync progress transaction $transactionId"
            }
            // The phone-to-watch queue is busy carrying the backup itself. A return echo
            // can trail the actual receipt by several chunks. Schedule from the receiving end.
            val useReceiptClock = synchronized(syncProgressDispatchLock) {
                syncProgressEchoStateByTransaction[transactionId]?.useReceiptClock == true
            }
            val receipt = SyncProgressUpdate(
                SyncPhase.TRANSFERRING, normalizedProgress,
                if (useReceiptClock) System.currentTimeMillis() + SyncProgressUpdate.PRESENTATION_LEAD_MS else null,
            )
            val payload = receipt.toByteArray()
            if (useReceiptClock && normalizedProgress > 0f) {
                DataLayerSyncSession.scope.launch {
                    if (normalizedProgress < 1f) delay(receipt.presentationDelay())
                    if (!acknowledgedProgressSession.isNegotiated(transactionId)) return@launch
                    // A fraction-only event cannot reopen a phase after processing has begun.
                    applicationContext.sendBroadcast(Intent(INTENT_ID).apply {
                        putExtra(TRANSACTION_ID, transactionId)
                        putExtra(APP_BACKUP_PROGRESS_UPDATE, normalizedProgress.toString())
                        setPackage(packageName)
                    })
                }
            }
            targetNodeIds.forEach { nodeId ->
                Tasks.await(
                    Wearable.getMessageClient(this@DataLayerListenerService).sendMessage(
                        nodeId,
                        progressPath,
                        payload
                    )
                )
            }
            Log.d(
                "DataLayerSync",
                "Published acknowledged progress $normalizedProgress for transaction $transactionId " +
                    "to nodes=$targetNodeIds"
            )
        } catch (exception: Exception) {
            Log.w(
                "DataLayerSync",
                "Failed to publish acknowledged progress for transaction $transactionId",
                exception
            )
            // The node set may have changed; re-resolve on the next throttled echo.
            invalidateSyncProgressNodes(transactionId)
        }
    }

    /** Cached for the transaction so each percent echo does not await GMS again. */
    private suspend fun connectedNodeIdsForSyncProgress(transactionId: String): List<String> {
        synchronized(syncProgressDispatchLock) {
            syncProgressEchoStateByTransaction[transactionId]?.connectedNodeIds?.let {
                return it
            }
        }
        val nodeIds = Tasks.await(
            Wearable.getNodeClient(this@DataLayerListenerService).connectedNodes
        ).map { node -> node.id }
        synchronized(syncProgressDispatchLock) {
            syncProgressEchoStateByTransaction.getOrPut(transactionId) {
                SyncProgressEchoState()
            }.connectedNodeIds = nodeIds
        }
        return nodeIds
    }

    private fun invalidateSyncProgressNodes(transactionId: String) {
        synchronized(syncProgressDispatchLock) {
            syncProgressEchoStateByTransaction[transactionId]?.connectedNodeIds = null
        }
    }

    private fun clearSyncProgressState(transactionId: String?) {
        if (transactionId == null) return
        synchronized(syncProgressDispatchLock) {
            syncProgressEchoStateByTransaction.remove(transactionId)
            lastPublishedProgressByTransaction.remove(transactionId)
        }
    }

    private suspend fun mergeIncomingWorkoutRecords(
        appBackup: com.gabstra.myworkoutassistant.shared.AppBackup,
        workoutHistoryDao: WorkoutHistoryDao,
        workoutRecordDao: WorkoutRecordDao,
    ) {
        val existingRecords = workoutRecordDao.getAll()
        val requiredIds = (existingRecords + appBackup.WorkoutRecords)
            .map { it.workoutHistoryId }.distinct()
        val existingHistoriesById = requiredIds.chunked(500)
            .flatMap { workoutHistoryDao.getWorkoutHistoriesByIds(it) }
            .associateBy { it.id }
        val incomingHistoriesById = appBackup.WorkoutHistories.associateBy { it.id }
        val mergedRecords = mergeWorkoutRecordsForBackup(
            existingRecords = existingRecords,
            existingHistoriesById = existingHistoriesById,
            incomingRecords = appBackup.WorkoutRecords,
            incomingHistoriesById = incomingHistoriesById
        )

        require(mergedRecords.distinctBy { it.workoutId }.size == mergedRecords.size)
        val changes = rowChanges(existingRecords, mergedRecords) { it.id }
        // Release all reassigned unique workout keys before inserting either side of a swap.
        changes.removed.forEach { workoutRecordDao.deleteById(it) }
        val existingIds = existingRecords.mapTo(hashSetOf()) { it.id }
        changes.changed.filter { it.id in existingIds }.forEach { workoutRecordDao.deleteById(it.id) }
        if (changes.changed.isNotEmpty()) workoutRecordDao.insertAll(*changes.changed.toTypedArray())
    }

    private suspend fun reconcileActiveRecordsWithHistories(
        workoutHistoryDao: WorkoutHistoryDao,
        workoutRecordDao: WorkoutRecordDao,
    ) {
        workoutRecordDao.getAll().forEach { record ->
            val history = workoutHistoryDao.getWorkoutHistoryById(record.workoutHistoryId) ?: return@forEach
            if (history.isDone) {
                workoutHistoryDao.updateIsDone(history.id, isDone = false)
            }
        }
    }

    private suspend fun inventoryReply(request: ByteArray): ByteArray? = try {
        val entries = ProfileInventoryBatch.decode(request, response = false)
        val known = Profiles.profiles(applicationContext).map { it.id }.toSet()
        require(entries.all { it.profile in known })
        ProfileInventoryBatch.encode(entries.map { entry ->
            val db = AppDatabase.getDatabase(applicationContext, entry.profile)
            db.withTransaction { HistorySyncSnapshot.warm(db) }
            val fresh = IncrementalTransfer.offer(applicationContext, db, sections = true)
            ProfileInventoryBatch.Entry(
                entry.profile, DeltaReplay.advertisedPacket(entry.profile),
                DeltaReplay.offerReply(entry.hint, fresh),
            )
        })
    } catch (e: Exception) {
        if (e is kotlinx.coroutines.CancellationException) throw e
        Log.w(TAG, "Cannot negotiate batch; use per-profile requests", e)
        null
    }

    override fun onDestroy() {
        if (activeService === this) {
            activeService = null
            removeTimeout()
            removeRetryTimeout()
        }
        DataLayerSyncForegroundHelper.stopIfActive(this)
        // Do NOT cancel DataLayerSyncSession here: a re-bind replaces this instance while
        // its backup-processing coroutine and phase-ack deferreds are still live. Those
        // are process-scoped and are cancelled by explicit sync cleanup instead.
        super.onDestroy()
        scope.cancel()
    }

    companion object {
        internal fun receiveProgressAck(app: Context, messageEvent: MessageEvent) {
            val transactionId = DataLayerPaths.parseTransactionId(
                messageEvent.path,
                DataLayerPaths.SYNC_PROGRESS_ACK_PREFIX
            ) ?: return
            val update = SyncProgressUpdate.fromByteArray(messageEvent.data) ?: return
            if (update.phase != SyncPhase.TRANSFERRING) return
            DataLayerSyncSession.scope.launch {
                delay(update.presentationDelay())
                // Check identity and monotonicity at publication, not before waiting.
                val normalizedProgress = acknowledgedProgressSession.accept(transactionId, update.progress)
                    ?: return@launch
                app.sendBroadcast(Intent(INTENT_ID).apply {
                    putExtra(APP_BACKUP_PROGRESS_UPDATE, normalizedProgress.toString())
                    putExtra(APP_BACKUP_PHASE_UPDATE, update.phase.name)
                    putExtra(TRANSACTION_ID, transactionId)
                    putExtra(APP_BACKUP_LOCAL_RECEIPT, false)
                    // This progress is the phone-acknowledged aggregate, not a local chunk receipt.
                    putExtra(APP_BACKUP_ACKNOWLEDGED_PROGRESS, true)
                    incomingBackupProfiles[transactionId]?.let { profile ->
                        putExtra(PROFILE_ID_KEY, profile.id)
                        putExtra(PROFILE_NAME_KEY, profile.name)
                    }
                    setPackage(app.packageName)
                })
            }
        }

        private val rejectedBackupTransactions = ConcurrentHashMap.newKeySet<String>()

        private fun rememberRejectedBackupTransaction(transactionId: String) {
            followUpTransactions.forget(transactionId)
            rejectedBackupTransactions.add(transactionId)
            while (rejectedBackupTransactions.size > MAX_COMPLETED_TRANSACTION_IDS) {
                rejectedBackupTransactions.iterator().let { iterator ->
                    if (iterator.hasNext()) rejectedBackupTransactions.remove(iterator.next())
                }
            }
        }

        // Unbinding between the handshake and the start item is normal, particularly
        // while the phone prepares a large backup. Only expiry or cancellation ends it.
        private lateinit var syncRequestStartDeadline: SyncRequestStartDeadline

        private fun initializeStartDeadline(app: Context) {
            if (!::syncRequestStartDeadline.isInitialized) syncRequestStartDeadline = createStartDeadline(app)
        }

        private fun createStartDeadline(app: Context) = SyncRequestStartDeadline(
            handler = syncHandler,
            timeoutMillis = SYNC_REQUEST_START_TIMEOUT_MS,
        ) { transactionId ->
            Log.w(TAG, "SYNC_REQUEST expired before backup start: $transactionId")
            incomingBackupProfiles.remove(transactionId)
            rememberRejectedBackupTransaction(transactionId)
            cancelSyncInProgressNotification(app)
            app.sendBroadcast(Intent(INTENT_ID).apply {
                putExtra(APP_BACKUP_FAILED, APP_BACKUP_FAILED)
                setPackage(app.packageName)
            })
            activeService?.let { DataLayerSyncForegroundHelper.startFromServiceCreated(it) }
            DataLayerSyncSession.scope.launch {
                publishRecoveryError(app, transactionId, "SYNC_START_TIMEOUT: backup start was not received")
            }
        }

        private suspend fun publishRecoveryError(app: Context, transactionId: String, errorMessage: String) {
            try {
                Log.d(
                    "DataLayerSync",
                    "Sending SYNC_ERROR for auto-heal recovery. Transaction: $transactionId, Error: $errorMessage"
                )
                val errorPath = DataLayerPaths.buildPath(
                    DataLayerPaths.SYNC_ERROR_PREFIX,
                    transactionId
                )
                val errorDataMapRequest = PutDataMapRequest.create(errorPath)
                errorDataMapRequest.dataMap.putString("transactionId", transactionId)
                errorDataMapRequest.dataMap.putString("errorMessage", errorMessage)
                errorDataMapRequest.dataMap.putString(
                    "timestamp",
                    System.currentTimeMillis().toString()
                )

                val errorRequest = errorDataMapRequest.asPutDataRequest().setUrgent()
                val task = Wearable.getDataClient(app).putDataItem(errorRequest)
                Tasks.await(task)
                Log.d(
                    "DataLayerSync",
                    "Successfully sent SYNC_ERROR for auto-heal recovery. Transaction: $transactionId"
                )
            } catch (e: Exception) {
                Log.e(
                    "DataLayerSync",
                    "Failed to send SYNC_ERROR for auto-heal recovery. Transaction: $transactionId",
                    e
                )
                throw e
            }
        }

        private val syncProgressDispatchLock = Any()
        private var syncProgressDispatchJob: Job? = null
        private data class SyncProgressEchoState(
            val useReceiptClock: Boolean = false,
            var lastEnqueuedPercent: Int = -1,
            var connectedNodeIds: List<String>? = null,
        )
        private val syncProgressEchoStateByTransaction =
            mutableMapOf<String, SyncProgressEchoState>()
        private data class IncomingBackupProfile(val id: String, val name: String, val payloadDigest: String? = null)
        private val incomingBackupProfiles = ConcurrentHashMap<String, IncomingBackupProfile>()
        private val acknowledgedProgressSession = AcknowledgedProgressSession()
        private val lastPublishedProgressByTransaction = mutableMapOf<String, Float>()
        private const val TAG = "DataLayerListenerService"
        private const val MAX_COMPLETED_TRANSACTION_IDS = 128
        private const val PREFS_COMPLETED_ORDERED = "completedTransactionIdsOrdered"
        private const val LEGACY_BACKUP_CHUNKS_KEY = "backup_chunks"
        private const val LEGACY_RECEIVED_CHUNK_INDICES_KEY = "receivedChunkIndices"
        private const val LOCAL_NODE_RESOLUTION_ATTEMPTS = 3
        private const val LOCAL_NODE_RESOLUTION_TIMEOUT_MS = 2_000L
        private const val LOCAL_NODE_RESOLUTION_RETRY_DELAY_MS = 500L

        // Process-wide so a service re-bind (new instance, same process) can tell
        // "backup processing still running" apart from "process died mid-sync";
        // only the latter should trigger auto-heal.
        @Volatile
        var activeProcessingTransactionId: String? = null

        // Like currentTransactionId, this belongs to the single active receive, not the
        // short-lived listener instance. Unknown/legacy senders keep the display barrier.
        @Volatile
        private var headlessBackupId: String? = null

        // Transaction IDs whose completion is followed by another profile transaction in the
        // same phone sync. Keyed by transaction because the next SYNC_REQUEST can arrive before
        // the previous transaction computes/broadcasts its end.
        private val followUpTransactions = BackupFollowUpTransactionRegistry()

        // One deadline scheduler for the whole process. A re-bind creates a new service
        // instance while the previous instance's callbacks are still queued on the (shared)
        // main looper; per-instance Runnables could not be cancelled from the instance that
        // took over, so stale deadlines fired and failed syncs that were completing.
        private val syncHandler = Handler(Looper.getMainLooper())

        @Volatile
        private var activeService: DataLayerListenerService? = null

        private val completionTimeoutRunnable = Runnable {
            val service = activeService
            if (service == null) {
                Log.d(TAG, "Timeout fired with no active service; ignoring")
            } else {
                service.handleCompletionTimeout()
            }
        }

        private val retryTimeoutRunnable = Runnable {
            activeService?.handleRetryTimeout()
        }

        // False until the first onCreate in this process; a later onCreate is a
        // re-bind of the same process, not a service restart.
        @Volatile
        var serviceCreatedInThisProcess = false

        const val CLEAR_ERROR_LOGS_PATH = "/clearErrorLogs"
        const val ERROR_LOGS_SYNC_PATH = "/errorLogsSync"
        const val INTENT_ID = "com.gabstra.myworkoutassistant.workoutstore"
        const val WORKOUT_STORE_JSON = "workoutStoreJson"
        const val APP_BACKUP_PREPARING = "appBackupPreparing"
        const val APP_BACKUP_START_JSON = "appBackupStartJson"
        const val APP_BACKUP_START_ACCEPTED = "appBackupStartAccepted"
        const val APP_BACKUP_START_FRACTION = "appBackupStartFraction"
        const val APP_BACKUP_END_JSON = "appBackupEndJson"
        const val APP_BACKUP_MORE_COMING = "appBackupMoreComing"
        const val APP_BACKUP_FAILED = "appBackupFailed"
        const val APP_BACKUP_PROGRESS_UPDATE = "progress_update"
        const val APP_BACKUP_PHASE_UPDATE = "phase_update"
        const val APP_BACKUP_ACKNOWLEDGED_PROGRESS = "acknowledged_progress"
        const val APP_BACKUP_LOCAL_RECEIPT = "local_chunk_receipt"
        const val SYNC_COMPLETE = "syncComplete"
        const val TRANSACTION_ID = "transactionId"
        const val HANDSHAKE_TIMEOUT_MS = 15000L // Increased from 5000L for slow connections
        const val SYNC_REQUEST_START_TIMEOUT_MS = 60_000L
        const val COMPLETION_TIMEOUT_MS =
            30000L // Legacy constant, use calculateCompletionTimeout instead
        const val BASE_COMPLETION_TIMEOUT_MS = 10000L
        const val PER_CHUNK_TIMEOUT_MS = 2000L
        const val MAX_COMPLETION_TIMEOUT_MS = 300000L // 5 minutes

        // Local processing (gunzip + JSON parse + DB apply) scales with payload size, not with
        // chunk count: ~21s for a 4.5M-char backup on Wear-class hardware.
        private const val PROCESSING_BASE_TIMEOUT_MS = 30000L
        private const val PROCESSING_TIMEOUT_PER_MEGACHAR_MS = 30000L
        
        // SharedPreferences keys for configurable timeouts
        private const val PREF_HANDSHAKE_TIMEOUT = "handshake_timeout_ms"
        private const val PREF_BASE_COMPLETION_TIMEOUT = "base_completion_timeout_ms"
        private const val PREF_PER_CHUNK_TIMEOUT = "per_chunk_timeout_ms"
        private const val PREF_CONNECTION_QUALITY = "connection_quality_multiplier"

        /**
         * Gets handshake timeout, configurable via SharedPreferences with default fallback.
         * Connection quality multiplier adjusts timeout for poor connections.
         */
        fun getHandshakeTimeout(context: Context): Long {
            val prefs = context.getSharedPreferences("sync_timeouts", Context.MODE_PRIVATE)
            val baseTimeout = prefs.getLong(PREF_HANDSHAKE_TIMEOUT, HANDSHAKE_TIMEOUT_MS).toFloat()
            val qualityMultiplier = prefs.getFloat(PREF_CONNECTION_QUALITY, 1.0f).coerceIn(0.5f, 2.0f)
            return (baseTimeout * qualityMultiplier).toLong()
        }

        /**
         * Calculates dynamic completion timeout based on chunk count.
         * Formula: baseMs + perChunkMs * chunksCount, clamped to max.
         * Connection quality multiplier adjusts timeout for poor connections.
         */
        fun calculateCompletionTimeout(context: Context, chunksCount: Int): Long {
            val prefs = context.getSharedPreferences("sync_timeouts", Context.MODE_PRIVATE)
            val baseTimeout = prefs.getLong(PREF_BASE_COMPLETION_TIMEOUT, BASE_COMPLETION_TIMEOUT_MS).toFloat()
            val perChunkTimeout = prefs.getLong(PREF_PER_CHUNK_TIMEOUT, PER_CHUNK_TIMEOUT_MS).toFloat()
            val qualityMultiplier = prefs.getFloat(PREF_CONNECTION_QUALITY, 1.0f).coerceIn(0.5f, 2.0f)
            
            val calculated = (baseTimeout + perChunkTimeout * chunksCount) * qualityMultiplier
            return minOf(calculated.toLong(), MAX_COMPLETION_TIMEOUT_MS)
        }
        
        /**
         * Legacy method for backward compatibility - uses default timeouts without context.
         */
        fun calculateCompletionTimeout(chunksCount: Int): Long {
            val calculated = BASE_COMPLETION_TIMEOUT_MS + PER_CHUNK_TIMEOUT_MS * chunksCount
            return minOf(calculated, MAX_COMPLETION_TIMEOUT_MS)
        }
        
        /**
         * Updates connection quality multiplier based on recent sync performance.
         * Higher multiplier = longer timeouts for poor connections.
         */
        fun updateConnectionQuality(context: Context, recentTimeouts: Int, recentSuccesses: Int) {
            val prefs = context.getSharedPreferences("sync_timeouts", Context.MODE_PRIVATE)
            val total = recentTimeouts + recentSuccesses
            if (total > 0) {
                val timeoutRate = recentTimeouts.toFloat() / total
                val multiplier = when {
                    timeoutRate > 0.5f -> 1.5f // Poor connection - increase timeouts
                    timeoutRate > 0.3f -> 1.2f // Moderate issues
                    else -> 1.0f // Good connection
                }
                prefs.edit {
                    putFloat(PREF_CONNECTION_QUALITY, multiplier)
                }
                Log.d("DataLayerSync", "Updated connection quality multiplier to $multiplier (timeout rate: $timeoutRate)")
            }
        }
    }
}
