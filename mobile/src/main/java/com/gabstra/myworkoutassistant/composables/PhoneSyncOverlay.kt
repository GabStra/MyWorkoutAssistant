package com.gabstra.myworkoutassistant.composables

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.LifecycleResumeEffect
import com.gabstra.myworkoutassistant.shared.datalayer.SyncFrameTrace
import com.gabstra.myworkoutassistant.shared.datalayer.SyncPhase
import com.gabstra.myworkoutassistant.shared.datalayer.guidanceRes
import com.gabstra.myworkoutassistant.shared.datalayer.labelRes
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
    val animatedProgress by key(current?.profileName) {
        animateFloatAsState(
            targetValue = current?.progress ?: 0f,
            animationSpec = tween(durationMillis = SyncPhase.PROGRESS_ANIMATION_MS),
            label = "Wear-acknowledged sync progress",
        )
    }
    PhoneSyncOverlay(current != null, current?.phase, animatedProgress, current?.profileName, onCancel)
}

@Composable
fun PhoneSyncOverlay(
    isSyncing: Boolean,
    phase: SyncPhase?,
    progress: Float?,
    profileName: String?,
    onCancel: () -> Unit,
) {
    val displayedPhase = phase ?: SyncPhase.CONNECTING
    if (isSyncing) SyncFrameTrace.Observe(displayedPhase, progress)
    LoadingOverlay(
        isVisible = isSyncing || phase == SyncPhase.MOVEMENT_ERROR,
        text = stringResource(displayedPhase.labelRes),
        detailText = profileName,
        failureGuidance = displayedPhase.guidanceRes?.let { stringResource(it) },
        useOpaqueBackground = true,
        animateText = false,
        progress = progress.takeIf { phase == SyncPhase.TRANSFERRING },
        completed = phase == SyncPhase.COMPLETED,
        error = phase == SyncPhase.MOVEMENT_ERROR,
        onCancel = if (phase == SyncPhase.COMPLETED || phase == SyncPhase.MOVEMENT_ERROR) null else onCancel,
        onErrorDismiss = onCancel.takeIf { phase == SyncPhase.MOVEMENT_ERROR },
    )
}
