package com.gabstra.myworkoutassistant.sync

import android.content.Context
import android.util.Log
import androidx.core.content.edit
import androidx.room.withTransaction
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.datalayer.DataLayerPaths
import com.gabstra.myworkoutassistant.shared.datalayer.PROFILE_ID_KEY
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.shared.datalayer.MotionCaptureSyncMappings
import com.gabstra.myworkoutassistant.shared.datalayer.SensorSessionPayloadCodec
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureExportMetadata
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSessionFiles
import com.gabstra.myworkoutassistant.shared.motion.SHADOW_REPS_FILE
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.DataClient
import com.google.android.gms.wearable.DataMap
import com.google.android.gms.wearable.PutDataMapRequest
import com.google.android.gms.wearable.Wearable
import com.google.gson.Gson
import com.google.gson.reflect.TypeToken
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.io.File
import java.util.UUID

/**
 * Phone-side receiver for the `/sensorSession/...` Data Layer channel. Mirrors the workout-history
 * inbound flow: a SharedPreferences-persisted state machine, missing-chunk detection with retry
 * generations, and terminal-transaction dedupe. Chunk payloads are staged on disk (sessions are
 * ~20 MB gzipped, too large for SharedPreferences).
 *
 * On completion the payload is reconstructed into the watch's storage layout:
 * `motion_capture_session`/`motion_capture_segment` rows upserted from `metadata.json` plus the
 * chunk files and `events.csv` moved into `filesDir/motion_capture/sessions/<sessionDirectoryName>/`.
 */
