package com.gabstra.myworkoutassistant

import android.app.Activity
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log
import androidx.compose.runtime.snapshotFlow
import androidx.navigation.NavController
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.Screen
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.datalayer.SyncPhase
import com.gabstra.myworkoutassistant.shared.datalayer.SyncUiGateDevice
import com.gabstra.myworkoutassistant.shared.datalayer.SyncUiGateRuntime
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.datalayer.SyncProgressSession
import com.gabstra.myworkoutassistant.shared.datalayer.AcknowledgedProgressSession
import com.gabstra.myworkoutassistant.shared.datalayer.ProfileStartResult
import com.gabstra.myworkoutassistant.shared.datalayer.PROFILE_NAME_KEY
import com.gabstra.myworkoutassistant.sync.SyncProfileIdentitySession
import com.gabstra.myworkoutassistant.sync.wearDisplayProgress
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull

internal class WearDataLayerReceiver(
    private val navController: NavController,
    private val appViewModel: AppViewModel,
    private val workoutStoreRepository: WorkoutStoreRepository,
    private val activity: Activity
) : BroadcastReceiver() {
    private val syncSession = SyncProgressSession()
    private val acknowledgedProgressSession = AcknowledgedProgressSession()
    private val syncProfileIdentity = SyncProfileIdentitySession()
    private val mainScope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private var followUpDeadlineJob: Job? = null
    private var preparationDeadline: Job? = null
    private var completionDismissJob: Job? = null

    override fun onReceive(context: Context, intent: Intent) {
        activity.run {
            try {
                if (intent.getBooleanExtra(DataLayerListenerService.APP_BACKUP_PREPARING, false)) {
                    showPreparation()
                    return
                }
                handleBackupStart(intent)
                handleWorkoutStoreRefresh(intent)
                handleBackupEnd(intent)
                handleBackupProgress(intent)
                handleSyncComplete(intent, context)
                handleBackupFailed(intent, context)
            } catch (exception: Exception) {
                Log.e("WearDataLayerReceiver", "Error processing data", exception)
            }
        }
    }

    fun dispose() {
        cancelPendingDismissals()
        acknowledgedProgressSession.clear()
        syncProfileIdentity.clear()
        mainScope.cancel()
    }

    /** The probe is not a transfer and must never establish a transaction or an ACK.
     * Keep the same loader through START so preparation is held once, not once per message. */
    private fun showPreparation() {
        if (syncSession.isActive || isLoadingVisible() || navController.currentDestination?.route == Screen.Workout.route) return
        cancelPendingDismissals()
        appViewModel.resetBackupSyncPresentation()
        appViewModel.setBackupSyncPhase(SyncPhase.CONNECTING)
        showLoadingIfNeeded()
        preparationDeadline = mainScope.launch {
            delay(30_000)
            if (!syncSession.isActive && isLoadingVisible()) {
                appViewModel.resetBackupSyncPresentation()
                navController.popBackStack()
            }
            preparationDeadline = null
        }
    }

    private fun handleBackupStart(intent: Intent) {
        val appBackupStartJson = intent.getStringExtra(DataLayerListenerService.APP_BACKUP_START_JSON)
        val startAccepted = intent.getBooleanExtra(
            DataLayerListenerService.APP_BACKUP_START_ACCEPTED,
            false
        )
        if (appBackupStartJson == null || !startAccepted) {
            return
        }
        val transactionId = intent.getStringExtra(DataLayerListenerService.TRANSACTION_ID)
        val alreadyPreparing = preparationDeadline != null && isLoadingVisible()
        Log.d("DataLayerSync", "Received APP_BACKUP_START_JSON - triggering loading screen")
        val startResult = syncSession.beginProfile(
            transactionId = transactionId,
            hasFollowUp = intent.getBooleanExtra(
                DataLayerListenerService.APP_BACKUP_MORE_COMING,
                false
            ),
        )
        if (startResult == ProfileStartResult.REJECTED) {
            Log.d("DataLayerSync", "Ignoring stale backup start for transaction $transactionId")
            return
        }
        appViewModel.setBackupSyncTransactionId(transactionId)
        if (startResult == ProfileStartResult.STARTED) {
            acknowledgedProgressSession.begin(
                transactionId,
                intent.getBooleanExtra(
                    DataLayerListenerService.APP_BACKUP_ACKNOWLEDGED_PROGRESS,
                    false,
                ),
            )
            cancelPendingDismissals()
            syncProfileIdentity.accept(
                transactionId,
                intent.getStringExtra(PROFILE_NAME_KEY),
                startResult,
            )
        } else {
            // Duplicate start for the same transaction: fill in (but never replace) its name.
            syncProfileIdentity.observe(
                transactionId,
                intent.getStringExtra(PROFILE_NAME_KEY),
            )
        }
        if (!alreadyPreparing && startResult == ProfileStartResult.STARTED &&
            intent.getBooleanExtra(com.gabstra.myworkoutassistant.shared.sync.ProfileInventoryBatch.KEY, false)
        ) {
            appViewModel.setBackupSyncPhase(SyncPhase.CONNECTING, syncProfileIdentity.nameFor(transactionId))
        }
        syncSession.updateProfileProgress(
            transactionId,
            intent.getFloatExtra(DataLayerListenerService.APP_BACKUP_START_FRACTION, 0f),
        )
        appViewModel.setBackupProgress(syncSession.profileProgress)
        // Bind the label to this transaction's phase instead of writing it eagerly: the phase
        // publication can be delayed behind the previous profile's staged step.
        appViewModel.setBackupSyncPhase(
            SyncPhase.TRANSFERRING,
            syncProfileIdentity.nameFor(transactionId),
        )
        showLoadingIfNeeded()
    }

    private fun handleWorkoutStoreRefresh(intent: Intent) {
        val workoutStoreJson = intent.getStringExtra(DataLayerListenerService.WORKOUT_STORE_JSON)
        val appBackupEndJson = intent.getStringExtra(DataLayerListenerService.APP_BACKUP_END_JSON)
        if (workoutStoreJson == null && appBackupEndJson == null) {
            return
        }
        CoroutineScope(Dispatchers.IO).launch {
            try {
                val refreshedWorkoutStore = workoutStoreRepository.getWorkoutStore()
                appViewModel.applyExternalSyncWorkoutStore(refreshedWorkoutStore)
                appViewModel.refreshSelectedWorkoutRecord()
            } catch (exception: Exception) {
                Log.e("WearDataLayerReceiver", "Error refreshing workout store", exception)
            }
        }
/*        if (workoutStoreJson != null) {
            Toast.makeText(activity, activity.getString(R.string.wear_sync_workouts_updated), Toast.LENGTH_SHORT).show()
        }*/
    }

    private fun handleBackupEnd(intent: Intent) {
        val appBackupEndJson =
            intent.getStringExtra(DataLayerListenerService.APP_BACKUP_END_JSON) ?: return
        val transactionId = intent.getStringExtra(DataLayerListenerService.TRANSACTION_ID)
        if (!syncSession.isActiveTransaction(transactionId)) {
            Log.d("DataLayerSync", "Ignoring backup end for stale transaction $transactionId")
            return
        }
        val moreComing =
            intent.getBooleanExtra(DataLayerListenerService.APP_BACKUP_MORE_COMING, false)
        if (moreComing) {
            Log.d("DataLayerSync", "Backup end with follow-up transaction; keeping loading screen")
            syncSession.finishProfile(transactionId, moreComing = true)
            appViewModel.setBackupProgress(1f)
            scheduleFollowUpDeadline()
            return
        }
        cancelPendingDismissals()
        Log.d("DataLayerSync", "Received APP_BACKUP_END_JSON - dismissing loading screen")
        appViewModel.setBackupProgress(
            syncSession.finishProfile(transactionId, moreComing = false)
        )
        acknowledgedProgressSession.clear(transactionId)
        // Keep the completed transaction's identity until its COMPLETED screen has actually
        // been displayed and dismissed. Clearing it before requesting the phase publishes a
        // name-less completion (the phase is staged, so the clear always wins the race).
        appViewModel.setBackupSyncPhase(
            SyncPhase.COMPLETED,
            syncProfileIdentity.nameFor(transactionId),
        )
        dismissLoadingAfterCompletion(transactionId)
        // Workout alarms are re-registered in DataLayerListenerService after backup DB commit.
    }

    private fun handleBackupProgress(intent: Intent) {
        val appBackupProgress =
            intent.getStringExtra(DataLayerListenerService.APP_BACKUP_PROGRESS_UPDATE)
        val progress = appBackupProgress?.toFloatOrNull() ?: return
        val transactionId = intent.getStringExtra(DataLayerListenerService.TRANSACTION_ID)
        val isAcknowledgedProtocol = intent.getBooleanExtra(
            DataLayerListenerService.APP_BACKUP_ACKNOWLEDGED_PROGRESS,
            false,
        )
        if (syncSession.isCompletedTransaction(transactionId)) {
            Log.d("DataLayerSync", "Ignoring progress for completed transaction $transactionId")
            return
        }
        val phase = SyncPhase.fromWireValue(
            intent.getStringExtra(DataLayerListenerService.APP_BACKUP_PHASE_UPDATE)
        )
        if (phase == null && !syncSession.isActiveTransaction(transactionId)) return
        val startResult = if (phase == SyncPhase.CONNECTING) {
            // The phone starts each profile with a fresh transaction. Establish its segment here
            // so the next profile starts at zero while retaining the aggregate wire baseline.
            syncSession.beginProfile(
                transactionId = transactionId,
                hasFollowUp = intent.getBooleanExtra(
                    DataLayerListenerService.APP_BACKUP_MORE_COMING,
                    false
                ),
            )
        } else if (syncSession.isAwaitingNextProfile || !syncSession.isActive) {
            syncSession.beginProfile(
                transactionId = transactionId,
                hasFollowUp = false
            )
        } else if (syncSession.isActiveTransaction(transactionId)) {
            ProfileStartResult.DUPLICATE_ACTIVE
        } else {
            ProfileStartResult.REJECTED
        }
        if (startResult == ProfileStartResult.REJECTED) {
            Log.d("DataLayerSync", "Ignoring progress for stale transaction $transactionId")
            return
        }
        appViewModel.setBackupSyncTransactionId(transactionId)
        if (startResult == ProfileStartResult.STARTED) {
            acknowledgedProgressSession.begin(transactionId, isAcknowledgedProtocol)
            // A real next profile arrived; it owns the loader now. Late events from the previous
            // transaction must not cancel this profile's dismissal/expiry tracking.
            cancelPendingDismissals()
            syncProfileIdentity.accept(
                transactionId,
                intent.getStringExtra(PROFILE_NAME_KEY),
                startResult,
            )
        } else {
            // Same transaction, later phase: fill in (but never replace) its identity.
            syncProfileIdentity.observe(
                transactionId,
                intent.getStringExtra(PROFILE_NAME_KEY),
            )
        }
        if (isAcknowledgedProtocol && phase == SyncPhase.TRANSFERRING) {
            // Local chunk receipts only drive the phone report; the /sync/progressAck broadcast
            // carries the progress the phone actually displayed. That value is already in the
            // continuous whole-sync range and must not be mapped a second time.
            wearDisplayProgress(
                session = syncSession,
                transactionId = transactionId,
                progress = progress,
                acknowledgedProtocol = true,
                isLocalReceipt = intent.getBooleanExtra(
                    DataLayerListenerService.APP_BACKUP_LOCAL_RECEIPT,
                    false,
                ),
            ) ?: return
            appViewModel.setBackupProgress(syncSession.profileProgress)
            return
        }
        syncSession.updateProfileProgress(transactionId, progress)
        appViewModel.setBackupProgress(syncSession.profileProgress)
        phase?.let {
            appViewModel.setBackupSyncPhase(
                it,
                syncProfileIdentity.nameFor(transactionId),
            )
            if (phase == SyncPhase.CONNECTING) {
                // Show the loading screen as soon as the handshake starts so the
                // watch mirrors the phone's stage sequence from the first step.
                showLoadingIfNeeded()
            }
        }
    }

    private fun handleSyncComplete(intent: Intent, context: Context) {
        val syncComplete = intent.getStringExtra(DataLayerListenerService.SYNC_COMPLETE) ?: return
        val transactionId = intent.getStringExtra(DataLayerListenerService.TRANSACTION_ID)
        appViewModel.markHistorySyncedForTransaction(transactionId)
        // An outbound history transaction completing must not mark an in-flight backup sync as
        // complete; that would show the success state while later profiles are still arriving.
        // Skip the transaction whose backup end already requested COMPLETED, and never relabel an
        // already visible completion screen from an unrelated history transaction.
        if (!syncSession.isActive &&
            !syncSession.isCompletedTransaction(transactionId) &&
            syncProfileIdentity.isEmpty &&
            appViewModel.backupSyncPhase.value != SyncPhase.COMPLETED
        ) {
            appViewModel.setBackupSyncPhase(SyncPhase.COMPLETED, profileName = null)
        }
        Log.d("DataLayerSync", "Received SYNC_COMPLETE - checking syncStatus before showing toast")
        val workoutState = appViewModel.workoutState.value
        val isWorkoutActive = workoutState !is WorkoutState.Completed
/*        if (appViewModel.syncStatus.value != AppViewModel.SyncStatus.Syncing && !isWorkoutActive) {
            Toast.makeText(context, context.getString(R.string.wear_sync_finished), Toast.LENGTH_SHORT).show()
        }*/
    }

    private fun handleBackupFailed(intent: Intent, context: Context) {
        val appBackupFailed =
            intent.getStringExtra(DataLayerListenerService.APP_BACKUP_FAILED) ?: return
        Log.d("DataLayerSync", "Received APP_BACKUP_FAILED - sync failed")
        cancelPendingDismissals()
        acknowledgedProgressSession.clear()
        syncSession.reset()
        syncProfileIdentity.clear()
        appViewModel.resetBackupSyncPresentation()
        appViewModel.resetSyncStatus()

        val currentRoute = navController.currentBackStackEntry?.destination?.route
        if (currentRoute == Screen.Loading.route) {
            navController.navigate(Screen.WorkoutSelection.route) {
                popUpTo(0) { inclusive = true }
            }
        }

        val workoutState = appViewModel.workoutState.value
        val isWorkoutActive = workoutState !is WorkoutState.Completed
/*        if (appViewModel.syncStatus.value != AppViewModel.SyncStatus.Syncing && !isWorkoutActive) {
            Toast.makeText(context, context.getString(R.string.wear_sync_failed_try_again), Toast.LENGTH_SHORT).show()
        }*/
    }

    private fun showLoadingIfNeeded() {
        val currentRoute = navController.currentBackStackEntry?.destination?.route
        if (currentRoute != Screen.Workout.route && currentRoute != Screen.Loading.route) {
            navController.navigate(Screen.Loading.route)
        }
    }

    private fun dismissLoadingAfterCompletion(transactionId: String?) {
        if (!isLoadingVisible()) {
            // No completion screen exists to label; release the state immediately.
            resetDismissedTransaction(transactionId)
            appViewModel.setBackupSyncProfileName(null)
            appViewModel.setBackupSyncTransactionId(null)
            return
        }
        completionDismissJob = mainScope.launch {
            awaitCompletionPhaseDisplayed()
            // Debug-only: do not tear down a gated COMPLETED screen before the harness releases it.
            SyncUiGateRuntime.awaitPublishedPhaseRelease(SyncUiGateDevice.WEAR, SyncPhase.COMPLETED)
            delay(SyncPhase.COMPLETION_HOLD_MS)
            if (isLoadingVisible()) {
                navController.navigate(Screen.WorkoutSelection.route) {
                    popUpTo(0) { inclusive = true }
                }
            }
            resetDismissedTransaction(transactionId)
        }
    }

    /**
     * Releases the identity of the transaction whose completion screen was just dismissed.
     * The completed transaction's label is kept until this point so the COMPLETED step renders
     * the same profile as the phases before it. A sync that already started while the screen was
     * being dismissed keeps its own identity.
     */
    private fun resetDismissedTransaction(transactionId: String?) {
        // A new session may already own the loader; resetting it here would erase its state.
        if (!syncSession.isActive) {
            syncSession.reset()
        }
        syncProfileIdentity.forget(transactionId)
        if (appViewModel.backupSyncPhase.value == SyncPhase.COMPLETED) {
            appViewModel.setBackupSyncProfileName(null)
            appViewModel.setBackupSyncTransactionId(null)
        }
    }

    /**
     * The shared phase display may hold PROCESSING for up to its minimum display time before
     * publishing COMPLETED. Hold the completion check from the moment it is actually shown
     * instead of starting an independent dismissal timer in parallel.
     */
    private suspend fun awaitCompletionPhaseDisplayed() {
        if (appViewModel.backupSyncPhase.value == SyncPhase.COMPLETED) return
        awaitSyncCompletionPhasePublished(
            currentPhase = { appViewModel.backupSyncPhase.value },
            phaseUpdates = snapshotFlow { appViewModel.backupSyncPhase.value },
            normalTimeoutMillis = CompletionPhaseDisplayTimeoutMillis,
            gateDeferralTimeoutMillis = CompletionGateDeferredDisplayTimeoutMillis,
            isHeldByGate = { SyncUiGateRuntime.isArmedFor(SyncUiGateDevice.WEAR, it) },
            awaitGateRelease = {
                SyncUiGateRuntime.awaitPublishedPhaseRelease(SyncUiGateDevice.WEAR, it)
            },
            onGateDeferred = { heldPhase ->
                Log.i(
                    "DataLayerSync",
                    "Completion phase publication deferred by sync UI gate holding $heldPhase"
                )
            },
            onTimeout = {
                Log.w(
                    "DataLayerSync",
                    "Completion phase was not displayed in time; dismissing sync overlay"
                )
            },
        )
    }

    private fun scheduleFollowUpDeadline() {
        followUpDeadlineJob?.cancel()
        followUpDeadlineJob = mainScope.launch {
            delay(FollowUpStartTimeoutMillis)
            if (!syncSession.isAwaitingNextProfile) return@launch
            Log.w(
                "DataLayerSync",
                "Follow-up profile transaction did not start in time; dismissing sync overlay"
            )
            abandonLoadingScreen()
            appViewModel.resetSyncStatus()
        }
    }

    private fun abandonLoadingScreen() {
        cancelPendingDismissals()
        syncSession.reset(ignoreActiveTransaction = true)
        syncProfileIdentity.clear()
        appViewModel.resetBackupSyncPresentation()
        if (isLoadingVisible()) {
            navController.navigate(Screen.WorkoutSelection.route) {
                popUpTo(0) { inclusive = true }
            }
        }
    }

    private fun cancelPendingDismissals() {
        preparationDeadline?.cancel()
        preparationDeadline = null
        followUpDeadlineJob?.cancel()
        followUpDeadlineJob = null
        completionDismissJob?.cancel()
        completionDismissJob = null
    }

    private fun isLoadingVisible(): Boolean =
        navController.currentBackStackEntry?.destination?.route == Screen.Loading.route

    private companion object {
        const val CompletionPhaseDisplayTimeoutMillis = 5_000L

        // Debug-gated runs may hold a pre-completion phase for up to the E2E gate timeout
        // (90s) to inspect the screen. Dismissing during that hold would tear down a genuine
        // pending publication, so the gate-deferred wait is bounded well past a single hold
        // while remaining finite for a real publication failure.
        const val CompletionGateDeferredDisplayTimeoutMillis = 120_000L

        // The next profile must be prepared, sent and handed over within the phone's own
        // SYNC_REQUEST_START_TIMEOUT_MS handshake window, after phone-side preparation.
        const val FollowUpStartTimeoutMillis =
            DataLayerListenerService.SYNC_REQUEST_START_TIMEOUT_MS + 30_000L
    }
}

