package com.gabstra.myworkoutassistant

import com.gabstra.myworkoutassistant.shared.sync.SyncProof
import com.gabstra.myworkoutassistant.sync.VerifiedManualSync
import com.gabstra.myworkoutassistant.sync.PhoneInventoryBatch
import com.gabstra.myworkoutassistant.sync.PhoneToWatchSyncCoordinator
import com.gabstra.myworkoutassistant.shared.sync.ProfileInventoryBatch
import android.annotation.SuppressLint
import android.content.ContentUris
import android.content.ContentValues
import android.content.Context
import android.net.Uri
import android.os.Environment
import android.provider.MediaStore
import android.util.Log
import android.widget.Toast
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.permission.HealthPermission
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.time.TimeRangeFilter
import androidx.health.connect.client.records.ExerciseSessionRecord
import androidx.health.connect.client.records.HeartRateRecord
import androidx.health.connect.client.records.RestingHeartRateRecord
import androidx.health.connect.client.records.SleepSessionRecord
import androidx.health.connect.client.records.TotalCaloriesBurnedRecord
import androidx.health.connect.client.records.metadata.Device
import androidx.health.connect.client.records.metadata.Metadata
import androidx.health.connect.client.units.Energy
import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.ExerciseInfo
import com.gabstra.myworkoutassistant.shared.ExerciseInfoDao
import com.gabstra.myworkoutassistant.shared.ExerciseSessionProgression
import com.gabstra.myworkoutassistant.shared.ExerciseSessionProgressionDao
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.MediumDarkGray
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.SetHistoryDao
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryDao
import com.gabstra.myworkoutassistant.shared.WorkoutPlan
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.compressString
import com.gabstra.myworkoutassistant.shared.datalayer.DataLayerPaths
import com.gabstra.myworkoutassistant.shared.datalayer.PROFILE_ID_KEY
import com.gabstra.myworkoutassistant.shared.datalayer.PROFILE_INDEX_JSON_KEY
import com.gabstra.myworkoutassistant.shared.datalayer.PAYLOAD_DIGEST_KEY
import com.gabstra.myworkoutassistant.shared.datalayer.PROFILE_NAME_KEY
import com.gabstra.myworkoutassistant.shared.datalayer.SYNC_PROFILE_POSITION_KEY
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.shared.datalayer.SyncPhase
import com.gabstra.myworkoutassistant.shared.equipments.AccessoryEquipment
import com.gabstra.myworkoutassistant.shared.equipments.WeightLoadedEquipment
import com.gabstra.myworkoutassistant.shared.export.equipmentToJSON
import com.gabstra.myworkoutassistant.shared.export.extractEquipmentFromWorkoutPlan
import com.gabstra.myworkoutassistant.shared.export.ExerciseHistoryMarkdownResult
import com.gabstra.myworkoutassistant.shared.export.buildExerciseHistoryMarkdown
import com.gabstra.myworkoutassistant.shared.export.buildWorkoutPlanMarkdown
import com.gabstra.myworkoutassistant.shared.fromAppBackupToJSONPrettyPrint
import com.gabstra.myworkoutassistant.shared.fromJSONtoAppBackup
import com.gabstra.myworkoutassistant.shared.fromWorkoutStoreToJSON
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementRef
import com.gabstra.myworkoutassistant.shared.motion.BackupMovementWireClassification
import com.gabstra.myworkoutassistant.shared.motion.allNodesAcceptMovementBundles
import com.gabstra.myworkoutassistant.shared.motion.classifyBackupMovementWire
import com.gabstra.myworkoutassistant.shared.motion.classifyWorkoutStoreMovementWire
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.Set
import com.gabstra.myworkoutassistant.shared.sync.PhoneToWearContentDigest
import com.gabstra.myworkoutassistant.shared.sync.resolvePhoneToWearSendSnapshot
import com.gabstra.myworkoutassistant.shared.utils.DoubleProgressionHelper
import com.gabstra.myworkoutassistant.shared.utils.SimpleSet
import com.gabstra.myworkoutassistant.shared.utils.Ternary
import com.gabstra.myworkoutassistant.shared.utils.compareSetListsUnordered
import com.gabstra.myworkoutassistant.shared.viewmodels.ProgressionState
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Rest
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import com.gabstra.myworkoutassistant.shared.workoutcomponents.WorkoutComponent
import com.gabstra.myworkoutassistant.utils.sync.WatchConnectionMonitor
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.CapabilityClient
import com.google.android.gms.wearable.DataClient
import com.google.android.gms.wearable.PutDataMapRequest
import com.google.android.gms.wearable.PutDataRequest
import com.google.android.gms.wearable.Wearable
import com.gabstra.myworkoutassistant.shared.sync.SharedStoreTransfer
import com.gabstra.myworkoutassistant.shared.sync.IncrementalTransfer
import com.gabstra.myworkoutassistant.shared.sync.SectionReferences
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import com.gabstra.myworkoutassistant.shared.sync.DeltaReplay
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.selects.select
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.coroutines.CancellationException
import java.text.SimpleDateFormat
import java.time.DayOfWeek
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.YearMonth
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.temporal.TemporalAdjusters
import java.util.Date
import java.util.Locale
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import kotlin.math.pow
import kotlin.math.roundToInt
import java.security.MessageDigest

/**
 * Specific error types for sync operations to improve error handling and debugging.
 */
sealed class SyncError(message: String, val transactionId: String? = null, val retryAttempt: Int = 0) : Exception(message) {
    class ConnectionError(transactionId: String?, retryAttempt: Int = 0) : 
        SyncError("No connection available - devices are not connected", transactionId, retryAttempt)
    
    class TimeoutError(transactionId: String?, val timeoutMs: Long, retryAttempt: Int = 0) : 
        SyncError("Sync timed out after ${timeoutMs}ms", transactionId, retryAttempt)
    
    class ChunkError(transactionId: String?, val missingIndices: List<Int>, val expected: Int, val received: Int, retryAttempt: Int = 0) : 
        SyncError("Missing chunks: expected $expected, received $received. Missing indices: $missingIndices", transactionId, retryAttempt)
    
    class ProcessingError(transactionId: String?, val step: String, cause: Throwable, retryAttempt: Int = 0) : 
        SyncError("Error at $step: ${cause.message}", transactionId, retryAttempt) {
            init {
                initCause(cause)
            }
        }
    
    class HandshakeError(transactionId: String?, retryAttempt: Int = 0) : 
        SyncError("Handshake failed - unable to establish connection", transactionId, retryAttempt)
}

/**
 * V2 movements are sent only when every connected watch advertises that it reads them. DataItems are
 * broadcast/retained, so an older watch app must never receive one.
 */
class MovementV2SyncDeferredException :
    Exception("Update the watch app before syncing this profile's v2 movement bundle.")

/** Any lookup failure counts as "cannot read them": the bundle stays on the phone. */
private fun connectedWatchesAcceptMovementBundles(context: android.content.Context): Boolean = runCatching {
    val connected = Tasks.await(Wearable.getNodeClient(context).connectedNodes).map { it.id }.toSet()
    val capable = Tasks.await(
        Wearable.getCapabilityClient(context)
            .getCapability(DataLayerPaths.MOVEMENT_BUNDLE_CAPABILITY, CapabilityClient.FILTER_REACHABLE),
    ).nodes.map { it.id }.toSet()
    allNodesAcceptMovementBundles(connected, capable)
}.onFailure { Log.w("DataLayerSync", "Could not confirm watch movement bundle support", it) }.getOrDefault(false)

