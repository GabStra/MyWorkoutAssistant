package com.gabstra.myworkoutassistant.composables

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.preview.WearDevicePreviews
import com.gabstra.myworkoutassistant.shared.datalayer.SyncPhase

/**
 * Maps a phone-to-watch sync [SyncPhase] to the same localized label the production loader shows.
 *
 * Keeping the mapping in one place means the previews render the real localized string instead of
 * duplicating English copy, so a translation or wording change cannot drift between the loader and
 * the previews.
 */
@Composable
internal fun syncPhaseLabel(phase: SyncPhase): String = stringResource(
    when (phase) {
        SyncPhase.CONNECTING -> R.string.wear_sync_stage_connecting
        SyncPhase.TRANSFERRING -> R.string.wear_sync_stage_transferring
        SyncPhase.PROCESSING -> R.string.wear_sync_stage_processing
        SyncPhase.COMPLETED -> R.string.notif_sync_complete
        SyncPhase.MOVEMENT_ERROR -> R.string.wear_sync_movement_error
    }
)

/**
 * Returns the actionable recovery instruction for a phase, or `null` when the phase has no
 * guidance. Failure headlines are kept as the status so the loader can preserve them above the
 * scrollable instruction instead of truncating one long string.
 */
@Composable
internal fun syncPhaseGuidance(phase: SyncPhase): String? = when (phase) {
    SyncPhase.MOVEMENT_ERROR -> stringResource(R.string.wear_sync_movement_error_guidance)
    else -> null
}

/**
 * Production phone-to-watch sync loader.
 *
 * This is the exact composable rendered by the Wear `Loading` route: it owns the animated
 * progress interpolation, the transfer-only determinate arc, the completion icon and the failure
 * styling. [progress] is only meaningful while [syncPhase] is [SyncPhase.TRANSFERRING]; the other
 * stages are indeterminate because their duration is unknown.
 */
@Composable
internal fun WearSyncLoadingContent(
    syncPhase: SyncPhase,
    progress: Float,
    profileName: String?,
    modifier: Modifier = Modifier,
) {
    val animatedProgress by animateFloatAsState(
        targetValue = progress,
        animationSpec = tween(durationMillis = 100)
    )

    FullScreenLoadingIndicator(
        modifier = modifier,
        // Status and profile stay separate so the profile wraps on its own line instead of
        // truncating behind the status.
        text = syncPhaseLabel(syncPhase),
        detailText = profileName,
        // Recovery guidance is a separate body line so it scrolls instead of being ellipsized
        // behind the failure headline.
        failureGuidance = syncPhaseGuidance(syncPhase),
        // Only the chunk transfer has a known fraction; processing duration is unknown, so it
        // stays indeterminate (the animated dots show liveness).
        progress = animatedProgress.takeIf { syncPhase == SyncPhase.TRANSFERRING },
        completed = syncPhase == SyncPhase.COMPLETED,
        failed = syncPhase == SyncPhase.MOVEMENT_ERROR,
    )
}

private const val PREVIEW_CONNECTING_PROGRESS = 0f
private const val PREVIEW_TRANSFERRING_PROGRESS = 0.45f
private const val PREVIEW_PROCESSING_PROGRESS = 0.9f
private const val PREVIEW_COMPLETED_PROGRESS = 1f
private const val PREVIEW_ERROR_PROGRESS = 0.6f
private const val PREVIEW_PROFILE_NAME = "Gabriele"
private const val PREVIEW_SHORT_PROFILE_NAME = "Sofia"

@WearDevicePreviews
@Composable
private fun WearSyncConnectingPreview() {
    MyWorkoutAssistantTheme {
        WearSyncLoadingContent(
            syncPhase = SyncPhase.CONNECTING,
            progress = PREVIEW_CONNECTING_PROGRESS,
            profileName = PREVIEW_PROFILE_NAME,
        )
    }
}

@WearDevicePreviews
@Composable
private fun WearSyncTransferringPreview() {
    MyWorkoutAssistantTheme {
        WearSyncLoadingContent(
            syncPhase = SyncPhase.TRANSFERRING,
            progress = PREVIEW_TRANSFERRING_PROGRESS,
            profileName = PREVIEW_PROFILE_NAME,
        )
    }
}

@WearDevicePreviews
@Composable
private fun WearSyncProcessingPreview() {
    MyWorkoutAssistantTheme {
        WearSyncLoadingContent(
            syncPhase = SyncPhase.PROCESSING,
            progress = PREVIEW_PROCESSING_PROGRESS,
            profileName = PREVIEW_SHORT_PROFILE_NAME,
        )
    }
}

@WearDevicePreviews
@Composable
private fun WearSyncCompletedPreview() {
    MyWorkoutAssistantTheme {
        WearSyncLoadingContent(
            syncPhase = SyncPhase.COMPLETED,
            progress = PREVIEW_COMPLETED_PROGRESS,
            profileName = PREVIEW_PROFILE_NAME,
        )
    }
}

@WearDevicePreviews
@Composable
private fun WearSyncMovementErrorPreview() {
    MyWorkoutAssistantTheme {
        WearSyncLoadingContent(
            syncPhase = SyncPhase.MOVEMENT_ERROR,
            progress = PREVIEW_ERROR_PROGRESS,
            profileName = PREVIEW_PROFILE_NAME,
        )
    }
}