/**
 * Waits for the sync display to publish [SyncPhase.COMPLETED] before the overlay is dismissed.
 *
 * The normal window stays [normalTimeoutMillis]. Only when the currently displayed phase is
 * held by the debug sync-UI gate (an intentional test pause of a genuine pending publication)
 * does the wait extend: each held phase is awaited until its gate release, and the whole
 * deferral is bounded by [gateDeferralTimeoutMillis] so a real publication failure still
 * dismisses the overlay.
 */
internal suspend fun awaitSyncCompletionPhasePublished(
    currentPhase: () -> SyncPhase,
    phaseUpdates: Flow<SyncPhase>,
    normalTimeoutMillis: Long,
    gateDeferralTimeoutMillis: Long,
    isHeldByGate: (SyncPhase) -> Boolean,
    awaitGateRelease: suspend (SyncPhase) -> Unit,
    onGateDeferred: (SyncPhase) -> Unit,
    onTimeout: () -> Unit,
) {
    suspend fun awaitPublished(timeoutMillis: Long): Boolean =
        withTimeoutOrNull(timeoutMillis) {
            phaseUpdates.first { it == SyncPhase.COMPLETED }
        } != null

    if (awaitPublished(normalTimeoutMillis)) return
    val heldPhase = currentPhase()
    if (heldPhase == SyncPhase.COMPLETED) return
    if (!isHeldByGate(heldPhase)) {
        onTimeout()
        return
    }
    onGateDeferred(heldPhase)
    val deferred = withTimeoutOrNull(gateDeferralTimeoutMillis) {
        var phase = heldPhase
        while (phase != SyncPhase.COMPLETED) {
            if (!isHeldByGate(phase)) {
                return@withTimeoutOrNull awaitPublished(normalTimeoutMillis)
            }
            awaitGateRelease(phase)
            phase = withTimeoutOrNull(normalTimeoutMillis) {
                phaseUpdates.first { it != phase }
            } ?: return@withTimeoutOrNull false
        }
        true
    }
    if (deferred != true) onTimeout()
}