// Helper object to manage sync handshake state
object SyncHandshakeManager {
    private val inventoryRequests = ConcurrentHashMap<String, PhoneInventoryBatch>()

    internal fun requestInventory(transaction: String, request: PhoneInventoryBatch?, map: com.google.android.gms.wearable.DataMap) {
        if (request == null) return
        val bytes = ProfileInventoryBatch.request(request.profiles) ?: return
        inventoryRequests[transaction] = request
        map.putByteArray(ProfileInventoryBatch.KEY, bytes)
        map.putBoolean(SharedStoreTransfer.ACK_KEY, true)
    }

    internal val challenges = ConcurrentHashMap<String, VerifiedManualSync.Challenge>()
    data class Offer(val node: String, val store: ByteArray, val delta: ByteArray?, val replay: ByteArray?)
    private val sharedStoreOffers = ConcurrentHashMap<String, Offer>()

    fun takeSharedStoreOffer(transactionId: String) = sharedStoreOffers.remove(transactionId)

    private val pendingAcks = ConcurrentHashMap<String, CompletableDeferred<Unit>>()
    private val progressListeners = ConcurrentHashMap<String, (SyncPhase, Float) -> Unit>()
    private val pendingCompletions = ConcurrentHashMap<String, CompletableDeferred<Unit>>()
    private val pendingErrors = ConcurrentHashMap<String, CompletableDeferred<String>>()
    private val completedCompletions = ConcurrentHashMap.newKeySet<String>()
    private val completedErrors = ConcurrentHashMap<String, String>()

    fun registerAckWaiter(transactionId: String): CompletableDeferred<Unit> {
        val deferred = CompletableDeferred<Unit>()
        pendingAcks[transactionId] = deferred
        return deferred
    }

    fun registerCompletionWaiter(transactionId: String): CompletableDeferred<Unit> {
        if (completedCompletions.remove(transactionId)) {
            return CompletableDeferred<Unit>().apply { complete(Unit) }
        }
        return pendingCompletions.compute(transactionId) { _, existing ->
            when {
                existing == null -> CompletableDeferred<Unit>()
                existing.isCancelled -> CompletableDeferred<Unit>()
                else -> existing
            }
        } ?: CompletableDeferred<Unit>()
    }

    fun registerErrorWaiter(transactionId: String): CompletableDeferred<String> {
        val completedError = completedErrors.remove(transactionId)
        if (completedError != null) {
            return CompletableDeferred<String>().apply { complete(completedError) }
        }
        return pendingErrors.compute(transactionId) { _, existing ->
            when {
                existing == null -> CompletableDeferred<String>()
                existing.isCancelled -> CompletableDeferred<String>()
                else -> existing
            }
        } ?: CompletableDeferred<String>()
    }
    
    fun hasError(transactionId: String): Boolean {
        if (completedErrors.containsKey(transactionId)) return true
        val deferred = pendingErrors[transactionId]
        return deferred?.isCompleted == true
    }

    fun completeAck(
        transactionId: String, nodeId: String? = null, storeHash: ByteArray? = null,
        delta: ByteArray? = null, replay: ByteArray? = null, verifiedManifest: String? = null,
        inventory: ByteArray? = null,
    ) {
        val waiter = pendingAcks.remove(transactionId) ?: return
        challenges.remove(transactionId)?.let {
            it.verified = nodeId == it.node && verifiedManifest == it.manifest
        }
        val batch = inventoryRequests.remove(transactionId)
        if (nodeId != null && storeHash != null && inventory != null) {
            batch?.accept(nodeId, storeHash, inventory)
        }
        if (nodeId != null && (storeHash?.size == 32 || delta != null)) {
            sharedStoreOffers[transactionId] = Offer(nodeId, storeHash ?: byteArrayOf(), delta, replay)
        }
        waiter.complete(Unit)
    }

    fun registerProgressListener(
        transactionId: String,
        listener: (SyncPhase, Float) -> Unit
    ) {
        progressListeners[transactionId] = listener
    }

    fun reportProgress(transactionId: String, phase: SyncPhase, progress: Float) {
        progressListeners[transactionId]?.invoke(phase, progress.coerceIn(0f, 1f))
    }

    fun completeCompletion(transactionId: String) {
        completedCompletions.add(transactionId)
        pendingCompletions[transactionId]?.let {
            if (!it.isCompleted) {
                it.complete(Unit)
            }
        }
    }

    fun hasCompletion(transactionId: String): Boolean {
        if (completedCompletions.contains(transactionId)) return true
        val deferred = pendingCompletions[transactionId]
        return deferred?.isCompleted == true
    }

    fun completeError(transactionId: String, errorMessage: String) {
        completedErrors[transactionId] = errorMessage
        pendingErrors[transactionId]?.let {
            if (!it.isCompleted) {
                it.complete(errorMessage)
            }
        }
    }

    fun cleanup(transactionId: String) {
        inventoryRequests.remove(transactionId)
        sharedStoreOffers.remove(transactionId)
        progressListeners.remove(transactionId)
        pendingAcks.remove(transactionId)?.cancel()
        pendingCompletions.remove(transactionId)?.cancel()
        pendingErrors.remove(transactionId)?.cancel()
        completedCompletions.remove(transactionId)
        completedErrors.remove(transactionId)
    }
}


/**
 * Checks if at least one Wear node is connected before attempting background sync.
 * Retries up to 3 times with exponential backoff.
 */
suspend fun checkConnection(
    context: android.content.Context,
    maxRetries: Int = 3
): Boolean = withContext(Dispatchers.IO) {
    var attempt = 0
    while (attempt < maxRetries) {
        try {
            Log.d("DataLayerSync", "Checking connection (attempt ${attempt + 1}/$maxRetries)")
            val nodes = Tasks.await(
                Wearable.getNodeClient(context).connectedNodes,
                10,
                java.util.concurrent.TimeUnit.SECONDS
            )
            val hasConnection = nodes.isNotEmpty()
            
            if (hasConnection) {
                Log.d("DataLayerSync", "Connection verified: ${nodes.size} node(s) connected")
                return@withContext true
            } else {
                Log.w("DataLayerSync", "No connected nodes found (attempt ${attempt + 1}/$maxRetries)")
            }
        } catch (e: Exception) {
            Log.w("DataLayerSync", "Connection check failed (attempt ${attempt + 1}/$maxRetries): ${e.message}")
        }
        
        attempt++
        if (attempt < maxRetries) {
            // Exponential backoff: 500ms, 1000ms, 2000ms
            val delayMs = 500L * (1 shl (attempt - 1))
            delay(delayMs)
        }
    }
    
    Log.e("DataLayerSync", "Connection check failed after $maxRetries attempts")
    false
}

