package com.gabstra.myworkoutassistant.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalInspectionMode
import androidx.compose.ui.platform.LocalLocale
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.Dp
import androidx.wear.compose.foundation.lazy.TransformingLazyColumn
import androidx.wear.compose.foundation.lazy.rememberTransformingLazyColumnState
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.ScreenScaffold
import androidx.wear.compose.material3.ScrollIndicator
import androidx.wear.compose.material3.ScrollIndicatorDefaults
import androidx.wear.compose.material3.SurfaceTransformation
import androidx.wear.compose.material3.Text
import androidx.wear.compose.material3.lazy.ResponsiveTransformationSpec
import androidx.wear.compose.material3.lazy.TransformationVariableSpec
import androidx.wear.compose.material3.lazy.rememberTransformationSpec
import androidx.wear.compose.material3.lazy.transformedHeight
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.ButtonWithText
import com.gabstra.myworkoutassistant.composables.WearTonalContentButton
import com.gabstra.myworkoutassistant.composables.WorkoutPagerHeaderReservedHeight
import com.gabstra.myworkoutassistant.composables.workoutSectionLabelTextStyle
import com.gabstra.myworkoutassistant.presentation.theme.tertiaryContent
import com.gabstra.myworkoutassistant.shared.DarkOrange
import com.gabstra.myworkoutassistant.shared.MediumDarkGray
import com.gabstra.myworkoutassistant.shared.MediumLightGray

// Watch4's 198 dp round viewport squeezed the preference card's text column down to ~87 dp,
// enough for only "Keep screen" per line. Larger fixed insets on the shared page keep the
// label readable while still leaving the card clear of the round screen at its widest row.
private val FreeformControlsHorizontalContentPadding = 8.dp

// Bottom scroll range so the final action can be brought fully above the round display's
// bottom chord instead of remaining clipped by it.
private val FreeformControlsBottomContentPadding = 48.dp

internal enum class FreeformHorizontalPage {
    // Controls sit to the left of the recording page. The pager opens on RECORDING and a
    // rightward swipe reveals the settings page, matching the workout pager's mental model.
    CONTROLS,
    RECORDING,
    // Right of the recording page, and only while a recording is running.
    STOPWATCH,
}

/**
 * Settings page for the ongoing freeform recording. Keep-screen-on uses the same shared workout
 * preference and toggle as the exercise controls page, so the freeform page does not create a
 * second setting with different semantics.
 */
