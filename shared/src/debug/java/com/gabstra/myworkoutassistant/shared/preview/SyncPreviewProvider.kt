package com.gabstra.myworkoutassistant.shared.preview

import androidx.compose.ui.tooling.preview.PreviewParameterProvider
import com.gabstra.myworkoutassistant.shared.datalayer.SyncPhase

data class SyncPreviewCase(val phase: SyncPhase, val profileName: String?) {
    val progress: Float
        get() = when (phase) {
            SyncPhase.CONNECTING -> 0f
            SyncPhase.TRANSFERRING -> 0.55f
            SyncPhase.PROCESSING, SyncPhase.COMPLETED, SyncPhase.MOVEMENT_ERROR -> 1f
        }
}

class SyncPreviewProvider : PreviewParameterProvider<SyncPreviewCase> {
    private val cases = SyncPhase.entries.flatMap { phase ->
        listOf(SyncPreviewCase(phase, "Gabriele"), SyncPreviewCase(phase, null))
    }

    override val values get() = cases.asSequence()

    override fun getDisplayName(index: Int): String = with(cases[index]) {
        "${phase.name} · ${profileName ?: "No profile"}"
    }
}