/**
 * Waits for a handshake acknowledgment using the same budget for every caller.
 *
 * The manual-sync endpoint probe previously hardcoded a 5s acknowledgment wait while the real
 * handshake waited [DataLayerListenerService.HANDSHAKE_TIMEOUT_MS] (raised to 15s for slow
 * connections). A watch that answered inside the real budget was therefore reported as
 * "app not installed" and the manual sync never started. Both paths now share this wait so the
 * probe cannot predict failure for a handshake the real sync would accept.
 */
internal suspend fun awaitSyncAcknowledgment(
    ackWaiter: CompletableDeferred<Unit>,
    timeoutMs: Long = DataLayerListenerService.HANDSHAKE_TIMEOUT_MS,
): Boolean = withTimeoutOrNull(timeoutMs) {
    ackWaiter.await()
    true
} ?: false

suspend fun sendSyncRequest(
    dataClient: DataClient,
    transactionId: String,
    context: android.content.Context? = null,
    hasFollowUp: Boolean = false,
    profileId: String? = null,
    profileName: String? = null,
    profilePosition: String? = null,
    batchId: String? = null,
    remainingProfiles: List<String> = emptyList(),
): Boolean {
    val maxRetries = 3
    var attempt = 0
    
    while (attempt < maxRetries) {
        try {
            Log.d("DataLayerSync", "Starting handshake for transaction: $transactionId (attempt ${attempt + 1}/$maxRetries)")
            
            // Check connection before attempting sync if context is provided
            if (context != null) {
                val hasConnection = checkConnection(context)
                if (!hasConnection) {
                    Log.e("DataLayerSync", "No connection available for transaction: $transactionId (attempt ${attempt + 1}/$maxRetries)")
                    if (attempt < maxRetries - 1) {
                        // Exponential backoff with jitter
                        val baseDelay = 500L * (1 shl attempt)
                        val jitter = (0..100).random().toLong()
                        delay(baseDelay + jitter)
                        attempt++
                        continue
                    }
                    return false
                }
            }
            
            // Register waiter BEFORE sending request to avoid race condition
            val ackWaiter = SyncHandshakeManager.registerAckWaiter(transactionId)
            
            val requestPath = DataLayerPaths.buildPath(DataLayerPaths.SYNC_REQUEST_PREFIX, transactionId)
            val request = PutDataMapRequest.create(requestPath).apply {
                dataMap.putString("transactionId", transactionId)
                dataMap.putString("timestamp", System.currentTimeMillis().toString())
                // The watch keeps its sync overlay up while more profile transactions follow.
                dataMap.putBoolean("hasFollowUp", hasFollowUp)
                dataMap.putBoolean(DataLayerPaths.SYNC_SCHEDULED_PROGRESS_KEY, true)
                if (batchId != null && remainingProfiles.isNotEmpty()) {
                    SyncHandshakeManager.requestInventory(transactionId, PhoneInventoryBatch(remainingProfiles, batchId), dataMap)
                }
                if (profileId != null) {
                    dataMap.putBoolean(SharedStoreTransfer.ACK_KEY, true)
                    dataMap.putBoolean(IncrementalTransfer.KEY, true)
                    dataMap.putBoolean(SectionReferences.KEY, true)
                    dataMap.putByteArray(DeltaReplay.KEY, DeltaReplay.request(profileId))
                }
                dataMap.putBoolean(
                    DataLayerPaths.SYNC_PROGRESS_CAPABILITY_KEY,
                    true,
                )
                profileId?.let { dataMap.putString(PROFILE_ID_KEY, it) }
                profileName?.let { dataMap.putString(PROFILE_NAME_KEY, it) }
                profilePosition?.let { dataMap.putString(SYNC_PROFILE_POSITION_KEY, it) }
            }.asPutDataRequest().setUrgent()
            
            Log.d("DataLayerSync", "Sending sync request for transaction: $transactionId")
            Tasks.await(dataClient.putDataItem(request))
            
            Log.d("DataLayerSync", "Waiting for acknowledgment for transaction: $transactionId")
            val ackReceived = awaitSyncAcknowledgment(ackWaiter)
            if (ackReceived) {
                Log.d("DataLayerSync", "Received acknowledgment for transaction: $transactionId")
            }
            
            if (!ackReceived) {
                Log.e("DataLayerSync", "Handshake timeout for transaction: $transactionId after ${DataLayerListenerService.HANDSHAKE_TIMEOUT_MS}ms (attempt ${attempt + 1}/$maxRetries)")
                if (attempt < maxRetries - 1) {
                    // Exponential backoff with jitter
                    val baseDelay = 500L * (1 shl attempt)
                    val jitter = (0..100).random().toLong()
                    delay(baseDelay + jitter)
                    attempt++
                    continue
                }
                SyncHandshakeManager.cleanup(transactionId)
                return false
            } else {
                Log.d("DataLayerSync", "Handshake successful for transaction: $transactionId")
                return true
            }
        } catch (exception: Exception) {
            Log.e("DataLayerSync", "Error sending sync request for transaction: $transactionId (attempt ${attempt + 1}/$maxRetries): ${exception.message}", exception)
            if (attempt < maxRetries - 1) {
                // Exponential backoff with jitter
                val baseDelay = 500L * (1 shl attempt)
                val jitter = (0..100).random().toLong()
                delay(baseDelay + jitter)
                attempt++
                continue
            }
            SyncHandshakeManager.cleanup(transactionId)
            return false
        }
    }
    
    SyncHandshakeManager.cleanup(transactionId)
    return false
}

suspend fun waitForSyncCompletion(transactionId: String): Boolean {
    return try {
        val completionWaiter = SyncHandshakeManager.registerCompletionWaiter(transactionId)
        
        // await() handles already-completed deferreds correctly, so we can use it directly
        // But check first for early return and logging
        if (completionWaiter.isCompleted) {
            Log.d("DataLayerSync", "Completion waiter already completed for transaction: $transactionId")
            SyncHandshakeManager.cleanup(transactionId)
            return true
        }
        
        val completionReceived = withTimeoutOrNull(DataLayerListenerService.COMPLETION_TIMEOUT_MS) {
            completionWaiter.await()
            true
        } ?: false
        
        if (!completionReceived) {
            Log.w("DataLayerSync", "Completion timeout for transaction: $transactionId (data may have been received)")
        }
        
        SyncHandshakeManager.cleanup(transactionId)
        completionReceived
    } catch (exception: Exception) {
        Log.e("DataLayerSync", "Error waiting for sync completion", exception)
        SyncHandshakeManager.cleanup(transactionId)
        false
    }
}

