package com.gabstra.myworkoutassistant.composables

import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.shared.datalayer.SyncPhase
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme

@Composable
fun PhoneSyncOverlay(
    isSyncing: Boolean,
    phase: SyncPhase?,
    progress: Float?,
    profileName: String?,
    onCancel: () -> Unit,
) {
    val phaseText = when (phase) {
        SyncPhase.CONNECTING, null -> stringResource(R.string.loc_scr_sync_connecting)
        SyncPhase.TRANSFERRING -> stringResource(R.string.loc_scr_sync_transferring)
        SyncPhase.PROCESSING -> stringResource(R.string.loc_scr_sync_processing)
        SyncPhase.COMPLETED -> stringResource(R.string.loc_scr_sync_complete)
        SyncPhase.MOVEMENT_ERROR -> stringResource(R.string.loc_scr_sync_movement_error)
    }
    LoadingOverlay(
        isVisible = isSyncing || phase == SyncPhase.MOVEMENT_ERROR,
        text = profileName?.let {
            stringResource(R.string.loc_scr_sync_phase_with_profile, phaseText, it)
        } ?: phaseText,
        useOpaqueBackground = true,
        animateText = false,
        progress = progress.takeIf { phase == SyncPhase.TRANSFERRING },
        completed = phase == SyncPhase.COMPLETED,
        error = phase == SyncPhase.MOVEMENT_ERROR,
        onCancel = if (phase == SyncPhase.COMPLETED || phase == SyncPhase.MOVEMENT_ERROR) null else onCancel,
        onErrorDismiss = onCancel.takeIf { phase == SyncPhase.MOVEMENT_ERROR },
    )
}

@Composable
private fun PhoneSyncPreview(phase: SyncPhase, profileName: String? = "Jennifer") {
    MyWorkoutAssistantTheme {
        PhoneSyncOverlay(true, phase, 0.55f, profileName, onCancel = {})
    }
}

@Preview(name = "Connecting", group = "Sync", locale = "it", showBackground = true)
@Composable
private fun SyncConnectingPreview() = PhoneSyncPreview(SyncPhase.CONNECTING)

@Preview(name = "Transferring", group = "Sync", locale = "it", showBackground = true)
@Composable
private fun SyncTransferringPreview() = PhoneSyncPreview(SyncPhase.TRANSFERRING)

@Preview(name = "Processing", group = "Sync", locale = "it", showBackground = true)
@Composable
private fun SyncProcessingPreview() = PhoneSyncPreview(SyncPhase.PROCESSING)

@Preview(name = "Completed", group = "Sync", locale = "it", showBackground = true)
@Composable
private fun SyncCompletedPreview() = PhoneSyncPreview(SyncPhase.COMPLETED)

@Preview(name = "Error", group = "Sync", locale = "it", showBackground = true)
@Composable
private fun SyncErrorPreview() = PhoneSyncPreview(SyncPhase.MOVEMENT_ERROR)

@Preview(name = "Processing without profile", group = "Sync", locale = "it", showBackground = true)
@Composable
private fun SyncProcessingWithoutProfilePreview() = PhoneSyncPreview(SyncPhase.PROCESSING, null)