class SensorSessionInboundReceiver(
    private val context: Context,
    private val dataClient: DataClient,
    private val scope: CoroutineScope
) {
    private val gson = Gson()
    private val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
    private val transactionRegistry =
        SensorSessionTransactionRegistry(loadPersistedTransactions())

    private var lastActivityAt: Long
        get() = prefs.getLong(LAST_ACTIVITY_KEY, 0L)
        set(value) {
            prefs.edit { putLong(LAST_ACTIVITY_KEY, value) }
        }

    private var terminalTransactionTimestamps: MutableMap<String, Long>
        get() {
            val jsonString = prefs.getString(TERMINAL_TRANSACTIONS_KEY, null) ?: return mutableMapOf()
            return runCatching {
                val typeToken = object : TypeToken<Map<String, Long>>() {}.type
                gson.fromJson<Map<String, Long>>(jsonString, typeToken)?.toMutableMap()
                    ?: mutableMapOf()
            }.getOrElse {
                prefs.edit { remove(TERMINAL_TRANSACTIONS_KEY) }
                mutableMapOf()
            }
        }
        set(value) {
            prefs.edit {
                if (value.isEmpty()) {
                    remove(TERMINAL_TRANSACTIONS_KEY)
                } else {
                    putString(TERMINAL_TRANSACTIONS_KEY, gson.toJson(value))
                }
            }
        }

    private val processingMutex = Mutex()
    private val stateLock = Any()
    /**
     * Serializes transaction removal/staging-directory deletion with chunk writes. The registry's
     * own lock keeps processing claims and stale pruning atomic; this lock extends that guarantee
     * to the filesystem so a chunk can never recreate a directory a concurrent completion deleted.
     */
    private val transactionIoLock = Any()
    private val settleWindowJobs = mutableMapOf<String, Job>()
    private val processingJobs = mutableMapOf<String, Job>()

    // region Event entry points

    fun handleStart(path: String, dataMap: DataMap) {
        val transactionId = DataLayerPaths.parseTransactionId(
            path,
            DataLayerPaths.SENSOR_SESSION_START_PREFIX
        ) ?: dataMap.getString("transactionId")
        if (transactionId == null) {
            Log.w(TAG, "Sensor session start without transactionId")
            return
        }
        if (isTerminalTransaction(transactionId)) {
            Log.d(TAG, "Ignoring replayed sensor session start for terminal transaction: $transactionId")
            return
        }
        val now = System.currentTimeMillis()
        touchActivity()
        pruneStaleTransactions(now, keepTransactionId = transactionId)
        val expected = dataMap.getInt("chunksCount", 0)
        val payloadProfileId = dataMap.getString(PROFILE_ID_KEY)
        // Resolve the destination once, at start time. A deleted profile and a profile switch
        // during processing must not redirect this transaction to whatever is active later.
        val targetProfileId = Profiles.resolvePayloadProfile(context, payloadProfileId)
        val state = synchronized(transactionIoLock) {
            // A completion may have marked this transaction terminal between the check above and
            // this point; re-check under the same lock so a replayed start cannot resurrect it.
            if (isTerminalTransaction(transactionId)) {
                Log.d(TAG, "Ignoring replayed sensor session start for terminal transaction: $transactionId")
                return
            }
            transactionRegistry.recordStart(
                transactionId = transactionId,
                expectedChunks = expected,
                payloadProfileId = payloadProfileId,
                targetProfileId = targetProfileId,
                now = now,
            ).also { persistTransactions() }
        }
        Log.d(
            TAG,
            "SYNC_TRACE event=start side=mobile direction=recv channel=sensorSession tx=$transactionId " +
                "expectedChunks=${state.expectedChunks} activeTransactions=${transactionRegistry.snapshot().size}"
        )

        maybeLaunchProcessing(transactionId, sawTerminalChunk = false)
    }

    fun handleChunk(path: String, dataMap: DataMap) {
        val transactionId = DataLayerPaths.parseTransactionId(
            path,
            DataLayerPaths.SENSOR_SESSION_CHUNK_PREFIX
        ) ?: dataMap.getString("transactionId")
        val chunk = dataMap.getByteArray("chunk") ?: return
        val chunkIndex = DataLayerPaths.parseChunkIndex(
            path,
            DataLayerPaths.SENSOR_SESSION_CHUNK_PREFIX
        ) ?: dataMap.getInt("chunkIndex", -1)
        if (transactionId == null || chunkIndex < 0) {
            Log.w(TAG, "Sensor session chunk without transaction or index")
            return
        }
        if (isTerminalTransaction(transactionId)) {
            Log.d(TAG, "Ignoring replayed sensor session chunk for terminal transaction: $transactionId")
            return
        }
        val now = System.currentTimeMillis()
        touchActivity()
        pruneStaleTransactions(now, keepTransactionId = transactionId)
        val isRetry = dataMap.getBoolean("isRetry", false)
        val retryGeneration = if (isRetry) dataMap.getInt("retryGeneration", 1).coerceAtLeast(1) else 0
        val isLastChunk = dataMap.getBoolean("isLastChunk", false)
        val isLastRetryChunk = dataMap.getBoolean("isLastRetryChunk", false)
        val expectedChunks = synchronized(transactionIoLock) {
            // Completion deletes the transaction state and staging directory under this lock.
            // Re-checking here keeps a late chunk from writing into a directory that no registry
            // entry owns any more.
            if (isTerminalTransaction(transactionId)) {
                Log.d(TAG, "Ignoring replayed sensor session chunk for terminal transaction: $transactionId")
                return
            }
            val transaction = transactionRegistry.adoptChunk(transactionId, now)
            persistTransactions()
            if (isRetry &&
                transaction.retryGeneration > 0 &&
                retryGeneration < transaction.retryGeneration
            ) {
                Log.d(
                    TAG,
                    "Ignoring stale retry chunk tx=$transactionId index=$chunkIndex " +
                        "retryGeneration=$retryGeneration latestRequested=${transaction.retryGeneration}"
                )
                return
            }
            chunkFile(transactionId, chunkIndex).let { target ->
                target.parentFile?.mkdirs()
                target.writeBytes(chunk)
            }
            transaction.expectedChunks
        }
        Log.d(
            TAG,
            "SYNC_TRACE event=chunk side=mobile direction=recv channel=sensorSession tx=$transactionId " +
                "index=$chunkIndex isRetry=$isRetry received=${receivedChunkIndices(transactionId).size} " +
                "expected=$expectedChunks"
        )

        maybeLaunchProcessing(
            transactionId = transactionId,
            sawTerminalChunk = isLastChunk || isLastRetryChunk
        )
    }

    fun handleDiscard(path: String, dataMap: DataMap) {
        val transactionId = DataLayerPaths.parseTransactionId(
            path,
            DataLayerPaths.SENSOR_SESSION_DISCARD_PREFIX
        ) ?: dataMap.getString("transactionId")
        val sessionId = dataMap.getString("sessionId")
            ?.let { runCatching { UUID.fromString(it) }.getOrNull() }
        if (sessionId == null) {
            Log.w(TAG, "Sensor session discard without a valid sessionId tx=$transactionId")
            return
        }

        val discardProfileId = Profiles.resolvePayloadProfile(
            context,
            dataMap.getString(PROFILE_ID_KEY),
        )
        scope.launch(Dispatchers.IO) {
            runCatching {
                withContext(NonCancellable) {
                    val db = discardProfileId?.let { AppDatabase.getDatabase(context, it) }
                    val session = db?.motionCaptureSessionDao()?.getById(sessionId)
                    db?.motionCaptureSyncDao()?.deleteSegmentsBySessionId(sessionId)
                    db?.motionCaptureSyncDao()?.deleteSessionById(sessionId)
                    session?.sessionDirectoryName?.let { deleteSessionDirectory(it) }
                }
                if (!transactionId.isNullOrBlank()) {
                    sendSyncComplete(transactionId, "sensor session discard")
                }
                Log.d(TAG, "Applied sensor session discard tx=$transactionId sessionId=$sessionId")
            }.onFailure { exception ->
                Log.e(TAG, "Failed applying sensor session discard sessionId=$sessionId", exception)
            }
        }
    }

    fun shutdown() {
        synchronized(stateLock) {
            settleWindowJobs.values.forEach { it.cancel() }
            settleWindowJobs.clear()
            processingJobs.values.forEach { it.cancel() }
            processingJobs.clear()
        }
    }

    // endregion

    // region Processing

    private fun maybeLaunchProcessing(transactionId: String, sawTerminalChunk: Boolean) {
        val state = transactionRegistry.get(transactionId) ?: return
        val receivedCount = receivedChunkIndices(transactionId).size
        if (state.expectedChunks > 0 && receivedCount >= state.expectedChunks) {
            launchProcessing(transactionId)
        } else if (sawTerminalChunk) {
            synchronized(stateLock) {
                if (transactionRegistry.isProcessing(transactionId) ||
                    settleWindowJobs[transactionId]?.isActive == true
                ) {
                    return
                }
                settleWindowJobs[transactionId] = scope.launch(Dispatchers.IO) {
                    delay(CHUNK_SETTLE_MS)
                    launchProcessing(transactionId)
                }
            }
        }
    }

    private fun launchProcessing(transactionId: String) {
        synchronized(stateLock) {
            settleWindowJobs.remove(transactionId)?.cancel()
        }
        // Claiming and stale pruning share the registry lock, so a transaction that was pruned
        // (or already claimed) is never processed from a deleted staging directory.
        transactionRegistry.tryBeginProcessing(transactionId) ?: return
        val job = scope.launch(Dispatchers.IO, start = CoroutineStart.LAZY) {
            try {
                // Transfer processing is serialized, but transactions are independent: a busy
                // queue defers another start instead of overwriting or deleting its files.
                processingMutex.withLock {
                    processReceivedPayload(transactionId)
                }
            } finally {
                transactionRegistry.endProcessing(transactionId)
                synchronized(stateLock) {
                    processingJobs.remove(transactionId)
                }
                // A chunk that arrived while the error was being sent may now complete the set.
                maybeLaunchProcessing(transactionId, sawTerminalChunk = false)
            }
        }
        synchronized(stateLock) {
            processingJobs[transactionId] = job
        }
        job.start()
    }

    private suspend fun processReceivedPayload(transactionId: String) {
        try {
            val state = transactionRegistry.get(transactionId) ?: return
            val received = receivedChunkIndices(transactionId)
            val missing = SensorSessionTransferPolicy.missingIndices(state, received)
            when (SensorSessionTransferPolicy.classify(state, received)) {
                SensorSessionValidation.MISSING_START -> {
                    // The start item can arrive on a separate Data Layer path. Keep the staged
                    // chunks so a late start can still complete this transfer.
                    Log.w(
                        TAG,
                        "Sensor session start missing for tx=$transactionId; retaining " +
                            "${received.size} staged chunk(s)"
                    )
                    runCatching {
                        sendSyncError(
                            transactionId,
                            "MISSING_START: start item not received; ${received.size} chunk(s) retained",
                            retryGeneration = state.retryGeneration,
                        )
                    }.onFailure { exception ->
                        Log.w(TAG, "Could not report missing start for tx=$transactionId", exception)
                    }
                    return
                }

                SensorSessionValidation.MISSING_CHUNKS -> {
                    val retryGeneration = state.retryGeneration + 1
                    val updated = transactionRegistry.updateRetryGeneration(
                        transactionId,
                        retryGeneration,
                        System.currentTimeMillis(),
                    )
                    persistTransactions()
                    val expectedChunks = updated?.expectedChunks ?: state.expectedChunks
                    val errorMessage = SensorSessionPayloadCodec.buildMissingChunksErrorMessage(
                        expectedChunks = expectedChunks,
                        receivedChunks = expectedChunks - missing.size,
                        missingIndices = missing,
                        retryGeneration = retryGeneration
                    )
                    Log.e(
                        TAG,
                        "Missing sensor session chunks tx=$transactionId missing=$missing " +
                            "retryGeneration=$retryGeneration"
                    )
                    runCatching {
                        sendSyncError(transactionId, errorMessage, retryGeneration)
                    }.onFailure { exception ->
                        Log.w(TAG, "Could not request missing chunks for tx=$transactionId", exception)
                    }
                    return
                }

                SensorSessionValidation.READY -> Unit
            }

            val payloadBytes = withContext(NonCancellable + Dispatchers.IO) {
                // Read under the staging lock so a duplicate chunk that arrives while this
                // transaction is processing cannot truncate a file mid-read.
                val chunks = synchronized(transactionIoLock) {
                    (0 until state.expectedChunks).map { index ->
                        chunkFile(transactionId, index).readBytes()
                    }
                }
                SensorSessionPayloadCodec.gunzip(SensorSessionPayloadCodec.combineChunks(chunks))
            }
            applyPayload(transactionId, payloadBytes, state)

            completeTransaction(transactionId)
            sendSyncComplete(transactionId, "sensor session")
            Log.d(TAG, "SYNC_TRACE event=complete side=mobile direction=recv channel=sensorSession tx=$transactionId")
        } catch (exception: Exception) {
            Log.e(TAG, "Failed to process sensor session payload tx=$transactionId", exception)
            val retryGeneration = transactionRegistry.get(transactionId)?.retryGeneration ?: 0
            runCatching {
                sendSyncError(
                    transactionId,
                    exception.message ?: "Unknown sensor session error",
                    retryGeneration,
                )
            }
            completeTransaction(transactionId)
        }
    }

    /**
     * Parses `metadata.json`, verifies the complete payload and materializes the session
     * directory before touching Room. Referenced files are replaced atomically one by one, so a
     * duplicate or interrupted transfer cannot truncate an existing recording.
     */
    private suspend fun applyPayload(
        transactionId: String,
        payloadBytes: ByteArray,
        state: SensorSessionTransactionState,
    ) {
        val payloadDirectory = payloadDirectory(transactionId)
        withContext(NonCancellable + Dispatchers.IO) {
            payloadDirectory.deleteRecursively()
            SensorSessionPayloadCodec.unzip(payloadBytes, payloadDirectory)
        }

        val metadataFile = File(payloadDirectory, SensorSessionPayloadCodec.METADATA_FILE_NAME)
        val metadata = gson.fromJson(metadataFile.readText(), MotionCaptureExportMetadata::class.java)
            ?: throw IllegalStateException("Sensor session metadata.json was empty (tx=$transactionId)")
        require(metadata.coarseReviewedSegments.all { it.sessionId == metadata.session.id }) {
            "Sensor session metadata contains segments from another session (tx=$transactionId)"
        }
        val sessionDirectory = resolveSessionDirectory(metadata.session.sessionDirectoryName)

        val capturedProfileId = state.targetProfileId
            ?: throw IllegalStateException(
                "Sensor session names a profile deleted on this phone (tx=$transactionId)"
            )
        // The id was captured at start time; re-check only existence so a profile deleted while
        // the transfer was processing is dropped instead of recreated.
        val sessionProfileId = capturedProfileId.takeIf { profileId ->
            Profiles.profiles(context).any { it.id == profileId }
        } ?: throw IllegalStateException(
            "Sensor session profile was deleted while processing (tx=$transactionId)"
        )

        withContext(NonCancellable + Dispatchers.IO) {
            val referencedFiles = (
                metadata.exportedChunkFiles +
                    metadata.coarseReviewedSegments.flatMap { it.chunkFileNames } +
                    listOf(metadata.eventsFile) +
                    listOfNotNull(SHADOW_REPS_FILE.takeIf { File(payloadDirectory, it).isFile })
                ).distinct()
            MotionCaptureSessionFiles.materialize(
                payloadDirectory = payloadDirectory,
                sessionDirectory = sessionDirectory,
                relativeFileNames = referencedFiles
            )

            val db = AppDatabase.getDatabase(context, sessionProfileId)
            db.withTransaction {
                db.motionCaptureSessionDao()
                    .insert(MotionCaptureSyncMappings.sessionRecordToEntity(metadata.session))
                metadata.coarseReviewedSegments.forEach { segment ->
                    db.motionCaptureSegmentDao()
                        .insert(MotionCaptureSyncMappings.segmentRecordToEntity(segment))
                }
            }
        }
        payloadDirectory.deleteRecursively()
        Log.d(
            TAG,
            "Applied sensor session payload tx=$transactionId sessionId=${metadata.session.id} " +
                "segments=${metadata.coarseReviewedSegments.size} files=${metadata.exportedChunkFiles.size + 1}"
        )
    }

    // endregion

    // region State helpers

    private fun receivedChunkIndices(transactionId: String): Set<Int> {
        return transferDirectory(transactionId)
            .listFiles { file -> file.isFile && file.name.startsWith(CHUNK_FILE_PREFIX) }
            .orEmpty()
            .mapNotNull { file -> file.name.removePrefix(CHUNK_FILE_PREFIX).toIntOrNull() }
            .toSet()
    }

    private fun chunkFile(transactionId: String, index: Int): File =
        File(transferDirectory(transactionId), "$CHUNK_FILE_PREFIX$index")

    private fun transferDirectory(transactionId: String): File =
        File(context.filesDir, "$TRANSFER_ROOT/$transactionId")

    private fun payloadDirectory(transactionId: String): File =
        File(transferDirectory(transactionId), PAYLOAD_DIRECTORY_NAME)

    private fun resolveSessionDirectory(sessionDirectoryName: String): File {
        require(sessionDirectoryName.isNotBlank()) { "Session directory name is blank" }
        require(!sessionDirectoryName.contains(File.separatorChar) && !sessionDirectoryName.contains('/')) {
            "Unexpected session directory name: $sessionDirectoryName"
        }
        return File(File(context.filesDir, SESSIONS_ROOT), sessionDirectoryName)
    }

    private fun deleteSessionDirectory(sessionDirectoryName: String) {
        val sessionDirectory = resolveSessionDirectory(sessionDirectoryName)
        if (sessionDirectory.exists()) {
            sessionDirectory.deleteRecursively()
        }
    }

    /**
     * Marks [transactionId] terminal and removes only its state and staging directory; other
     * transfers are left untouched. The terminal marker is written under [transactionIoLock] so a
     * late start or chunk either lands before completion (and is deleted with it) or observes the
     * marker and is ignored, instead of recreating an untracked staging directory.
     */
    private fun completeTransaction(transactionId: String) {
        synchronized(transactionIoLock) {
            markTerminalTransaction(transactionId)
            transactionRegistry.remove(transactionId)
            transferDirectory(transactionId).deleteRecursively()
            synchronized(stateLock) {
                settleWindowJobs.remove(transactionId)?.cancel()
            }
            persistTransactions()
        }
    }

    /**
     * Drops transactions that stopped making progress while another transfer is starting.
     * Transactions currently processing are never pruned, and the registry removes them under the
     * same lock that grants processing claims.
     */
    private fun pruneStaleTransactions(now: Long, keepTransactionId: String) {
        synchronized(transactionIoLock) {
            val stale = transactionRegistry.pruneStale(
                now = now,
                keepTransactionId = keepTransactionId,
                staleAfterMs = STALE_TRANSACTION_TTL_MS,
            )
            if (stale.isEmpty()) return
            stale.forEach { state ->
                transferDirectory(state.transactionId).deleteRecursively()
            }
            persistTransactions()
        }
    }

    private fun loadPersistedTransactions(): Collection<SensorSessionTransactionState> {
        val legacyTransactionId = prefs.getString(LEGACY_CURRENT_TX_KEY, null)
        val legacyPayloadProfileId = prefs.getString(LEGACY_PENDING_PROFILE_KEY, null)
        val legacyTransaction = legacyTransactionId?.let { transactionId ->
            SensorSessionTransactionState(
                transactionId = legacyTransactionId,
                expectedChunks = prefs.getInt(LEGACY_EXPECTED_CHUNKS_KEY, 0),
                payloadProfileId = legacyPayloadProfileId,
                targetProfileId = Profiles.resolvePayloadProfile(context, legacyPayloadProfileId),
                profileResolved = true,
                retryGeneration = prefs.getInt(LEGACY_LATEST_RETRY_GENERATION_KEY, 0),
                updatedAtEpochMs = lastActivityAt,
            )
        }
        val resolved = SensorSessionTransactionPersistence.resolve(
            activeTransactionsJson = prefs.getString(ACTIVE_TRANSACTIONS_KEY, null),
            parseActive = { stored ->
                runCatching {
                    val typeToken =
                        object : TypeToken<Map<String, SensorSessionTransactionState>>() {}.type
                    gson.fromJson<Map<String, SensorSessionTransactionState>>(stored, typeToken)
                }.getOrNull()
            },
            legacyTransaction = legacyTransaction,
        )
        if (resolved.clearLegacyKeys) {
            clearLegacyTransactionKeys()
        }
        if (resolved.clearActiveTable) {
            Log.w(TAG, "Discarding unreadable persisted sensor session transactions")
            prefs.edit { remove(ACTIVE_TRANSACTIONS_KEY) }
        }
        return resolved.transactions
    }

    @Synchronized
    private fun persistTransactions() {
        val snapshot = transactionRegistry.snapshot()
        prefs.edit {
            // The active table is authoritative from the moment its first snapshot is written.
            // Dropping the legacy keys here (even for an empty snapshot) is what prevents a
            // completed pre-migration transfer from being re-adopted on a later receiver start.
            remove(LEGACY_CURRENT_TX_KEY)
            remove(LEGACY_EXPECTED_CHUNKS_KEY)
            remove(LEGACY_PENDING_PROFILE_KEY)
            remove(LEGACY_LATEST_RETRY_GENERATION_KEY)
            if (snapshot.isEmpty()) {
                remove(ACTIVE_TRANSACTIONS_KEY)
            } else {
                putString(ACTIVE_TRANSACTIONS_KEY, gson.toJson(snapshot))
            }
        }
    }

    private fun clearLegacyTransactionKeys() {
        prefs.edit {
            remove(LEGACY_CURRENT_TX_KEY)
            remove(LEGACY_EXPECTED_CHUNKS_KEY)
            remove(LEGACY_PENDING_PROFILE_KEY)
            remove(LEGACY_LATEST_RETRY_GENERATION_KEY)
        }
    }

    private fun touchActivity() {
        lastActivityAt = System.currentTimeMillis()
    }

    private fun pruneTerminalTransactions(now: Long = System.currentTimeMillis()) {
        val current = terminalTransactionTimestamps
        val pruned = current.filterValues { timestamp ->
            now - timestamp <= TERMINAL_TRANSACTION_TTL_MS
        }.toMutableMap()
        if (pruned.size != current.size) {
            terminalTransactionTimestamps = pruned
        }
    }

    private fun isTerminalTransaction(transactionId: String?): Boolean {
        if (transactionId.isNullOrBlank()) return false
        pruneTerminalTransactions()
        return terminalTransactionTimestamps.containsKey(transactionId)
    }

    private fun markTerminalTransaction(transactionId: String) {
        if (transactionId.isBlank()) return
        pruneTerminalTransactions()
        val updated = terminalTransactionTimestamps
        updated[transactionId] = System.currentTimeMillis()
        terminalTransactionTimestamps = updated
    }

    // endregion

    // region Handshake senders

    private suspend fun sendSyncComplete(transactionId: String, reason: String) {
        val completePath = DataLayerPaths.buildPath(
            DataLayerPaths.SYNC_COMPLETE_PREFIX,
            transactionId
        )
        val request = PutDataMapRequest.create(completePath).apply {
            dataMap.putString("transactionId", transactionId)
            dataMap.putString("timestamp", System.currentTimeMillis().toString())
        }.asPutDataRequest().setUrgent()
        Tasks.await(dataClient.putDataItem(request))
        Log.d(TAG, "Sent SYNC_COMPLETE for sensor session transaction: $transactionId ($reason)")
    }

    private suspend fun sendSyncError(
        transactionId: String,
        errorMessage: String,
        retryGeneration: Int,
    ) {
        val errorPath = DataLayerPaths.buildPath(
            DataLayerPaths.SYNC_ERROR_PREFIX,
            transactionId
        )
        val request = PutDataMapRequest.create(errorPath).apply {
            dataMap.putString("transactionId", transactionId)
            dataMap.putString("errorMessage", errorMessage)
            dataMap.putInt("retryGeneration", retryGeneration)
            dataMap.putString("timestamp", System.currentTimeMillis().toString())
        }.asPutDataRequest().setUrgent()
        Tasks.await(dataClient.putDataItem(request))
        Log.d(TAG, "Sent SYNC_ERROR for sensor session transaction: $transactionId message=$errorMessage")
    }

    // endregion

    companion object {
        private const val TAG = "SensorSessionSync"
        private const val PREFS_NAME = "sensor_session_sync_state"
        private const val ACTIVE_TRANSACTIONS_KEY = "active_transactions"
        private const val LEGACY_CURRENT_TX_KEY = "current_transaction_id"
        private const val LEGACY_EXPECTED_CHUNKS_KEY = "expected_chunks"
        private const val LEGACY_PENDING_PROFILE_KEY = "pending_profile_id"
        private const val LEGACY_LATEST_RETRY_GENERATION_KEY =
            "latest_requested_retry_generation"
        private const val LAST_ACTIVITY_KEY = "last_activity_at"
        private const val TERMINAL_TRANSACTIONS_KEY = "terminal_transactions"
        private const val TRANSFER_ROOT = "sensor_session_sync"
        private const val PAYLOAD_DIRECTORY_NAME = "payload"
        private const val CHUNK_FILE_PREFIX = "chunk_"
        private const val SESSIONS_ROOT = "motion_capture/sessions"
        private const val CHUNK_SETTLE_MS = 1500L
        private const val TERMINAL_TRANSACTION_TTL_MS = 10 * 60 * 1000L
        private const val STALE_TRANSACTION_TTL_MS = 30 * 60 * 1000L
    }
}