suspend fun sendWorkoutStore(dataClient: DataClient, workoutStore: WorkoutStore) {
    require(classifyWorkoutStoreMovementWire(workoutStore) == BackupMovementWireClassification.LegacyCompatible) {
        "Workout store contains movement data unsupported by the legacy DataLayer route."
    }
    val transactionId = UUID.randomUUID().toString()
    Log.d("DataLayerSync", "Starting workout store sync, transactionId=$transactionId")
    try {
        // Send sync request and wait for acknowledgment
        val handshakeSuccess = sendSyncRequest(dataClient, transactionId)
        if (!handshakeSuccess) {
            Log.e("DataLayerSync", "Failed to establish connection for workout store sync (transaction: $transactionId)")
            throw SyncError.HandshakeError(transactionId, 0)
        }

        // Register completion and error waiters BEFORE sending data
        val completionWaiter = SyncHandshakeManager.registerCompletionWaiter(transactionId)
        val errorWaiter = SyncHandshakeManager.registerErrorWaiter(transactionId)

        // Send workout store data
        val jsonString = fromWorkoutStoreToJSON(workoutStore)
        val compressedData = compressString(jsonString)
        val workoutStorePath = DataLayerPaths.buildPath(DataLayerPaths.WORKOUT_STORE_PREFIX, transactionId)
        val request = PutDataMapRequest.create(workoutStorePath).apply {
            dataMap.putByteArray("compressedJson", compressedData)
            dataMap.putString("timestamp", System.currentTimeMillis().toString())
            dataMap.putString("transactionId", transactionId)
        }.asPutDataRequest().setUrgent()

        dataClient.putDataItem(request)
        
        // Small delay to allow message delivery
        delay(100)

        // Use default timeout for workout store (single payload, no chunks)
        val completionTimeout = DataLayerListenerService.calculateCompletionTimeout(1)
        Log.d("DataLayerSync", "Using completion timeout: ${completionTimeout}ms for workout store, transaction: $transactionId")

        // Wait for either completion, error, or timeout
        val result = withTimeoutOrNull(completionTimeout) {
            select<Pair<Boolean, String?>> {
                completionWaiter.onAwait.invoke {
                    Pair(true, null)
                }
                errorWaiter.onAwait.invoke { errorMessage ->
                    Pair(false, errorMessage)
                }
            }
        }
        
        when {
            result == null -> {
                // Timeout occurred
                Log.e("DataLayerSync", "Completion timeout for workout store transaction: $transactionId (timeout: ${completionTimeout}ms)")
                SyncHandshakeManager.cleanup(transactionId)
                throw SyncError.TimeoutError(transactionId, completionTimeout, 0)
            }
            result.first -> {
                // Completion received
                Log.d("DataLayerSync", "Sync completed successfully for transaction: $transactionId")
                SyncHandshakeManager.cleanup(transactionId)
            }
            else -> {
                // Error received
                val errorMessage = result.second ?: "Unknown error"
                Log.e("DataLayerSync", "Sync error for workout store transaction: $transactionId, error: $errorMessage")
                SyncHandshakeManager.cleanup(transactionId)
                // Parse error type from message
                val syncError = when {
                    errorMessage.startsWith("MISSING_CHUNKS:") -> {
                        val missingIndices = parseMissingChunks(errorMessage)
                        SyncError.ChunkError(transactionId, missingIndices, 0, 0, 0)
                    }
                    else -> SyncError.ProcessingError(transactionId, "workout store sync", Exception(errorMessage), 0)
                }
                throw syncError
            }
        }
    } catch (cancellationException: CancellationException) {
        SyncHandshakeManager.cleanup(transactionId)
        cancellationException.printStackTrace()
        throw cancellationException
    } catch (exception: Exception) {
        SyncHandshakeManager.cleanup(transactionId)
        Log.e("DataLayerSync", "Error sending workout store", exception)
        throw exception
    }
}

/**
 * Verifies that the Wear app answers the sync handshake before a manual sync starts.
 *
 * This is deliberately the same policy the real handshake uses: reachability comes from
 * [WatchConnectionMonitor] when it has resolved (capability events are the freshest signal),
 * otherwise [checkConnection] keeps its retry budget for a connection that is still coming up,
 * and [awaitSyncAcknowledgment] allows two handshake intervals for a watch that is busy/slow.
 * A false result
 * therefore means "no Wear node" or "watch never acknowledged" - the intended unavailable-watch
 * semantics - instead of "acknowledged slightly later than 5s".
 */
internal suspend fun checkWearSyncEndpoint(
    context: android.content.Context, challenge: VerifiedManualSync.Challenge? = null,
    batch: PhoneInventoryBatch? = null,
): Boolean {
    val appContext = context.applicationContext
    val dataClient = Wearable.getDataClient(appContext)
    return probeWearSyncEndpoint(
        challenge = challenge,
        batch = batch,
        transactionId = challenge?.transaction ?: batch?.id ?: UUID.randomUUID().toString(),
        sendRequest = { request -> Tasks.await(dataClient.putDataItem(request)) },
        cleanupRequest = { path ->
            val uri = Uri.Builder().scheme("wear").path(path).build()
            Tasks.await(dataClient.deleteDataItems(uri, DataClient.FILTER_LITERAL), 3, java.util.concurrent.TimeUnit.SECONDS)
        },
        connectionCheck = {
            // The capability listener is the coordinator's source of truth for reachability.
            // `connectedNodes` can lag right after the watch becomes reachable, so a node list
            // that is still catching up must not reject a watch the monitor already resolved.
            val monitorConfirmsReachable =
                WatchConnectionMonitor.isResolved && WatchConnectionMonitor.watchReachable.value
            monitorConfirmsReachable || checkConnection(appContext)
        },
    )
}

/**
 * Testable core of [checkWearSyncEndpoint]. The asynchronous Data Layer send is injected as
 * [sendRequest] so callers still await the real Task while pure logic can be exercised.
 */
internal suspend fun probeWearSyncEndpoint(
    sendRequest: suspend (PutDataRequest) -> Unit,
    connectionCheck: suspend () -> Boolean,
    cleanupRequest: suspend (String) -> Unit = {},
    transactionId: String = UUID.randomUUID().toString(),
    ackTimeoutMs: Long = 2 * DataLayerListenerService.HANDSHAKE_TIMEOUT_MS,
    challenge: VerifiedManualSync.Challenge? = null,
    batch: PhoneInventoryBatch? = null,
): Boolean = withContext(Dispatchers.IO) {
    if (!connectionCheck()) {
        Log.d("DataLayerSync", "Wear sync endpoint probe skipped: no connected Wear node")
        return@withContext false
    }

    val ackWaiter = SyncHandshakeManager.registerAckWaiter(transactionId)
    val requestPath = DataLayerPaths.buildPath(DataLayerPaths.SYNC_REQUEST_PREFIX, transactionId)
    try {
        val request = PutDataMapRequest.create(requestPath).apply {
            dataMap.putString("transactionId", transactionId)
            dataMap.putString("timestamp", System.currentTimeMillis().toString())
            dataMap.putBoolean("endpointProbe", true)
            SyncHandshakeManager.requestInventory(transactionId, batch, dataMap)
            challenge?.let {
                SyncHandshakeManager.challenges[transactionId] = it
                dataMap.putString(SyncProof.KEY, it.manifest)
            }
        }.asPutDataRequest().setUrgent()
        sendRequest(request)
        val acknowledged = awaitSyncAcknowledgment(ackWaiter, ackTimeoutMs)
        if (!acknowledged) {
            Log.d(
                "DataLayerSync",
                "Wear sync endpoint probe timed out after ${ackTimeoutMs}ms transaction=$transactionId",
            )
        }
        acknowledged
    } catch (cancellationException: CancellationException) {
        throw cancellationException
    } catch (exception: Exception) {
        Log.w("DataLayerSync", "Wear sync endpoint probe failed: ${exception.message}")
        false
    } finally {
        SyncHandshakeManager.cleanup(transactionId)
        SyncHandshakeManager.challenges.remove(transactionId)
        // A probe is a durable DataItem, not an ephemeral message. Remove only this probe,
        // including on cancellation, so it cannot be replayed as a stale handshake later.
        withContext(NonCancellable) {
            try {
                cleanupRequest(requestPath)
            } catch (exception: Exception) {
                Log.w("DataLayerSync", "Could not remove endpoint probe $transactionId: ${exception.message}")
            }
        }
    }
}

