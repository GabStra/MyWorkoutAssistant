package com.gabstra.myworkoutassistant.composables

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import com.gabstra.myworkoutassistant.shared.datalayer.SyncFrameTrace
import com.gabstra.myworkoutassistant.shared.datalayer.SyncPhase
import com.gabstra.myworkoutassistant.shared.datalayer.guidanceRes
import com.gabstra.myworkoutassistant.shared.datalayer.labelRes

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
    val animatedProgress by androidx.compose.runtime.key(profileName) {
        animateFloatAsState(
            targetValue = progress,
            animationSpec = tween(durationMillis = SyncPhase.PROGRESS_ANIMATION_MS)
        )
    }

    SyncFrameTrace.Observe(syncPhase, animatedProgress)
    FullScreenLoadingIndicator(
        modifier = modifier,
        // Status and profile stay separate so the profile wraps on its own line instead of
        // truncating behind the status.
        text = stringResource(syncPhase.labelRes),
        animateText = false,
        detailText = profileName,
        // Recovery guidance is a separate body line so it scrolls instead of being ellipsized
        // behind the failure headline.
        failureGuidance = syncPhase.guidanceRes?.let { stringResource(it) },
        // Only the chunk transfer has a known fraction; processing duration is unknown, so it
        // stays indeterminate.
        progress = animatedProgress.takeIf { syncPhase == SyncPhase.TRANSFERRING },
        completed = syncPhase == SyncPhase.COMPLETED,
        failed = syncPhase == SyncPhase.MOVEMENT_ERROR,
    )
}
