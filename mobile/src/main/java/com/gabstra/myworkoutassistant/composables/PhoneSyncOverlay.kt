package com.gabstra.myworkoutassistant.composables

import com.gabstra.myworkoutassistant.shared.datalayer.SyncVerification
import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.LifecycleResumeEffect
import com.gabstra.myworkoutassistant.shared.datalayer.SyncFrameTrace
import com.gabstra.myworkoutassistant.shared.datalayer.SyncPhase
import com.gabstra.myworkoutassistant.shared.datalayer.guidanceRes
import com.gabstra.myworkoutassistant.shared.datalayer.statusLabelRes
import com.gabstra.myworkoutassistant.shared.datalayer.syncProgressDetail
import com.gabstra.myworkoutassistant.shared.datalayer.transferPercent
import com.gabstra.myworkoutassistant.sync.PhoneToWatchSyncCoordinator
import com.gabstra.myworkoutassistant.sync.PhoneToWatchSyncCoordinator.ManualSyncUiState

@Composable
internal fun PhoneSyncOverlay(state: () -> ManualSyncUiState?, onCancel: () -> Unit) {
    val current = state()
    if (current != null) {
        LifecycleResumeEffect(Unit) {
            PhoneToWatchSyncCoordinator.overlayResumed = true
            onPauseOrDispose { PhoneToWatchSyncCoordinator.overlayResumed = false }
        }
    }
    PhoneSyncOverlay(
        current != null, current?.phase, current?.progress, current?.profileName, onCancel,
        peerReachable = current?.peerReachable == true,
        verification = current?.verification,
    )
}

@Composable
fun PhoneSyncOverlay(
    isSyncing: Boolean,
    phase: SyncPhase?,
    progress: Float?,
    profileName: String?,
    onCancel: () -> Unit,
    peerReachable: Boolean = true,
    verification: SyncVerification? = null,
) {
    val displayedPhase = phase ?: SyncPhase.CONNECTING
    val percent = displayedPhase.transferPercent(progress)
    val fraction = percent?.div(100f)
    if (isSyncing) SyncFrameTrace.Observe(displayedPhase, fraction, verification)
    LoadingOverlay(
        isVisible = isSyncing || phase == SyncPhase.MOVEMENT_ERROR,
        text = stringResource(verification?.label ?: displayedPhase.statusLabelRes(peerReachable)),
        detailText = displayedPhase.syncProgressDetail(profileName, percent),
        failureGuidance = displayedPhase.guidanceRes?.let { stringResource(it) },
        useOpaqueBackground = true,
        animateText = false,
        progress = fraction,
        completed = phase == SyncPhase.COMPLETED,
        error = phase == SyncPhase.MOVEMENT_ERROR,
        onCancel = if (phase == SyncPhase.COMPLETED || phase == SyncPhase.MOVEMENT_ERROR) null else onCancel,
        onErrorDismiss = onCancel.takeIf { phase == SyncPhase.MOVEMENT_ERROR },
    )
}
