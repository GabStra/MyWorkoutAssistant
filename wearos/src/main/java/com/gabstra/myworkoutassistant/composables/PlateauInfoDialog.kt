package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.ScreenScaffold
import androidx.wear.compose.material3.ScrollIndicator
import androidx.wear.compose.material3.ScrollIndicatorDefaults
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.presentation.theme.baseline
import com.gabstra.myworkoutassistant.presentation.theme.darkScheme
import com.gabstra.myworkoutassistant.preview.WearDevicePreviews
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.shared.MediumDarkGray

@Composable
fun PlateauInfoDialog(
    show: Boolean,
    reason: String,
    onDismiss: () -> Unit,
    hapticsViewModel: HapticsViewModel? = null,
    buttonText: String? = null,
    onVisibilityChange: (Boolean) -> Unit = {}
) {
    val resolvedButtonText = buttonText ?: stringResource(R.string.components_action_got_it)
    LaunchedEffect(show) {
        onVisibilityChange(show)
    }

    if (show) {
        Dialog(
            onDismissRequest = onDismiss,
            properties = DialogProperties(
                dismissOnBackPress = true,
                dismissOnClickOutside = false,
                usePlatformDefaultWidth = false
            )
        ) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(Color.Black),
                contentAlignment = Alignment.Center
            ) {
                val scrollState = rememberScrollState()
                ScreenScaffold(
                    modifier = Modifier.fillMaxSize(),
                    scrollState = scrollState,
                    overscrollEffect = null,
                    scrollIndicator = {
                        ScrollIndicator(
                            state = scrollState,
                            colors = ScrollIndicatorDefaults.colors(
                                indicatorColor = MaterialTheme.colorScheme.onBackground,
                                trackColor = MediumDarkGray
                            )
                        )
                    }
                ) { contentPadding ->
                    RoundSafeScrollableDialogBody(
                        scrollState = scrollState,
                        contentPadding = contentPadding,
                    ) {
                        Text(
                            text = stringResource(R.string.components_plateau_details_title),
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = 10.dp)
                                .semantics { heading() },
                            style = MaterialTheme.typography.titleMedium,
                            color = MaterialTheme.colorScheme.onBackground,
                            textAlign = TextAlign.Center
                        )

                        Text(
                            // The title keeps its narrow three-line form so its ink stays inside
                            // the 40mm top chord; the body sits at the widest part of the circle,
                            // where an extra 10dp inset only forced an avoidable third line.
                            text = reason,
                            modifier = Modifier.fillMaxWidth(),
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onBackground,
                            textAlign = TextAlign.Center
                        )

                        WearPrimaryButton(
                            text = resolvedButtonText,
                            onClick = {
                                hapticsViewModel?.doGentleVibration()
                                onDismiss()
                            },
                        )
                    }
                }
            }
        }
    }
}

/**
 * Scrollable dialog body that respects the round bezel at both ends.
 *
 * The column is vertically centred when its content fits, so short dialogs do not leave a dead
 * band above or below the action, and it scrolls from the top when the text is longer than the
 * viewport. The scroll viewport ends at [contentPadding]'s bottom edge, which means every action
 * can be scrolled fully above the bezel instead of being permanently clipped.
 *
 * Content is never pinned, so the message keeps all of the round-safe height; the scaffold
 * scroll indicator shows when the action is below the fold.
 */
@Composable
internal fun RoundSafeScrollableDialogBody(
    scrollState: ScrollState,
    contentPadding: PaddingValues,
    modifier: Modifier = Modifier,
    horizontalPadding: Dp = 16.dp,
    verticalPadding: Dp = 4.dp,
    verticalSpacing: Dp = 4.dp,
    content: @Composable ColumnScope.() -> Unit,
) {
    BoxWithConstraints(
        modifier = Modifier
            .fillMaxSize()
            .padding(contentPadding)
    ) {
        val minContentHeight = if (constraints.hasBoundedHeight) maxHeight else 0.dp
        Column(
            modifier = modifier
                .fillMaxWidth()
                .verticalScroll(scrollState)
                .heightIn(min = minContentHeight)
                .padding(horizontal = horizontalPadding, vertical = verticalPadding),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(verticalSpacing, Alignment.CenterVertically),
            content = content,
        )
    }
}

@WearDevicePreviews
@Composable
private fun PlateauInfoDialogShortPreview() {
    MaterialTheme(
        colorScheme = darkScheme,
        typography = baseline,
    ) {
        PlateauInfoDialog(
            show = true,
            reason = "No load increase in the last 5 sessions.",
            onDismiss = {},
            buttonText = "Got it",
        )
    }
}

@WearDevicePreviews
@Composable
private fun PlateauInfoDialogLongPreview() {
    MaterialTheme(
        colorScheme = darkScheme,
        typography = baseline,
    ) {
        PlateauInfoDialog(
            show = true,
            reason = "Your best set has stayed within 1% of 82.5 kg across the last 5 sessions. " +
                "Keep the current load for one more session, then retry your progression when the reps feel controlled.",
            onDismiss = {},
            buttonText = "Got it",
        )
    }
}