suspend fun sendExerciseMovement(
    dataClient: DataClient,
    movementRef: ExerciseMovementRef,
    movementJson: String,
    context: android.content.Context? = null,
) {
    val transactionId = UUID.randomUUID().toString()
    Log.d(
        "DataLayerSync",
        "Starting exercise movement sync, movementId=${movementRef.movementId}, transactionId=$transactionId"
    )
    try {
        require(movementRef.format == ExerciseMovementRef.FORMAT_WEAR_SKELETON_JSON) {
            "Unsupported exercise movement format: ${movementRef.format}"
        }
        require(movementRef.contentHash.equals(ExerciseMovementRef.contentHashFor(movementJson), ignoreCase = true)) {
            "Exercise movement content hash does not match the provided reference"
        }

        if (context != null && !checkConnection(context)) {
            throw SyncError.ConnectionError(transactionId)
        }

        val handshakeSuccess = sendSyncRequest(dataClient, transactionId, context)
        if (!handshakeSuccess) {
            throw SyncError.HandshakeError(transactionId)
        }

        val completionWaiter = SyncHandshakeManager.registerCompletionWaiter(transactionId)
        val errorWaiter = SyncHandshakeManager.registerErrorWaiter(transactionId)
        val chunks = compressedChunks(movementJson)

        val startPath = DataLayerPaths.buildPath(DataLayerPaths.EXERCISE_MOVEMENT_START_PREFIX, transactionId)
        val startRequest = PutDataMapRequest.create(startPath).apply {
            dataMap.putBoolean("isStart", true)
            dataMap.putInt("chunksCount", chunks.size)
            dataMap.putString("movementId", movementRef.movementId)
            dataMap.putString("contentHash", movementRef.contentHash)
            dataMap.putString("format", movementRef.format)
            dataMap.putInt("version", movementRef.version)
            dataMap.putString("timestamp", System.currentTimeMillis().toString())
            dataMap.putString("transactionId", transactionId)
        }.asPutDataRequest().setUrgent()
        Tasks.await(dataClient.putDataItem(startRequest))

        chunks.forEachIndexed { index, chunk ->
            val isLastChunk = index == chunks.lastIndex
            val chunkPath = DataLayerPaths.buildPath(
                DataLayerPaths.EXERCISE_MOVEMENT_CHUNK_PREFIX,
                transactionId,
                index
            )
            val request = PutDataMapRequest.create(chunkPath).apply {
                dataMap.putByteArray("chunk", chunk)
                dataMap.putInt("chunkIndex", index)
                dataMap.putBoolean("isLastChunk", isLastChunk)
                dataMap.putString("movementId", movementRef.movementId)
                dataMap.putString("contentHash", movementRef.contentHash)
                dataMap.putString("format", movementRef.format)
                dataMap.putInt("version", movementRef.version)
                dataMap.putString("timestamp", System.currentTimeMillis().toString())
                dataMap.putString("transactionId", transactionId)
            }.asPutDataRequest().setUrgent()
            Tasks.await(dataClient.putDataItem(request))
        }

        val completionTimeout = DataLayerListenerService.calculateCompletionTimeout(chunks.size)
        val result = withTimeoutOrNull(completionTimeout) {
            select<Pair<Boolean, String?>> {
                completionWaiter.onAwait.invoke {
                    Pair(true, null)
                }
                errorWaiter.onAwait.invoke { errorMessage ->
                    Pair(false, errorMessage)
                }
            }
        }

        when {
            result == null -> {
                throw SyncError.TimeoutError(transactionId, completionTimeout)
            }
            result.first -> {
                Log.d(
                    "DataLayerSync",
                    "Exercise movement sync completed, movementId=${movementRef.movementId}, transactionId=$transactionId"
                )
            }
            else -> {
                val errorMessage = result.second ?: "Unknown error"
                throw SyncError.ProcessingError(
                    transactionId,
                    "exercise movement sync",
                    Exception(errorMessage)
                )
            }
        }
    } catch (cancellationException: CancellationException) {
        throw cancellationException
    } catch (exception: Exception) {
        Log.e("DataLayerSync", "Error sending exercise movement", exception)
        throw exception
    } finally {
        SyncHandshakeManager.cleanup(transactionId)
        cleanupExerciseMovementTransactionDataItems(dataClient, transactionId)
    }
}

private suspend fun cleanupExerciseMovementTransactionDataItems(
    dataClient: DataClient,
    transactionId: String,
) {
    val transactionPaths = listOf(
        DataLayerPaths.buildPath(DataLayerPaths.SYNC_REQUEST_PREFIX, transactionId),
        DataLayerPaths.buildPath(DataLayerPaths.EXERCISE_MOVEMENT_START_PREFIX, transactionId),
        DataLayerPaths.buildPath(DataLayerPaths.EXERCISE_MOVEMENT_CHUNK_PREFIX, transactionId),
    )

    transactionPaths.forEach { path ->
        try {
            val uri = Uri.Builder()
                .scheme("wear")
                .path(path)
                .build()
            val deletedCount = Tasks.await(
                dataClient.deleteDataItems(uri, DataClient.FILTER_PREFIX)
            )
            Log.d(
                "DataLayerSync",
                "Cleaned up $deletedCount exercise movement DataItem(s) for path=$path transaction=$transactionId"
            )
        } catch (exception: Exception) {
            Log.w(
                "DataLayerSync",
                "Failed to clean up exercise movement DataItems for path=$path transaction=$transactionId: ${exception.message}"
            )
        }
    }
}

private fun compressedChunks(json: String) = splitCompressed(compressString(json))

private fun splitCompressed(bytes: ByteArray): List<ByteArray> {
    val chunkSize = 90_000
    return (bytes.indices step chunkSize).map { start ->
        bytes.copyOfRange(start, minOf(start + chunkSize, bytes.size))
    }
}