@Composable
internal fun FreeformRecordingControlsPage(
    extraHeaderSpace: Dp,
    keepScreenOn: Boolean,
    canDiscardRecording: Boolean,
    onToggleKeepScreenOn: () -> Unit,
    onDiscardRecordingClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val isInspectionMode = LocalInspectionMode.current
    val scrollState = rememberTransformingLazyColumnState()
    val pageDescription = stringResource(R.string.page_controls_cd)
    val spec = rememberTransformationSpec(
        ResponsiveTransformationSpec.smallScreen(
            containerAlpha = TransformationVariableSpec(1f),
            contentAlpha = TransformationVariableSpec(1f),
            scale = TransformationVariableSpec(0.75f)
        ),
        ResponsiveTransformationSpec.largeScreen(
            containerAlpha = TransformationVariableSpec(1f),
            contentAlpha = TransformationVariableSpec(1f),
            scale = TransformationVariableSpec(0.6f)
        )
    )

    ScreenScaffold(
        // The scrollable column owns the header/edge insets through contentPadding below; the
        // scaffold itself must stay full size so no content is clipped by a shrunken viewport.
        modifier = modifier
            .fillMaxSize()
            .semantics { contentDescription = pageDescription },
        scrollState = scrollState,
        scrollIndicator = {
            ScrollIndicator(
                state = scrollState,
                colors = ScrollIndicatorDefaults.colors(
                    indicatorColor = MaterialTheme.colorScheme.onBackground,
                    trackColor = MediumDarkGray,
                ),
            )
        },
    ) { _ ->
        TransformingLazyColumn(
            state = scrollState,
            modifier = Modifier
                .fillMaxSize()
                .semantics { contentDescription = pageDescription },
            // Inset the scrollable viewport with contentPadding rather than viewport padding so
            // the last item can scroll clear of the round display's bottom edge. The previous
            // scaffold padding shrank the viewport and clipped the discard button mid-item.
            contentPadding = PaddingValues(
                start = FreeformControlsHorizontalContentPadding,
                end = FreeformControlsHorizontalContentPadding,
                top = WorkoutPagerHeaderReservedHeight + extraHeaderSpace,
                bottom = FreeformControlsBottomContentPadding,
            ),
        ) {
            item {
                FreeformControlsSectionHeader(
                    text = stringResource(R.string.page_controls_section_preferences),
                    modifier = Modifier
                        .fillMaxWidth()
                        .then(
                            if (isInspectionMode) Modifier else Modifier.transformedHeight(this, spec)
                        )
                )
            }
            item {
                val statusText = if (keepScreenOn) {
                    stringResource(R.string.freeform_screen_stays_on)
                } else {
                    stringResource(R.string.freeform_screen_can_dim)
                }

                WearTonalContentButton(
                    modifier = Modifier
                        .fillMaxWidth()
                        .then(
                            if (isInspectionMode) Modifier else Modifier.transformedHeight(this, spec)
                        ),
                    transformation = if (isInspectionMode) null else SurfaceTransformation(spec),
                    onClick = onToggleKeepScreenOn,
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(2.5.dp),
                    ) {
                        Column(
                            modifier = Modifier.weight(1f),
                            verticalArrangement = Arrangement.spacedBy(2.5.dp),
                        ) {
                            Text(
                                text = stringResource(R.string.page_controls_keep_screen_on),
                                style = MaterialTheme.typography.bodyMedium,
                                textAlign = TextAlign.Start,
                            )
                            Text(
                                text = statusText,
                                style = MaterialTheme.typography.bodySmall,
                                textAlign = TextAlign.Start,
                                color = MaterialTheme.colorScheme.tertiaryContent,
                            )
                        }
                        Switch(
                            checked = keepScreenOn,
                            onCheckedChange = { onToggleKeepScreenOn() },
                            colors = SwitchDefaults.colors(
                                checkedThumbColor = MaterialTheme.colorScheme.onPrimary,
                                checkedTrackColor = MaterialTheme.colorScheme.primary,
                                checkedBorderColor = MaterialTheme.colorScheme.primary,
                                uncheckedThumbColor = MaterialTheme.colorScheme.onBackground,
                                uncheckedTrackColor = MediumLightGray,
                                uncheckedBorderColor = MaterialTheme.colorScheme.onBackground,
                                disabledCheckedThumbColor = MaterialTheme.colorScheme.onPrimary,
                                disabledCheckedTrackColor = DarkOrange,
                                disabledCheckedBorderColor = DarkOrange,
                            ),
                        )
                    }
                }
            }

            item {
                Spacer(modifier = Modifier.height(10.dp))
            }

            if (canDiscardRecording) {
                item {
                    FreeformControlsSectionHeader(
                        text = stringResource(R.string.page_controls_section_session),
                        modifier = Modifier
                            .fillMaxWidth()
                            .then(
                                if (isInspectionMode) Modifier else Modifier.transformedHeight(this, spec)
                            )
                    )
                }
                item {
                    ButtonWithText(
                        modifier = Modifier
                            .fillMaxWidth()
                            .then(
                                if (isInspectionMode) Modifier else Modifier.transformedHeight(this, spec)
                            ),
                        transformation = if (isInspectionMode) null else SurfaceTransformation(spec),
                        text = stringResource(R.string.wear_discard_recording),
                        onClick = onDiscardRecordingClick,
                    )
                }
            }
        }
    }
}

/** Section label styled exactly like the workout controls page's headers. */
@Composable
private fun FreeformControlsSectionHeader(
    text: String,
    modifier: Modifier = Modifier,
) {
    val currentLocale = LocalLocale.current.platformLocale
    Text(
        text = text.uppercase(currentLocale),
        modifier = modifier.padding(horizontal = 25.dp),
        style = workoutSectionLabelTextStyle(),
        color = MaterialTheme.colorScheme.onBackground,
        textAlign = TextAlign.Center,
    )
}
