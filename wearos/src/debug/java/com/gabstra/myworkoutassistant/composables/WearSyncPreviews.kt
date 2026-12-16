package com.gabstra.myworkoutassistant.composables

import androidx.compose.runtime.Composable
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.tooling.preview.PreviewParameter
import com.gabstra.myworkoutassistant.preview.WearPreviewDevices
import com.gabstra.myworkoutassistant.shared.preview.SyncPreviewCase
import com.gabstra.myworkoutassistant.shared.preview.SyncPreviewProvider
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme

@Preview(name = "Watch4 EN", group = "Sync", device = WearPreviewDevices.GALAXY_WATCH4_40MM, locale = "en", showBackground = true)
@Preview(name = "Watch4 IT", group = "Sync", device = WearPreviewDevices.GALAXY_WATCH4_40MM, locale = "it", showBackground = true)
@Preview(name = "Watch7 EN", group = "Sync", device = WearPreviewDevices.GALAXY_WATCH7_44MM, locale = "en", showBackground = true)
@Preview(name = "Watch7 IT", group = "Sync", device = WearPreviewDevices.GALAXY_WATCH7_44MM, locale = "it", showBackground = true)
@Composable
private fun WearSyncPreview(
    @PreviewParameter(SyncPreviewProvider::class) state: SyncPreviewCase,
) {
    MyWorkoutAssistantTheme {
        WearSyncLoadingContent(state.phase, state.progress, state.profileName)
    }
}