internal suspend fun awaitBackupOutcome(
    completion: CompletableDeferred<Unit>,
    error: CompletableDeferred<String>,
    timeoutMs: Long,
    probeAfterMs: Long = DataLayerListenerService.HANDSHAKE_TIMEOUT_MS,
    probe: suspend () -> Unit,
): Pair<Boolean, String?>? = withTimeoutOrNull(timeoutMs) {
    // A receiver can disappear after acknowledging all bytes but before committing them.
    // Wake its persisted-transaction recovery once, without resending the backup, stealing
    // the original waiters, or treating a probe ACK as proof of a successful import.
    val recovery = launch {
        delay(probeAfterMs)
        if (!completion.isCompleted && !error.isCompleted) {
            try {
                probe()
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (failure: Exception) {
                Log.w("DataLayerSync", "Recovery probe unavailable; still awaiting original receipt", failure)
            }
        }
    }
    try {
        select<Pair<Boolean, String?>> {
            completion.onAwait { true to null }
            error.onAwait { false to it }
        }
    } finally {
        recovery.cancel()
    }
}

suspend fun sendAppBackup(
    dataClient: DataClient,
    appBackup: AppBackup,
    context: android.content.Context? = null,
    onProgress: (SyncPhase, Float) -> Unit = { _, _ -> },
    onTransactionStarted: (String) -> Unit = {},
    hasFollowUp: Boolean = false,
    profilePosition: String? = null,
    phoneDisplaysPhases: Boolean = true,
    allowStoreReference: Boolean = false,
    onPayloadDigest: (String?) -> Unit = {},
    batchId: String? = null,
    remainingProfiles: List<String> = emptyList(),
) {
    val transactionId = UUID.randomUUID().toString()
    var transactionDataItemsMayExist = false
    try {
        // Resolve the destination profile and the published index from a single Profiles.index
        // read, then serialize the payload once. The sync request, start item, chunks and optional
        // payload identity all read from this one immutable snapshot, so a concurrent rename or
        // index edit cannot make the metadata disagree with the transmitted bytes.
        val indexSnapshot = context?.let { Profiles.index(it) }
        val sendSnapshot = resolvePhoneToWearSendSnapshot(appBackup, indexSnapshot)
        // This is the production full-backup path. Never let a v2 reference fall through to
        // legacy /appBackup DataItems: an older Wear process can receive retained items later.
        val frozenBackup = fromJSONtoAppBackup(sendSnapshot.payloadJson)
        when (val movementWire = classifyBackupMovementWire(frozenBackup)) {
            BackupMovementWireClassification.LegacyCompatible -> Unit
            BackupMovementWireClassification.RequiresV2 -> Unit // gated on the watch below
            is BackupMovementWireClassification.Invalid ->
                throw IllegalArgumentException(movementWire.reason)
        }
        Log.d("DataLayerSync", "Starting app backup, transactionId=$transactionId")
        sendSnapshot.identity?.let { identity ->
            Log.d(
                "DataLayerSync",
                "Frozen payload identity=$identity profileId=${sendSnapshot.profileId} transaction: $transactionId",
            )
        }

        // Check if watch is connected before attempting sync
        // This prevents sync attempts when watch is not available (e.g., during app uninstall)
        if (context != null) {
            val hasConnection = checkConnection(context)
            if (!hasConnection) {
                Log.d("DataLayerSync", "Watch not connected — aborting app backup (transaction: $transactionId); worker will retry")
                throw SyncError.ConnectionError(transactionId)
            }
        }

        // Checked after the connection, so an absent watch is retried rather than called outdated.
        if (classifyBackupMovementWire(frozenBackup) == BackupMovementWireClassification.RequiresV2 &&
            (context == null || !connectedWatchesAcceptMovementBundles(context))
        ) throw MovementV2SyncDeferredException()
        transactionDataItemsMayExist = true

        SyncHandshakeManager.registerProgressListener(transactionId, onProgress)
        cleanupAbandonedAppBackupPayloadDataItems(dataClient)
        onTransactionStarted(transactionId)
        
        val negotiated = if (allowStoreReference && batchId != null && context != null) {
            val node = runCatching { Tasks.await(Wearable.getNodeClient(context).connectedNodes).singleOrNull() }.getOrNull()
            PhoneInventoryBatch.take(batchId, sendSnapshot.profileId, node?.id)
        } else null
        // Hash only the frozen logical backup. The watch can prepare its offer in parallel.
        val payloadDigest = coroutineScope {
            val digest = async(Dispatchers.Default) {
                if (sendSnapshot.identity == null) null
                else runCatching { PhoneToWearContentDigest.of(frozenBackup) }.getOrNull()
            }
            if (negotiated != null) {
                Log.d("DataLayerSync", "Using negotiated profile inventory tx=$transactionId")
                PhoneToWatchSyncCoordinator.expectWearTransferStart(transactionId, acknowledged = false)
            } else if (!sendSyncRequest(
                    dataClient, transactionId, context, hasFollowUp,
                    sendSnapshot.profileId, sendSnapshot.profileName, profilePosition, batchId, remainingProfiles,
                )
            ) throw SyncError.HandshakeError(transactionId, 0)
            digest.await()
        }
        onPayloadDigest(payloadDigest)
        // Register completion and error waiters BEFORE sending data
        val completionWaiter = SyncHandshakeManager.registerCompletionWaiter(transactionId)
        val errorWaiter = SyncHandshakeManager.registerErrorWaiter(transactionId)

        val offer = negotiated ?: SyncHandshakeManager.takeSharedStoreOffer(transactionId)
        val compact = if (allowStoreReference && context != null && offer != null &&
            frozenBackup.IncludeWorkoutStore != false && sendSnapshot.identity != null
        ) runCatching {
            val peer = Tasks.await(Wearable.getNodeClient(context).connectedNodes).singleOrNull()
            if (peer?.id != offer.node) return@runCatching null
            offer.delta?.let { reply ->
                val inventory = if (offer.replay == null) reply else {
                    DeltaReplay.resolveOffer(requireNotNull(sendSnapshot.profileId), reply)
                }
                SharedStoreTransfer.incremental(
                    sendSnapshot.payloadJson, appBackup.WorkoutStore, frozenBackup, offer.store, inventory, offer.replay,
                )
            } ?: SharedStoreTransfer.encode(
                sendSnapshot.payloadJson, appBackup.WorkoutStore, frozenBackup.WorkoutStore, offer.store,
            )?.let { SharedStoreTransfer.Packet(it, true, 0, 0) }
        }.onFailure { Log.w("DataLayerSync", "Using full payload after invalid offer", it) }.getOrNull() else null
        val chunks = compact?.bytes?.let(::splitCompressed) ?: compressedChunks(sendSnapshot.payloadJson)
        Log.d("DataLayerSync", "Backup sharedReference=${compact?.shared == true} " +
            "reusedSessions=${compact?.sessions ?: 0} reusedAssets=${compact?.assets ?: 0} " +
            "chunks=${chunks.size} bytes=${chunks.sumOf { it.size }} offerBytes=${offer?.delta?.size} tx=$transactionId")

        // A negotiated small packet can travel with its start metadata, preventing an
        // out-of-order chunk and avoiding another Data Layer delivery.
        val inline = compact != null && offer?.replay != null && chunks.singleOrNull()?.let {
            it.size <= 32_000 && sendSnapshot.profileIndexJson.orEmpty().toByteArray().size <= 32_000
        } == true
        val startPath = DataLayerPaths.buildPath(DataLayerPaths.APP_BACKUP_START_PREFIX, transactionId)
        val startRequest = PutDataMapRequest.create(startPath).apply {
            dataMap.putBoolean("isStart", true)
            dataMap.putInt("chunksCount", chunks.size)
            dataMap.putString("timestamp", System.currentTimeMillis().toString())
            dataMap.putString("transactionId", transactionId)
            // Wear negotiates acknowledged progress when this start item arrives (the SYNC_REQUEST
            // flag alone is not enough: the receiver begins its per-transaction session here).
            // Without this marker it never publishes SYNC_PROGRESS, so the phone stays at 0%.
            dataMap.putBoolean(DataLayerPaths.SYNC_PROGRESS_CAPABILITY_KEY, true)
            dataMap.putBoolean(DataLayerPaths.SYNC_RECEIPT_CLOCK_KEY, true)
            if (negotiated != null) {
                dataMap.putBoolean(ProfileInventoryBatch.KEY, true)
                dataMap.putBoolean("hasFollowUp", hasFollowUp)
            }
            dataMap.putBoolean(DataLayerPaths.SYNC_PHASE_DISPLAY_KEY, phoneDisplaysPhases)
            // Pin the profile destination on the start item. Wear keeps the receiver's active
            // profile unchanged and applies the backup to this named profile's database/store.
            sendSnapshot.profileId?.let { dataMap.putString(PROFILE_ID_KEY, it) }
            sendSnapshot.profileName?.let { dataMap.putString(PROFILE_NAME_KEY, it) }
            profilePosition?.let { dataMap.putString(SYNC_PROFILE_POSITION_KEY, it) }
            sendSnapshot.profileIndexJson?.let { dataMap.putString(PROFILE_INDEX_JSON_KEY, it) }
            // The watch echoes this only after applying the payload, so the phone can confirm
            // delivery of this exact content rather than guessing from a store hash. A digest that
            // cannot be formed is omitted (never guessed) so the profile is simply resent later.
            payloadDigest?.let { dataMap.putString(PAYLOAD_DIGEST_KEY, it) }
            if (inline) {
                dataMap.putByteArray("chunk", chunks.single())
                dataMap.putInt("chunkIndex", 0)
                dataMap.putBoolean("isLastChunk", true)
            }
        }.asPutDataRequest().setUrgent()

        Tasks.await(dataClient.putDataItem(startRequest))
        onProgress(SyncPhase.TRANSFERRING, 0f)

        // Send chunks with indices
        if (!inline) chunks.forEachIndexed { index, chunk ->
            val isLastChunk = index == chunks.size - 1
            val chunkPath = DataLayerPaths.buildPath(DataLayerPaths.APP_BACKUP_CHUNK_PREFIX, transactionId, index)

            val request = PutDataMapRequest.create(chunkPath).apply {
                dataMap.putByteArray("chunk", chunk)
                dataMap.putInt("chunkIndex", index)
                if(isLastChunk) {
                    dataMap.putBoolean("isLastChunk", true)
                }
                dataMap.putString("timestamp", System.currentTimeMillis().toString())
                dataMap.putString("transactionId", transactionId)
                sendSnapshot.profileId?.let { dataMap.putString(PROFILE_ID_KEY, it) }
                sendSnapshot.profileName?.let { dataMap.putString(PROFILE_NAME_KEY, it) }
            }.asPutDataRequest().setUrgent()

            Tasks.await(dataClient.putDataItem(request))

        }
        // Stay on TRANSFERRING until the Wear confirms it has every chunk and moved to
        // processing (SYNC_PHASE PROCESSING message): only that confirmation means the
        // sent packages were actually received, not just that the bytes left the phone.
        // No local fallback: DataItem delivery to the Wear trails the send loop by
        // seconds per chunk, so a timer here fires mid-transfer and freezes the
        // progress below 100%. A truly lost message just skips the PROCESSING step;
        // the completion ack still ends the sync.

        // Wear can spend several minutes applying a full backup after every chunk has arrived.
        // Keep one bounded completion wait instead of interpreting short processing waits as
        // separate failures and eventually causing WorkManager to resend the entire backup.
        val completionTimeout = DataLayerListenerService.MAX_COMPLETION_TIMEOUT_MS
        Log.d("DataLayerSync", "Using full-backup completion timeout: ${completionTimeout}ms for ${chunks.size} chunks, transaction: $transactionId")

        // Wait for completion or an error. Retry only explicitly reported missing chunks.
        var retryAttempt = 0
        val maxRetries = 5 // Increased from 3 to 5 for better recovery
        var currentCompletionWaiter = completionWaiter
        var currentErrorWaiter = errorWaiter

        while (retryAttempt <= maxRetries) {
            val result = awaitBackupOutcome(currentCompletionWaiter, currentErrorWaiter, completionTimeout) {
                if (context != null) {
                    Log.d("DataLayerSync", "Probing Wear while awaiting backup commit: $transactionId")
                    checkWearSyncEndpoint(context)
                }
            }

            // Check if completion was already received (select handles this, but we check for logging)
            if (currentCompletionWaiter.isCompleted && result?.first != true) {
                Log.d("DataLayerSync", "Completion waiter was already completed for backup transaction: $transactionId")
                SyncHandshakeManager.cleanup(transactionId)
                return
            }
            
            when {
                result == null -> {
                    Log.e("DataLayerSync", "Completion timeout for backup transaction: $transactionId")
                    SyncHandshakeManager.cleanup(transactionId)
                    throw SyncError.TimeoutError(transactionId, completionTimeout)
                }
                result.first -> {
                    // Completion received
                    Log.d("DataLayerSync", "Sync completed successfully for backup transaction: $transactionId")
                    SyncHandshakeManager.cleanup(transactionId)
                    return
                }
                else -> {
                    // Error received
                    val errorMessage = result.second ?: "Unknown error"
                    Log.e("DataLayerSync", "Sync error for backup transaction: $transactionId, error: $errorMessage (attempt $retryAttempt)")
                    
                    // Check if it's a missing chunks error and we can retry
                    if (errorMessage.startsWith("MISSING_CHUNKS:") && retryAttempt < maxRetries) {
                        val missingIndices = parseMissingChunks(errorMessage)
                        if (missingIndices.isNotEmpty()) {
                            // Check if completion was already received before starting retry
                            if (SyncHandshakeManager.hasCompletion(transactionId)) {
                                Log.d("DataLayerSync", "Completion already received before retry for transaction: $transactionId")
                                SyncHandshakeManager.cleanup(transactionId)
                                return
                            }
                            
                            Log.d("DataLayerSync", "Attempting retry ${retryAttempt + 1} for missing chunks: $missingIndices")
                            try {
                                // Register new waiters for the retry attempt
                                // registerCompletionWaiter now handles race conditions atomically
                                currentCompletionWaiter = SyncHandshakeManager.registerCompletionWaiter(transactionId)
                                currentErrorWaiter = SyncHandshakeManager.registerErrorWaiter(transactionId)
                                
                                // Check immediately after registration if completion was already received
                                // This handles the case where completion arrives between error and retry registration
                                if (currentCompletionWaiter.isCompleted) {
                                    Log.d("DataLayerSync", "Completion already received when registering retry waiter for transaction: $transactionId")
                                    SyncHandshakeManager.cleanup(transactionId)
                                    return
                                }
                                
                                retryMissingChunks(dataClient, transactionId, missingIndices, chunks)
                                retryAttempt++
                                // Exponential backoff with jitter: 500ms, 1000ms, 2000ms, 4000ms, 8000ms
                                val baseDelay = 500L * (1 shl (retryAttempt - 1))
                                val jitter = (0..200).random().toLong()
                                delay(baseDelay + jitter)
                                Log.d("DataLayerSync", "Retry delay: ${baseDelay + jitter}ms for attempt $retryAttempt")
                                
                                // Check again before continuing loop (completion might have arrived during retry)
                                if (currentCompletionWaiter.isCompleted) {
                                    Log.d("DataLayerSync", "Completion received during retry for transaction: $transactionId")
                                    SyncHandshakeManager.cleanup(transactionId)
                                    return
                                }
                                
                                continue
                            } catch (retryException: Exception) {
                                Log.e("DataLayerSync", "Retry failed: ${retryException.message}", retryException)
                                SyncHandshakeManager.cleanup(transactionId)
                                throw Exception("Sync failed after retry attempt: ${retryException.message}")
                            }
                        }
                    }
                    
                    // Not a retryable error or max retries reached
                    SyncHandshakeManager.cleanup(transactionId)
                    val syncError = when {
                        errorMessage.startsWith("MISSING_CHUNKS:") -> {
                            val missingIndices = parseMissingChunks(errorMessage)
                            // Parse expected and received from error message
                            val expectedMatch = Regex("Expected (\\d+) chunks").find(errorMessage)
                            val receivedMatch = Regex("received (\\d+)").find(errorMessage)
                            val expected = expectedMatch?.groupValues?.get(1)?.toIntOrNull() ?: chunks.size
                            val received = receivedMatch?.groupValues?.get(1)?.toIntOrNull() ?: (chunks.size - missingIndices.size)
                            SyncError.ChunkError(transactionId, missingIndices, expected, received, retryAttempt)
                        }
                        else -> SyncError.ProcessingError(transactionId, "app backup sync", Exception(errorMessage), retryAttempt)
                    }
                    throw syncError
                }
            }
        }
    } catch (cancellationException: CancellationException) {
        SyncHandshakeManager.cleanup(transactionId)
        cancellationException.printStackTrace()
        throw cancellationException
    } catch (exception: Exception) {
        SyncHandshakeManager.cleanup(transactionId)
        Log.e("DataLayerSync", "Error sending app backup", exception)
        throw exception
    } finally {
        if (transactionDataItemsMayExist) {
            cleanupAppBackupTransactionDataItems(dataClient, transactionId)
        }
    }
}

private suspend fun cleanupAbandonedAppBackupPayloadDataItems(dataClient: DataClient) {
    listOf(
        DataLayerPaths.APP_BACKUP_START_PREFIX,
        DataLayerPaths.APP_BACKUP_CHUNK_PREFIX
    ).forEach { pathPrefix ->
        try {
            val uri = Uri.Builder()
                .scheme("wear")
                .path(pathPrefix)
                .build()
            val deletedCount = Tasks.await(
                dataClient.deleteDataItems(uri, DataClient.FILTER_PREFIX)
            )
            if (deletedCount > 0) {
                Log.d(
                    "DataLayerSync",
                    "Removed $deletedCount abandoned app-backup DataItem(s) for prefix=$pathPrefix"
                )
            }
        } catch (exception: Exception) {
            Log.w(
                "DataLayerSync",
                "Failed to remove abandoned app-backup DataItems for prefix=$pathPrefix: ${exception.message}"
            )
        }
    }
}

private suspend fun cleanupAppBackupTransactionDataItems(
    dataClient: DataClient,
    transactionId: String
) {
    val transactionPaths = listOf(
        DataLayerPaths.buildPath(DataLayerPaths.SYNC_REQUEST_PREFIX, transactionId),
        DataLayerPaths.buildPath(DataLayerPaths.APP_BACKUP_START_PREFIX, transactionId),
        DataLayerPaths.buildPath(DataLayerPaths.APP_BACKUP_CHUNK_PREFIX, transactionId)
    )

    transactionPaths.forEach { path ->
        try {
            val uri = Uri.Builder()
                .scheme("wear")
                .path(path)
                .build()
            val deletedCount = Tasks.await(
                dataClient.deleteDataItems(uri, DataClient.FILTER_PREFIX)
            )
            Log.d(
                "DataLayerSync",
                "Cleaned up $deletedCount DataItem(s) for path=$path transaction=$transactionId"
            )
        } catch (exception: Exception) {
            Log.w(
                "DataLayerSync",
                "Failed to clean up DataItems for path=$path transaction=$transactionId: ${exception.message}"
            )
        }
    }
}

/**
 * Parses missing chunk indices from error message
 * Expected format: "MISSING_CHUNKS: Expected 10 chunks, received 7. Missing indices: [2, 5, 7]"
 */
private fun parseMissingChunks(errorMessage: String): List<Int> {
    return try {
        val indicesPattern = Regex("Missing indices: \\[(\\d+(?:, \\d+)*)\\]")
        val match = indicesPattern.find(errorMessage)
        match?.groupValues?.get(1)?.split(", ")?.mapNotNull { it.toIntOrNull() } ?: emptyList()
    } catch (e: Exception) {
        Log.e("DataLayerSync", "Failed to parse missing chunks from error message: $errorMessage", e)
        emptyList()
    }
}

/**
 * Retries sending specific missing chunks
 */
private suspend fun retryMissingChunks(
    dataClient: DataClient,
    transactionId: String,
    missingIndices: List<Int>,
    chunks: List<ByteArray>
) {
    if (missingIndices.isEmpty()) {
        Log.w("DataLayerSync", "retryMissingChunks called with empty missing indices list")
        return
    }

    Log.d("DataLayerSync", "Retrying ${missingIndices.size} missing chunks for transaction: $transactionId, indices: $missingIndices")

    // Register new waiters for retry attempt
    val completionWaiter = SyncHandshakeManager.registerCompletionWaiter(transactionId)
    val errorWaiter = SyncHandshakeManager.registerErrorWaiter(transactionId)

    // Send missing chunks one by one
    missingIndices.forEachIndexed { retryIndex, chunkIndex ->
        if (chunkIndex < 0 || chunkIndex >= chunks.size) {
            Log.e("DataLayerSync", "Invalid chunk index in retry: $chunkIndex (total chunks: ${chunks.size})")
            return@forEachIndexed
        }

        val chunk = chunks[chunkIndex]
        val isLastRetryChunk = retryIndex == missingIndices.size - 1

        val chunkPath = DataLayerPaths.buildPath(
            DataLayerPaths.APP_BACKUP_CHUNK_PREFIX,
            transactionId,
            chunkIndex
        )
        val request = PutDataMapRequest.create(chunkPath).apply {
            dataMap.putByteArray("chunk", chunk)
            dataMap.putInt("chunkIndex", chunkIndex)
            dataMap.putBoolean("isRetry", true)
            if (isLastRetryChunk) {
                dataMap.putBoolean("isLastRetryChunk", true)
            }
            dataMap.putString("timestamp", System.currentTimeMillis().toString())
            dataMap.putString("transactionId", transactionId)
        }.asPutDataRequest().setUrgent()

        dataClient.putDataItem(request)

        if (!isLastRetryChunk) {
            delay(500)
        }
    }

    // Small delay after last retry chunk
    delay(100)
    Log.d("DataLayerSync", "Finished sending retry chunks for transaction: $transactionId")
}

