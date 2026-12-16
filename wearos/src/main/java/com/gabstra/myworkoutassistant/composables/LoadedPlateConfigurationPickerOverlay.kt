package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.wear.compose.foundation.lazy.TransformingLazyColumn
import androidx.wear.compose.foundation.lazy.rememberTransformingLazyColumnState
import androidx.wear.compose.material3.ButtonDefaults
import androidx.wear.compose.material3.FilledTonalButton
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.ScreenScaffold
import androidx.wear.compose.material3.ScrollIndicator
import androidx.wear.compose.material3.ScrollIndicatorDefaults
import androidx.wear.compose.material3.SurfaceTransformation
import androidx.wear.compose.material3.Text
import androidx.wear.compose.material3.lazy.transformedHeight
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.workout.pages.formatPlateConfigurationLabel
import com.gabstra.myworkoutassistant.presentation.theme.baseline
import com.gabstra.myworkoutassistant.presentation.theme.darkScheme
import com.gabstra.myworkoutassistant.preview.WearDevicePreviews
import com.gabstra.myworkoutassistant.shared.LightGray
import com.gabstra.myworkoutassistant.shared.MediumDarkGray
import com.gabstra.myworkoutassistant.shared.MediumLighterGray

data class LoadedPlateConfigurationOption(
    val plates: List<Double>,
    val label: String,
    val isCurrent: Boolean,
)

@Composable
fun LoadedPlateConfigurationPickerOverlay(
    show: Boolean,
    options: List<LoadedPlateConfigurationOption>,
    onSelect: (List<Double>) -> Unit,
    onDismiss: () -> Unit,
) {
    if (!show) return

    val scrollState = rememberTransformingLazyColumnState()
    val spec = rememberWearListTransformationSpec()
    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(
            dismissOnBackPress = true,
            dismissOnClickOutside = false,
            usePlatformDefaultWidth = false,
        ),
    ) {
        ScreenScaffold(
            modifier = Modifier
                .fillMaxSize()
                .background(MaterialTheme.colorScheme.background),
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
        ) { contentPadding ->
            TransformingLazyColumn(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(horizontal = WearPickerOverlayLayout.HorizontalPadding),
                contentPadding = PaddingValues(
                    top = contentPadding.calculateTopPadding() + WearPickerOverlayLayout.TopContentInset,
                    bottom = contentPadding.calculateBottomPadding(),
                ),
                state = scrollState,
            ) {
                item {
                    Text(
                        text = stringResource(R.string.components_what_is_loaded),
                        style = MaterialTheme.typography.titleMedium,
                        textAlign = TextAlign.Center,
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(top = 6.dp, bottom = 10.dp)
                            .transformedListItem(this, spec),
                    )
                }
                items(options.size) { index ->
                    val option = options[index]
                    if (option.isCurrent) {
                        CurrentPlateConfigurationButton(
                            modifier = Modifier
                                .fillMaxWidth()
                                .heightIn(min = 64.dp)
                                .transformedHeight(this, spec),
                            transformation = SurfaceTransformation(spec),
                            label = option.label,
                            currentLabel = stringResource(R.string.components_current_label),
                        )
                    } else {
                        ButtonWithText(
                            modifier = Modifier
                                .fillMaxWidth()
                                .heightIn(min = 64.dp)
                                .transformedHeight(this, spec),
                            transformation = SurfaceTransformation(spec),
                            text = option.label,
                            onClick = { onSelect(option.plates) },
                        )
                    }
                }
                item {
                    CancelButtonWithText(
                        modifier = Modifier
                            .fillMaxWidth()
                            .heightIn(min = 56.dp)
                            .transformedHeight(this, spec),
                        transformation = SurfaceTransformation(spec),
                        text = stringResource(R.string.components_action_cancel),
                        onClick = onDismiss,
                    )
                }
            }
        }
    }
}

/**
 * Non-selectable current configuration row. Uses the same tonal shape and typography as the
 * actionable rows, but keeps the M3 disabled container while explicitly setting readable disabled
 * content colors so the plate label and the "(Current)" caption stay legible on the dark theme.
 */
@Composable
private fun CurrentPlateConfigurationButton(
    modifier: Modifier = Modifier,
    transformation: SurfaceTransformation? = null,
    label: String,
    currentLabel: String,
) {
    FilledTonalButton(
        modifier = modifier,
        transformation = transformation,
        enabled = false,
        colors = ButtonDefaults.filledTonalButtonColors(
            disabledContainerColor = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.12f),
            disabledContentColor = LightGray,
        ),
        onClick = {},
    ) {
        Column(
            modifier = Modifier.fillMaxWidth(),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            SeparatedText(
                modifier = Modifier.fillMaxWidth().heightIn(min = 20.dp),
                text = label,
                style = MaterialTheme.typography.labelMedium,
                color = LightGray,
                textAlign = TextAlign.Center,
            )
            Text(
                text = currentLabel,
                style = MaterialTheme.typography.labelSmall,
                color = MediumLighterGray,
                textAlign = TextAlign.Center,
                maxLines = 1,
            )
        }
    }
}

@WearDevicePreviews
@Composable
private fun LoadedPlateConfigurationPickerOverlayPreview() {
    val barOnlyLabel = stringResource(R.string.page_plates_bar_only)
    val compactPlates = listOf(20.0, 15.0)
    val densePlates = listOf(25.0, 20.0, 20.0, 10.0, 5.0, 2.5)
    val currentPlates = listOf(20.0, 20.0, 10.0)
    MaterialTheme(
        colorScheme = darkScheme,
        typography = baseline,
    ) {
        LoadedPlateConfigurationPickerOverlay(
            show = true,
            options = listOf(
                LoadedPlateConfigurationOption(
                    plates = compactPlates,
                    label = formatPlateConfigurationLabel(compactPlates, barOnlyLabel),
                    isCurrent = false,
                ),
                LoadedPlateConfigurationOption(
                    plates = densePlates,
                    label = formatPlateConfigurationLabel(densePlates, barOnlyLabel),
                    isCurrent = false,
                ),
                LoadedPlateConfigurationOption(
                    plates = currentPlates,
                    label = formatPlateConfigurationLabel(currentPlates, barOnlyLabel),
                    isCurrent = true,
                ),
            ),
            onSelect = {},
            onDismiss = {},
        )
    }
}
