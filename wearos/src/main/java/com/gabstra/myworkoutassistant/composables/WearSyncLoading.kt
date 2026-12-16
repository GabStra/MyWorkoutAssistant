package com.gabstra.myworkoutassistant.composables

import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import com.gabstra.myworkoutassistant.shared.datalayer.SyncFrameTrace
import com.gabstra.myworkoutassistant.shared.datalayer.SyncPhase
import com.gabstra.myworkoutassistant.shared.datalayer.guidanceRes
import com.gabstra.myworkoutassistant.shared.datalayer.statusLabelRes
import com.gabstra.myworkoutassistant.shared.datalayer.syncProgressDetail
import com.gabstra.myworkoutassistant.shared.datalayer.transferPercent

/**
 * Production phone-to-watch sync loader.
 *
 * This is the exact composable rendered by the Wear `Loading` route: the phone request
 * itself proves reachability. It owns the transfer-only determinate arc, the completion icon and the failure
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
    val percent = syncPhase.transferPercent(progress)
    val fraction = percent?.div(100f)
    SyncFrameTrace.Observe(syncPhase, fraction)
    FullScreenLoadingIndicator(
        modifier = modifier,
        // Status and profile stay separate so the profile wraps on its own line instead of
        // truncating behind the status.
        text = stringResource(syncPhase.statusLabelRes(peerReachable = true)),
        animateText = false,
        detailText = syncProgressDetail(profileName, percent),
        // Recovery guidance is a separate body line so it scrolls instead of being ellipsized
        // behind the failure headline.
        failureGuidance = syncPhase.guidanceRes?.let { stringResource(it) },
        // Only the chunk transfer has a known fraction; processing duration is unknown, so it
        // stays indeterminate.
        progress = fraction,
        completed = syncPhase == SyncPhase.COMPLETED,
        failed = syncPhase == SyncPhase.MOVEMENT_ERROR,
    )
}
