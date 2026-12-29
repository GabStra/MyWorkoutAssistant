package com.gabstra.myworkoutassistant.sync

import com.gabstra.myworkoutassistant.shared.datalayer.SyncVerification
import com.gabstra.myworkoutassistant.shared.sync.SyncProof
import android.content.Context
import android.util.Log
import androidx.core.content.edit
import androidx.work.WorkInfo
import androidx.work.WorkManager
import android.net.Uri
import com.gabstra.myworkoutassistant.checkWearSyncEndpoint
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.utils.sync.WatchConnectionMonitor
import com.gabstra.myworkoutassistant.shared.datalayer.DataLayerPaths
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.calculateWorkoutStoreHash
import com.gabstra.myworkoutassistant.shared.sync.PhoneToWearContentDigest
import com.gabstra.myworkoutassistant.shared.datalayer.StagedPhaseDisplay
import com.gabstra.myworkoutassistant.shared.datalayer.SyncPhase
import com.gabstra.myworkoutassistant.shared.datalayer.SyncUiGateDevice
import com.gabstra.myworkoutassistant.shared.datalayer.SyncUiGateMetadata
import com.gabstra.myworkoutassistant.shared.datalayer.SyncUiGateRuntime
import com.gabstra.myworkoutassistant.shared.datalayer.SyncProgressSession
import com.gabstra.myworkoutassistant.shared.datalayer.SyncProgressUpdate
import com.gabstra.myworkoutassistant.shared.datalayer.WearProgressAcceptanceSession
import androidx.room.withTransaction
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.sync.HistorySyncSnapshot
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicLong
import java.util.concurrent.atomic.AtomicReference
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.PutDataMapRequest
import com.google.android.gms.wearable.Wearable

/**
 * Coordinates automatic phoneâ†’Wear sync after phone-originated persistence:
 * debounced enqueue when idle, a single replaceable pending follow-up while sync is running,
 * and one follow-up enqueue after a successful sync when pending was set.
 */
object PhoneToWatchSyncCoordinator {
    data class ManualSyncUiState(
        val phase: SyncPhase,
        val progress: Float,
        /** Display label for the current transfer, including its position in the planned chain. */
        val profileName: String? = null,
        // Worker transactions start only after connection verification. The initial probe
        // may run before the capability listener has resolved reachability.
        val peerReachable: Boolean = true,
        val verification: SyncVerification? = null,
    )

    private const val TAG = "PhoneToWatchSyncCoordinator"
    private const val DEBOUNCE_MS = 30_000L
    /** Defer follow-up enqueue until [MobileSyncToWatchWorker.doWork] has returned so WorkManager is not still RUNNING. */
    private const val FOLLOW_UP_ENQUEUE_DELAY_MS = 100L
    private const val PREFS_NAME = "phone_to_watch_sync_coordinator"
    private const val KEY_PENDING_FOLLOW_UP = "pending_follow_up_sync"
    private const val KEY_PENDING_MANUAL_OVERRIDE = "pending_manual_override_sync"
    private const val KEY_LAST_REQUESTED_AUTO_FINGERPRINT = "last_requested_auto_fingerprint"
    private const val KEY_LAST_COMPLETED_AUTO_FINGERPRINT = "last_completed_auto_fingerprint"

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private val phaseDisplay = StagedPhaseDisplay(
        scope = scope,
        locallyAnnouncedPhase = SyncPhase.CONNECTING,
        gateDevice = SyncUiGateDevice.PHONE,
        gateMetadata = {
            SyncUiGateMetadata(
                transactionId = activeTransactionId.get(),
                profileName = activeProfileName.get(),
            )
        },
    )
    private val mutex = Mutex()
    private var debounceJob: Job? = null
    private val pendingFollowUp = AtomicBoolean(false)
    private val pendingManualOverride = AtomicBoolean(false)
    private val isWorkerRunning = AtomicBoolean(false)
    private val activeTransactionId = AtomicReference<String?>(null)
    /** Bumped by [cancelManualSyncToWatch] so a probe that finishes late cannot start work. */
    private val manualSyncGeneration = AtomicLong(0L)
    private val terminalUiGeneration = TerminalSyncUiGeneration()
    private val activeProfileName = AtomicReference<String?>(null)
    private val progressSession = SyncProgressSession()
    private val progressSessionLock = Any()
    private val wearProgressAcceptance = WearProgressAcceptanceSession()
    private val automaticSyncState = AutomaticSyncFingerprintState()
    @Volatile private var activeWorkerSyncState = AtomicReference<ManualSyncUiState?>(null)
    // The next profile can start while the previous phase is still staged.
    private val displayedPhase = MutableStateFlow<Pair<String?, SyncPhase>?>(null)
    private val _manualSyncProgress = MutableStateFlow<Float?>(null)
    val manualSyncProgress = _manualSyncProgress.asStateFlow()
    @Volatile internal var overlayResumed = false

    internal fun showsCompletionFor(transactionId: String): Boolean =
        overlayResumed && activeTransactionId.get() == transactionId

    private val _manualSyncUiState = MutableStateFlow<ManualSyncUiState?>(null)
    val manualSyncUiState = _manualSyncUiState.asStateFlow()
    private val _isSyncingToWatch = MutableStateFlow(false)
    val isSyncingToWatch = _isSyncingToWatch.asStateFlow()

