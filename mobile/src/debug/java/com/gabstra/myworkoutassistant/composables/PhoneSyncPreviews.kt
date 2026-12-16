package com.gabstra.myworkoutassistant.composables

import androidx.compose.runtime.Composable
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.tooling.preview.PreviewParameter
import com.gabstra.myworkoutassistant.shared.preview.SyncPreviewCase
import com.gabstra.myworkoutassistant.shared.preview.SyncPreviewProvider
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme

private const val PhoneDevice = "spec:width=1080px,height=2340px,dpi=480"

@Preview(name = "Phone EN", group = "Sync", device = PhoneDevice, locale = "en", showBackground = true)
@Preview(name = "Phone IT", group = "Sync", device = PhoneDevice, locale = "it", showBackground = true)
internal annotation class PhoneSyncDevices

@PhoneSyncDevices
@Composable
private fun PhoneSyncBackgroundPreview() {
    MyWorkoutAssistantTheme { SyncStatusBadge(visible = true) }
}

@PhoneSyncDevices
@Composable
private fun PhoneSyncPreview(
    @PreviewParameter(SyncPreviewProvider::class) state: SyncPreviewCase,
) {
    MyWorkoutAssistantTheme {
        PhoneSyncOverlay(true, state.phase, state.progress, state.profileName, onCancel = {})
    }
}