    private var installed = false

    private fun setPendingFollowUp(context: Context, pending: Boolean) {
        pendingFollowUp.set(pending)
        context.applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE).edit {
            putBoolean(KEY_PENDING_FOLLOW_UP, pending)
        }
    }

    private fun setPendingManualOverride(context: Context, pending: Boolean) {
        pendingManualOverride.set(pending)
        context.applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE).edit {
            putBoolean(KEY_PENDING_MANUAL_OVERRIDE, pending)
        }
    }

    private fun clearPendingSyncFlags(context: Context) {
        pendingFollowUp.set(false)
        pendingManualOverride.set(false)
        context.applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE).edit {
            putBoolean(KEY_PENDING_FOLLOW_UP, false)
            putBoolean(KEY_PENDING_MANUAL_OVERRIDE, false)
        }
    }

    private fun setLastRequestedAutomaticFingerprint(context: Context, fingerprint: String?) {
        automaticSyncState.lastRequestedFingerprint = fingerprint
        context.applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE).edit {
            putString(KEY_LAST_REQUESTED_AUTO_FINGERPRINT, fingerprint)
        }
    }

    private fun setLastCompletedAutomaticFingerprint(context: Context, fingerprint: String?) {
        automaticSyncState.lastCompletedFingerprint = fingerprint
        context.applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE).edit {
            putString(KEY_LAST_COMPLETED_AUTO_FINGERPRINT, fingerprint)
        }
    }

    /** Fingerprint of the persisted workout store that the watch last received successfully. */
    internal fun lastSyncedWorkoutStoreFingerprint(context: Context): String? {
        val prefs = context.applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        return prefs.getString(KEY_LAST_COMPLETED_AUTO_FINGERPRINT, null)
    }

    private fun restoreAutomaticFingerprintState(context: Context) {
        val prefs = context.applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        automaticSyncState.lastRequestedFingerprint = prefs.getString(KEY_LAST_REQUESTED_AUTO_FINGERPRINT, null)
        automaticSyncState.lastCompletedFingerprint = prefs.getString(KEY_LAST_COMPLETED_AUTO_FINGERPRINT, null)
    }

    /**
     * Fingerprint of every profile's complete payload, not only its workout store.
     *
     * The previous store-only hash could not see history/schedule/record changes, so those edits
     * never scheduled a sync. Hashing the same content digest the watch confirms also keeps the
     * automatic de-duplication aligned with what a transfer would actually prove.
     */
    private suspend fun calculatePersistedWorkoutStoreFingerprint(context: Context): String {
        return withContext(Dispatchers.IO) {
            val appContext = context.applicationContext
            Profiles.profiles(appContext).map { profile ->
                val digest = runCatching {
                    buildPhoneProfileSyncPayload(
                        context = appContext,
                        targetProfile = profile,
                        isManualSync = false,
                        runAttemptCount = 0,
                        captureGeneration = false,
                        includeExerciseMovements = true,
                    ).let { payload -> PhoneToWearContentDigest.of(payload.appBackup) }
                }.getOrDefault("unreadable")
                "${profile.id}:$digest"
            }.joinToString(separator = "|")
        }
    }

    private suspend fun hasRunningSyncWork(context: Context): Boolean =
        WorkManager.getInstance(context.applicationContext)
            .getWorkInfosByTagFlow(MobileSyncToWatchWorker.SYNC_TAG)
            .first()
            .any { workInfo -> workInfo.state == WorkInfo.State.RUNNING }

    /**
     * Subscribes to WorkManager state for the mobile sync worker. Call once from [android.app.Activity.onCreate] or equivalent.
     */
    fun install(context: Context) {
        if (installed) return
        installed = true
        val appContext = context.applicationContext
        SyncUiGateRuntime.install(appContext)
        WatchConnectionMonitor.install(appContext)
        restoreAutomaticFingerprintState(appContext)
        scope.launch {
            WorkManager.getInstance(appContext)
                .getWorkInfosByTagFlow(MobileSyncToWatchWorker.SYNC_TAG)
                .collect { infos ->
                    val running = infos.any { it.state == WorkInfo.State.RUNNING }
                    isWorkerRunning.set(running)
                }
        }
        scope.launch {
            delay(400)
            val prefs = appContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            val hadPendingManualOverride = prefs.getBoolean(KEY_PENDING_MANUAL_OVERRIDE, false)
            val hadPendingFollowUp = prefs.getBoolean(KEY_PENDING_FOLLOW_UP, false)
            if (hadPendingManualOverride || hadPendingFollowUp) {
                mutex.withLock {
                    clearPendingSyncFlags(appContext)
                }
            }
            if (hadPendingManualOverride) {
                MobileSyncToWatchWorker.enqueueManual(appContext)
                Log.d(TAG, "install: had persisted manual override, enqueued immediate mobile sync to watch")
            } else if (Profiles.profiles(appContext).any { HistorySyncConflictStore.pending(appContext, it.id) != null }) {
                // A manual restore (including one made by a previous release) can leave the
                // workout-store fingerprint unchanged. Recheck pending profiles after restart.
                MobileSyncToWatchWorker.enqueue(appContext)
            } else if (automaticSyncState.hasUnsentAutomaticState()) {
                // The persisted request fingerprint survives a process restart even when the
                // in-memory debounce timer did not. Without this recovery, a settings save made
                // just before the app was killed would never reach the watch.
                MobileSyncToWatchWorker.enqueue(appContext, automaticSyncState.lastRequestedFingerprint)
                Log.d(TAG, "install: enqueued persisted unsent automatic state")
            } else if (hadPendingFollowUp) {
                Log.d(TAG, "install: dropped stale pending follow-up because latest automatic state was already sent")
            }
        }
    }

    /**
     * Called after phone-originated data has been persisted. Debounces and enqueues [MobileSyncToWatchWorker], or sets a
     * single replaceable pending follow-up if a sync is already running.
     */
    suspend fun onPhoneDataPersisted(context: Context, explicitHistoryChange: Boolean = false) {
        // Publish the profile list first and unconditionally: it is tiny, idempotent, and a
        // watch that has never seen it cannot show which profile it is following.
        pushProfileIndexToWatches(context)
        if (!explicitHistoryChange && PhoneSyncToWatchSuppressor.shouldSuppressPhoneToWatchSync()) {
            Log.d(TAG, "onPhoneDataPersisted: skipped (Wear-inbound apply)")
            return
        }
        val appContext = context.applicationContext
        // Check every profile for changes. The worker filters out confirmed payloads.
        val latestFingerprint = calculatePersistedWorkoutStoreFingerprint(appContext)
        mutex.withLock {
            if (automaticSyncState.shouldSkipNewAutomaticRequest(latestFingerprint)) {
                Log.d(TAG, "onPhoneDataPersisted: skipped duplicate automatic state fingerprint=$latestFingerprint")
                return
            }
            setLastRequestedAutomaticFingerprint(appContext, latestFingerprint)
            if (isWorkerRunning.get()) {
                setPendingFollowUp(appContext, true)
                Log.d(TAG, "onPhoneDataPersisted: sync running, pending follow-up set for fingerprint=$latestFingerprint")
                return
            }
            debounceJob?.cancel()
            val requestedFingerprint = latestFingerprint
            val scheduledJob = scope.launch {
                delay(DEBOUNCE_MS)
                val currentJob = currentCoroutineContext()[Job]
                mutex.withLock {
                    try {
                        if (!explicitHistoryChange && PhoneSyncToWatchSuppressor.shouldSuppressPhoneToWatchSync()) {
                            return@withLock
                        }
                        if (automaticSyncState.lastRequestedFingerprint != requestedFingerprint) {
                            Log.d(TAG, "debounce completed after newer automatic state replaced fingerprint=$requestedFingerprint")
                            return@withLock
                        }
                        if (!automaticSyncState.hasUnsentAutomaticState()) {
                            Log.d(TAG, "debounce completed but automatic state was already covered fingerprint=$requestedFingerprint")
                            return@withLock
                        }
                        if (isWorkerRunning.get()) {
                            setPendingFollowUp(appContext, true)
                            Log.d(TAG, "debounce completed while sync running, pending follow-up set for fingerprint=$requestedFingerprint")
                        } else {
                            MobileSyncToWatchWorker.enqueue(appContext, requestedFingerprint)
                            Log.d(TAG, "debounce completed, enqueued mobile sync to watch for fingerprint=$requestedFingerprint")
                        }
                    } finally {
                        if (debounceJob === currentJob) {
                            debounceJob = null
                        }
                    }
                }
            }
            debounceJob = scheduledJob
        }
    }

    /**
     * Cancels an in-flight debounced sync timer and runs the unsent automatic state immediately
     * (or sets a pending follow-up if a sync is already running). It also recovers an unsent
     * fingerprint left by a previous process; when every request has already completed it does
     * nothing, so a lifecycle pause does not enqueue a redundant full sync.
     */
    suspend fun flushDebouncedSyncToWatch(context: Context) {
        if (PhoneSyncToWatchSuppressor.shouldSuppressPhoneToWatchSync()) {
            return
        }
        val appContext = context.applicationContext
        mutex.withLock {
            val hadPendingDebounce = debounceJob != null
            debounceJob?.cancel()
            debounceJob = null
            val hasUnsentState = automaticSyncState.hasUnsentAutomaticState()
            if (!hadPendingDebounce && !hasUnsentState) {
                return@withLock
            }
            if (!hasUnsentState) {
                Log.d(TAG, "flush: skipped because pending debounce was already covered by a successful sync")
                return@withLock
            }
            if (isWorkerRunning.get()) {
                setPendingFollowUp(appContext, true)
                Log.d(TAG, "flush: sync running, pending follow-up set")
            } else {
                MobileSyncToWatchWorker.enqueue(appContext, automaticSyncState.lastRequestedFingerprint)
                Log.d(TAG, "flush: enqueued unsent automatic state")
            }
        }
    }

    /**
     * User chose "Sync with Watch" from the menu: cancel debounce and ensure a sync runs (or pending tail if busy).
     */
    suspend fun requestManualSyncToWatch(context: Context): Boolean {
        val appContext = context.applicationContext
        val requestGeneration = manualSyncGeneration.get()
        val hasRunningWork = hasRunningSyncWork(appContext)
        mutex.withLock {
            debounceJob?.cancel()
            debounceJob = null
            if (hasRunningWork || isWorkerRunning.get()) {
                activeWorkerSyncState.get()?.let(::setManualSyncState)
                Log.d(TAG, "manual sync: attached foreground state to running worker")
                return true
            }
        }

        if (WatchConnectionMonitor.isResolved && !WatchConnectionMonitor.watchReachable.value) {
            Log.d(TAG, "manual sync: watch not reachable (capability listener); not starting")
            clearManualSyncState()
            return false
        }
        if (manualSyncGeneration.get() != requestGeneration) {
            Log.d(TAG, "manual sync: cancelled before endpoint probe; not starting")
            return false
        }
        // Show the overlay as soon as the user asks: the Wear endpoint probe and WorkManager
        // start-up below take seconds, and a dead gap after the tap reads as a broken button.
        val challenge = withContext(Dispatchers.IO) {
            if (pendingFollowUp.get() || pendingManualOverride.get()) null
            else VerifiedManualSync.candidate(appContext)
        }
        if (manualSyncGeneration.get() != requestGeneration) return false
        val probing = ManualSyncUiState(
            SyncPhase.CONNECTING, 0f, activeProfileName.get(),
            peerReachable = WatchConnectionMonitor.watchReachable.value,
            verification = challenge?.let { SyncVerification.VERIFYING },
        )
        setManualSyncState(probing)
        val batch = PhoneInventoryBatch(Profiles.profiles(appContext).map { it.id })
        val reachable = coroutineScope {
            if (challenge == null) launch(Dispatchers.IO) {
                try {
                    for (profile in batch.profiles) {
                        val db = AppDatabase.getDatabase(appContext, profile)
                        db.withTransaction { HistorySyncSnapshot.warm(db) }
                    }
                } catch (e: Exception) {
                    if (e is kotlinx.coroutines.CancellationException) throw e
                    Log.w("DataLayerSync", "Proof warmup unavailable; validate during send", e)
                }
            }
            checkWearSyncEndpoint(appContext, challenge, batch)
        }
        if (!reachable) {
            Log.d(TAG, "manual sync: Wear endpoint unavailable; foreground sync not started")
            clearManualSyncState()
            return false
        }
        if (!probing.peerReachable) {
            // Never replace a newer worker phase or bring back a cancelled overlay.
            _manualSyncUiState.compareAndSet(probing, probing.copy(peerReachable = true))
        }
        val verifiedProfiles = withContext(Dispatchers.IO) { challenge?.verifiedProfiles(appContext).orEmpty() }
        val activeWork = WorkManager.getInstance(appContext)
            .getWorkInfosByTagFlow(MobileSyncToWatchWorker.SYNC_TAG).first().filterNot { it.state.isFinished }
        val workerStartedDuringEndpointProbe = activeWork.any { it.state == WorkInfo.State.RUNNING }
        mutex.withLock {
            if (manualSyncGeneration.get() != requestGeneration) {
                Log.d(TAG, "manual sync: cancelled during endpoint probe; not starting")
                clearManualSyncState()
                return false
            }
            activeWorkerSyncState.get()?.let(::setManualSyncState)
            val canSkip = activeWork.isEmpty() && !pendingFollowUp.get() && !pendingManualOverride.get()
            val fullyVerified = challenge != null && verifiedProfiles.size == challenge.manifest.profiles.size
            if (workerStartedDuringEndpointProbe || isWorkerRunning.get()) {
                Log.d(TAG, "manual sync: attached foreground state to worker started during endpoint probe")
            } else if (fullyVerified && canSkip &&
                !automaticSyncState.hasUnsentAutomaticState()
            ) {
                val done = ManualSyncUiState(SyncPhase.COMPLETED, 1f, verification = SyncVerification.UNCHANGED)
                setManualSyncState(done)
                Log.d("DataLayerSync", "Verified unchanged manual sync tx=${challenge.transaction}")
                Wearable.getMessageClient(appContext).sendMessage(
                    challenge.node, SyncProof.RESULT_PATH + challenge.transaction, byteArrayOf(1),
                )
                scope.launch {
                    delay(1800)
                    if (_manualSyncUiState.compareAndSet(done, null)) _manualSyncProgress.value = null
                }
            } else {
                if (challenge != null) setManualSyncState(probing.copy(verification = null, peerReachable = true))
                // A miss takes the normal manual path, never a reduced retention snapshot.
                MobileSyncToWatchWorker.enqueueManual(
                    appContext, inventoryId = batch.id,
                    verifiedProfiles = if (canSkip && !fullyVerified) verifiedProfiles else emptySet(),
                )
                // [cancelManualSyncToWatch] bumps the generation outside this mutex and then
                // cancels the unique chain. If the bump lands while the chain is being enqueued,
                // that cancellation can run before the chain exists, which would let the
                // released probe start work the user already cancelled. Re-check after enqueue:
                // a changed generation cancels our own just-enqueued chain; an unchanged
                // generation means cancelUniqueWork() will see and cancel it instead.
                if (manualSyncGeneration.get() != requestGeneration) {
                    Log.d(TAG, "manual sync: cancelled during enqueue; cancelling the just-started work")
                    WorkManager.getInstance(appContext)
                        .cancelUniqueWork(MobileSyncToWatchWorker.UNIQUE_WORK_NAME)
                    clearManualSyncState()
                    return false
                }
                Log.d(TAG, "manual sync: replaced delayed pending work and enqueued immediate mobile sync to watch")
            }
        }
        return true
    }

    @Volatile private var wearStartTransaction: String? = null

    @Synchronized
    internal fun expectWearTransferStart(transactionId: String, acknowledged: Boolean = true) {
        if (transactionId != activeTransactionId.get()) return
        wearStartTransaction = transactionId
        // A batch inventory is not evidence that the next profile has started on Wear.
        if (acknowledged) showConnectingIfPending(transactionId)
    }

    @Synchronized
    private fun showConnectingIfPending(transactionId: String) {
        if (activeTransactionId.get() == transactionId && activeWorkerSyncState.get() == null) {
            publishManualSyncState(SyncPhase.CONNECTING, 0f)
        }
    }

    @Synchronized
    internal fun onTransactionStarted(
        transactionId: String,
        hasFollowUp: Boolean,
        profileName: String? = null
    ) {
        terminalUiGeneration.invalidate()
        val awaitHandoff = wearStartTransaction != null && progressSession.isAwaitingNextProfile
        wearStartTransaction = null
        wearProgressAcceptance.begin(transactionId)
        synchronized(progressSessionLock) {
            progressSession.beginProfile(transactionId, hasFollowUp, profileName)
        }
        activeProfileName.set(profileName)
        activeTransactionId.set(transactionId)
        // Each profile is its own transaction. Reset phase ordering so the next profile's
        // CONNECTING step is accepted instead of being treated as an out-of-order regression.
        // Queued phase publications retain their own transfer's last tick.
        activeWorkerSyncState = AtomicReference(null)
        if (awaitHandoff) {
            // Keep the preceding profile visible until Wear sees this request. A lost
            // message cannot block either the transfer or connection feedback.
            scope.launch {
                delay(1_500L)
                showConnectingIfPending(transactionId)
            }
        } else {
            showConnectingIfPending(transactionId)
        }
    }

    @Synchronized
    internal fun onProfileSyncFinished(transactionId: String, hasFollowUp: Boolean) {
        // The commit receipt can overtake best-effort progress/phase messages.
        // Fill in missed stages only on confirmed success, never on a local timer.
        if (activeTransactionId.get() == transactionId) {
            if (activeWorkerSyncState.get()?.phase == SyncPhase.CONNECTING) {
                publishManualSyncState(SyncPhase.TRANSFERRING, 1f)
            }
            if (activeWorkerSyncState.get()?.phase == SyncPhase.TRANSFERRING) {
                publishManualSyncState(SyncPhase.PROCESSING, 1f)
            }
        }
        synchronized(progressSessionLock) {
            progressSession.finishProfile(transactionId, moreComing = hasFollowUp)
        }
    }

    fun cancelManualSyncToWatch(context: Context) {
        val appContext = context.applicationContext
        manualSyncGeneration.incrementAndGet()
        val transactionId = activeTransactionId.getAndSet(null)
        clearManualSyncState()
        clearPendingSyncFlags(appContext)
        WorkManager.getInstance(appContext)
            .cancelUniqueWork(MobileSyncToWatchWorker.UNIQUE_WORK_NAME)
        if (transactionId != null) {
            scope.launch(Dispatchers.IO) {
                publishSyncCancellation(appContext, transactionId)
            }
        }
        Log.d(TAG, "manual sync cancelled transaction=$transactionId")
    }

    private suspend fun publishSyncCancellation(context: Context, transactionId: String) {
        val dataClient = Wearable.getDataClient(context)
        val path = DataLayerPaths.buildPath(DataLayerPaths.SYNC_CANCEL_PREFIX, transactionId)
        val payload = transactionId.toByteArray(Charsets.UTF_8)
        val request = PutDataMapRequest.create(path).apply {
            dataMap.putString("transactionId", transactionId)
            dataMap.putString("timestamp", System.currentTimeMillis().toString())
        }.asPutDataRequest().setUrgent()
        try {
            val connectedNodes = Tasks.await(Wearable.getNodeClient(context).connectedNodes)
            connectedNodes.forEach { node ->
                Tasks.await(
                    Wearable.getMessageClient(context).sendMessage(node.id, path, payload)
                )
            }
            Tasks.await(dataClient.putDataItem(request))
            delay(500)
            val uri = Uri.Builder().scheme("wear").path(path).build()
            Tasks.await(
                dataClient.deleteDataItems(
                    uri,
                    com.google.android.gms.wearable.DataClient.FILTER_LITERAL
                )
            )
        } catch (exception: Exception) {
            Log.w(TAG, "Failed to publish sync cancellation transaction=$transactionId", exception)
        }
    }

    internal fun onWorkerSyncAttemptSucceeded(
        appContext: Context,
        sentWorkoutStoreFingerprint: String?,
        wasManualSync: Boolean
    ) {
        _isSyncingToWatch.value = false
        val completionGeneration = terminalUiGeneration.newCompletion()
        // Capture the transaction/profile identity at request time: a queued publication may
        // only run after a newer profile has started, so reading it at publish time would
        // misattribute this COMPLETED stage to the wrong transaction.
        val completionProfileName = activeProfileName.get()
        val completionMetadata = SyncUiGateMetadata(activeTransactionId.get(), completionProfileName)
        // Mirror the watch: hold the "Sync complete" step briefly before dismissing.
        // Await the publication job that owns *this* COMPLETED screen. A run publishes
        // COMPLETED once per synced profile, so binding the dismissal to an older, already
        // released gate record would hide the newer completion screen while it is still held.
        val completionPublication = phaseDisplay.show(
            SyncPhase.COMPLETED,
            _manualSyncUiState.value?.phase,
            completionMetadata,
        ) { shownPhase ->
            setManualSyncState(ManualSyncUiState(shownPhase, 1f, completionProfileName))
            displayedPhase.value = completionMetadata.transactionId to shownPhase
        }
        val completionPublicationToken = phaseDisplay.latestPublicationToken()
        scope.launch {
            // Debug-only: keep this gated COMPLETED screen alive until the harness releases it.
            completionPublication?.join()
            delay(SyncPhase.COMPLETION_HOLD_MS)
            mutex.withLock {
                if (!terminalUiGeneration.isCurrent(completionGeneration)) return@withLock
                // A newer publication may have been queued while this dismissal was waiting;
                // its own completion path owns teardown, so a stale dismissal must not cancel it.
                if (phaseDisplay.hasOutstandingPublicationNewerThan(completionPublicationToken)) {
                    Log.d(TAG, "completion dismissal deferred: a newer publication is still outstanding")
                    return@withLock
                }
                if (sentWorkoutStoreFingerprint != null) {
                    setLastCompletedAutomaticFingerprint(appContext, sentWorkoutStoreFingerprint)
                }
                if (pendingManualOverride.compareAndSet(true, false)) {
                    setPendingManualOverride(appContext, false)
                    MobileSyncToWatchWorker.enqueueManual(appContext)
                    Log.d(TAG, "after successful sync, enqueued immediate manual override")
                } else if (pendingFollowUp.compareAndSet(true, false)) {
                    setPendingFollowUp(appContext, false)
                    if (automaticSyncState.hasUnsentAutomaticState()) {
                        MobileSyncToWatchWorker.enqueue(
                            appContext,
                            automaticSyncState.lastRequestedFingerprint,
                        )
                        Log.d(TAG, "after successful sync, enqueued follow-up from pending")
                    } else {
                        Log.d(TAG, "after successful sync, skipped pending follow-up because latest automatic state was already sent")
                    }
                    clearManualSyncState()
                } else {
                    clearManualSyncState()
                    // A newer automatic request may have arrived while this worker was running;
                    // enqueue it even if the in-memory pending flag was not set in time.
                    if (automaticSyncState.hasUnsentAutomaticState()) {
                        MobileSyncToWatchWorker.enqueue(
                            appContext,
                            automaticSyncState.lastRequestedFingerprint,
                        )
                        Log.d(TAG, "after successful sync, enqueued newer unsent automatic state")
                    }
                }
            }
        }
    }

    /**
     * Records an automatic request that needed no transfer because every profile was already
     * confirmed on the connected watch(es). Keeps the completion/fingerprint bookkeeping honest
     * without showing a completion overlay for a no-op.
     */
    internal fun markAutomaticSyncCompleted(appContext: Context, fingerprint: String?) {
        _isSyncingToWatch.value = false
        if (fingerprint != null) {
            setLastCompletedAutomaticFingerprint(appContext, fingerprint)
        }
        if (pendingManualOverride.compareAndSet(true, false)) {
            setPendingManualOverride(appContext, false)
            scope.launch { MobileSyncToWatchWorker.enqueueManual(appContext) }
            Log.d(TAG, "no-op automatic sync: enqueued pending manual override")
            return
        }
        val hadPendingFollowUp = pendingFollowUp.compareAndSet(true, false)
        if (hadPendingFollowUp) {
            setPendingFollowUp(appContext, false)
        }
        if (automaticSyncState.hasUnsentAutomaticState()) {
            scope.launch {
                MobileSyncToWatchWorker.enqueue(
                    appContext,
                    automaticSyncState.lastRequestedFingerprint,
                )
            }
            Log.d(TAG, "no-op automatic sync: enqueued newer unsent automatic state")
        } else if (hadPendingFollowUp) {
            clearManualSyncState()
        }
    }

    internal fun onWorkerSyncAttemptWillRetry(appContext: Context): Boolean {
        clearManualSyncState()
        if (pendingManualOverride.compareAndSet(true, false)) {
            setPendingManualOverride(appContext, false)
            scope.launch {
                delay(FOLLOW_UP_ENQUEUE_DELAY_MS)
                MobileSyncToWatchWorker.enqueueManual(appContext)
                Log.d(TAG, "worker failed; replaced retry backoff with immediate manual override")
            }
            return false
        }
        setPendingFollowUp(appContext, false)
        Log.d(TAG, "worker will retry; cleared pending (retry sends latest state)")
        return true
    }

    @Synchronized
    internal fun updateManualSyncState(
        transactionId: String,
        phase: SyncPhase,
        progress: Float,
    ) {
        // Per-profile completion acknowledges the transfer; the worker publishes the final
        // completion only after the whole profile chain has succeeded.
        val displayPhase = phoneSyncDisplayPhase(phase) ?: return
        if (phase == SyncPhase.CONNECTING) {
            showConnectingIfPending(transactionId)
            return
        }
        // putDataItem means locally queued, not received. A capable watch announces
        // the actual start, while old watches keep the sender-side transition.
        if (transactionId == wearStartTransaction && phase == SyncPhase.TRANSFERRING && progress == 0f) return
        if (activeTransactionId.get() != transactionId) {
            Log.d(TAG, "Ignoring stale sync progress for transaction=$transactionId phase=$phase")
            return
        }
        val currentPhase = activeWorkerSyncState.get()?.phase
        if (currentPhase != null && phase.ordinal < currentPhase.ordinal) {
            Log.d(
                TAG,
                "Ignoring out-of-order sync phase for transaction=$transactionId " +
                    "current=$currentPhase received=$phase",
            )
            return
        }
        if (currentPhase == SyncPhase.CONNECTING && phase == SyncPhase.PROCESSING) {
            publishManualSyncState(SyncPhase.TRANSFERRING, 1f)
        }
        // Worker ticks are this profile's local 0..1 progress and are mapped exactly once here.
        val sessionProgress = synchronized(progressSessionLock) {
            progressSession.updateProfileProgress(transactionId, progress)
            progressSession.profileProgress
        }
        publishManualSyncState(displayPhase, sessionProgress)
    }

    /** Accepts watch receipt ticks through the same aggregate/transaction owner as worker ticks. */
    @Synchronized
    internal fun acceptWearProgress(
        transactionId: String,
        phase: SyncPhase,
        progress: Float,
        receiptDisplayAt: Long? = null,
    ): SyncProgressUpdate? {
        if (activeTransactionId.get() != transactionId) return null
        if (!progressSession.isActiveTransaction(transactionId)) return null
        showConnectingIfPending(transactionId)
        val currentPhase = activeWorkerSyncState.get()?.phase
        if (currentPhase != null && phase.ordinal < currentPhase.ordinal) return null
        if (phase == SyncPhase.TRANSFERRING && progress == 0f && currentPhase == SyncPhase.CONNECTING) {
            publishManualSyncState(phase, 0f)
            return null
        }
        // Acknowledge the legacy continuous wire value, but display the profile-local fraction.
        val (aggregateProgress, displayProgress) = synchronized(progressSessionLock) {
            val acceptedProgress = wearProgressAcceptance.accept(transactionId, progress)
                ?: return null
            progressSession.updateProfileProgress(transactionId, acceptedProgress) to progressSession.profileProgress
        }
        // The sender accepts immediately. Only the two ring animations are scheduled;
        // the final receipt and phase changes always take priority over queued ticks.
        val scheduled = (receiptDisplayAt != null || transactionId == wearStartTransaction) && displayProgress < 1f
        val update = SyncProgressUpdate(
            phase, aggregateProgress,
            if (scheduled) receiptDisplayAt ?: (System.currentTimeMillis() + SyncProgressUpdate.PRESENTATION_LEAD_MS) else null,
        )
        if (scheduled) {
            scope.launch {
                delay(update.presentationDelay())
                publishScheduledProgress(transactionId, displayProgress)
            }
        } else {
            publishManualSyncState(phase, displayProgress)
        }
        return update
    }

    @Synchronized
    private fun publishScheduledProgress(transactionId: String, progress: Float) {
        if (transactionId != activeTransactionId.get() || !progressSession.isActiveTransaction(transactionId)) return
        val current = activeWorkerSyncState.get() ?: return
        if (current.phase > SyncPhase.TRANSFERRING || progress <= current.progress) return
        publishManualSyncState(SyncPhase.TRANSFERRING, progress)
    }

    /**
     * Publishes a profile-local progress value to the phone loader.
     *
     * Always publishes: the watch shows its stage loader for background syncs too, so the phone
     * must mirror the same steps instead of only during manual syncs. Rapid phase flips are held
     * on screen (measured from the last UI update, progress ticks included) so every step — the
     * 100% ring included — stays visible. Identity is captured at request time so a queued
     * publication keeps the profile that requested it even if a newer profile becomes active
     * before the stage is displayed.
     */
    private fun publishManualSyncState(phase: SyncPhase, progress: Float) {
        val transfer = activeWorkerSyncState
        transfer.set(ManualSyncUiState(phase, progress, activeProfileName.get()))
        _isSyncingToWatch.value = phase != SyncPhase.COMPLETED
        val requestedProfileName = activeProfileName.get()
        val requestedMetadata = SyncUiGateMetadata(activeTransactionId.get(), requestedProfileName)
        // PROCESSING is also a final receipt: finish the active ring even if the
        // last progress message was overtaken in transit.
        if (phase == SyncPhase.PROCESSING &&
            displayedPhase.value == (requestedMetadata.transactionId to SyncPhase.TRANSFERRING)
        ) {
            val current = _manualSyncUiState.value
            if (current != null && current.progress < 1f) setManualSyncState(current.copy(progress = 1f))
        }
        phaseDisplay.show(phase, _manualSyncUiState.value?.phase, requestedMetadata) { shownPhase ->
            setManualSyncState(
                ManualSyncUiState(shownPhase, transfer.get()?.progress ?: progress, requestedProfileName)
            )
            displayedPhase.value = requestedMetadata.transactionId to shownPhase
        }
    }

    internal fun receiveWearProgress(appContext: Context, event: com.google.android.gms.wearable.MessageEvent) {
        val id = DataLayerPaths.parseTransactionId(event.path, DataLayerPaths.SYNC_PROGRESS_PREFIX) ?: return
        val update = SyncProgressUpdate.fromByteArray(event.data) ?: return
        if (update.phase != SyncPhase.TRANSFERRING) return
        val accepted = acceptWearProgress(id, update.phase, update.progress, update.displayAtMillis) ?: return
        // A timestamped receipt already schedules both rings. Legacy watches need the echo.
        if (update.displayAtMillis == null) acknowledgeProgress(appContext, id, accepted, event.sourceNodeId)
    }

    private fun acknowledgeProgress(
        appContext: Context,
        transactionId: String,
        accepted: SyncProgressUpdate,
        sourceNodeId: String,
    ) {
        // The reply belongs to the transfer, not the listener's binding. Wear drops
        // stale transactions and out-of-order fractions, so no queue can block the UI.
        scope.launch(Dispatchers.IO) {
            val path = DataLayerPaths.buildPath(DataLayerPaths.SYNC_PROGRESS_ACK_PREFIX, transactionId)
            try {
                Tasks.await(
                    Wearable.getMessageClient(appContext).sendMessage(sourceNodeId, path, accepted.toByteArray()),
                    DataLayerPaths.SYNC_PHASE_ACK_TIMEOUT_MS, java.util.concurrent.TimeUnit.MILLISECONDS,
                )
            } catch (failure: Exception) {
                Log.w("DataLayerSync", "Failed to acknowledge sync progress transaction=$transactionId", failure)
            }
        }
    }

    // WearableListenerService can be unbound as soon as onMessageReceived returns.
    // The staged display and its receipt must share the coordinator's lifetime.
    internal fun acknowledgeSyncPhaseAfterDisplay(
        appContext: Context,
        transactionId: String,
        phase: SyncPhase,
        sourceNodeId: String,
    ) {
        scope.launch(Dispatchers.IO) {
            val shown = kotlinx.coroutines.withTimeoutOrNull(DataLayerPaths.SYNC_PHASE_ACK_TIMEOUT_MS) {
                awaitManualSyncPhaseDisplayed(transactionId, phase)
            }
            if (shown != true) return@launch
            val path = DataLayerPaths.buildPath(DataLayerPaths.SYNC_PHASE_ACK_PREFIX, transactionId)
            try {
                Tasks.await(
                    Wearable.getMessageClient(appContext).sendMessage(sourceNodeId, path, phase.name.toByteArray()),
                    DataLayerPaths.SYNC_PHASE_ACK_TIMEOUT_MS, java.util.concurrent.TimeUnit.MILLISECONDS,
                )
                Log.d("DataLayerSync", "Acknowledged displayed phase=$phase transaction=$transactionId to $sourceNodeId")
            } catch (failure: Exception) {
                Log.w("DataLayerSync", "Failed to acknowledge displayed phase=$phase transaction=$transactionId", failure)
            }
        }
    }

    internal suspend fun awaitManualSyncPhaseDisplayed(
        transactionId: String,
        phase: SyncPhase,
    ): Boolean {
        val expected = transactionId to phase
        if (activeTransactionId.get() != transactionId && displayedPhase.value != expected) return false
        return displayedPhase.first { it == expected || activeTransactionId.get() == null } == expected
    }

    internal fun onWorkerSyncStopped() {
        clearManualSyncState()
    }

    @Synchronized
    internal fun onWorkerSyncFailedDueToMovementPayload() {
        terminalUiGeneration.invalidate()
        phaseDisplay.cancel()
        displayedPhase.value = null
        activeTransactionId.set(null)
        activeWorkerSyncState.set(null)
        activeProfileName.set(null)
        synchronized(progressSessionLock) {
            resetMovementFailureProgress(progressSession, wearProgressAcceptance)
        }
        _isSyncingToWatch.value = false
        _manualSyncProgress.value = null
        _manualSyncUiState.value = null
        setManualSyncState(ManualSyncUiState(SyncPhase.MOVEMENT_ERROR, 0f, activeProfileName.get()))
    }

    private fun setManualSyncState(state: ManualSyncUiState) {
        phaseDisplay.onUiUpdated()
        _manualSyncProgress.value = state.progress
        _manualSyncUiState.value = state
    }

    @Synchronized
    private fun clearManualSyncState() {
        phaseDisplay.cancel()
        displayedPhase.value = null
        synchronized(progressSessionLock) { progressSession.reset() }
        activeTransactionId.set(null)
        activeProfileName.set(null)
        activeWorkerSyncState.set(null)
        _isSyncingToWatch.value = false
        _manualSyncProgress.value = null
        _manualSyncUiState.value = null
    }
}

internal fun phoneSyncDisplayPhase(phase: SyncPhase): SyncPhase? =
    phase.takeUnless { it == SyncPhase.COMPLETED }

/** Prevents a delayed completion dismissal from clearing a newer transaction or terminal error. */
internal class TerminalSyncUiGeneration {
    private val generation = java.util.concurrent.atomic.AtomicLong()

    fun invalidate() {
        generation.incrementAndGet()
    }

    fun newCompletion(): Long = generation.incrementAndGet()

    fun isCurrent(candidate: Long): Boolean = generation.get() == candidate
}

internal fun resetMovementFailureProgress(
    progressSession: SyncProgressSession,
    wearProgressAcceptance: WearProgressAcceptanceSession,
) {
    progressSession.reset()
    wearProgressAcceptance.begin(null)
}

