package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.wear.compose.foundation.lazy.TransformingLazyColumn
import androidx.wear.compose.foundation.lazy.rememberTransformingLazyColumnState
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.ScreenScaffold
import androidx.wear.compose.material3.ScrollIndicator
import androidx.wear.compose.material3.ScrollIndicatorDefaults
import androidx.wear.compose.material3.SurfaceTransformation
import androidx.wear.compose.material3.Text
import androidx.wear.compose.material3.lazy.transformedHeight
import com.gabstra.myworkoutassistant.presentation.theme.baseline
import com.gabstra.myworkoutassistant.presentation.theme.darkScheme
import com.gabstra.myworkoutassistant.preview.WearDevicePreviews
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.shared.MediumDarkGray

data class SupersetStartMemberOption(
    val memberIndex: Int,
    val name: String,
    val isCurrent: Boolean
)

/**
 * Rotating EMOM: pick the movement the rotation starts from, or build the full
 * member order one position at a time.
 */
@Composable
fun SupersetStartMemberPickerOverlay(
    show: Boolean,
    title: String,
    options: List<SupersetStartMemberOption>,
    onSelect: (Int) -> Unit,
    onDismiss: () -> Unit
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
                        trackColor = MediumDarkGray
                    )
                )
            }
        ) { contentPadding ->
            TransformingLazyColumn(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(horizontal = WearPickerOverlayLayout.HorizontalPadding),
                contentPadding = PaddingValues(
                    top = contentPadding.calculateTopPadding() + WearPickerOverlayLayout.TopContentInset,
                    bottom = contentPadding.calculateBottomPadding(),
                ),
                state = scrollState
            ) {
                item {
                    Text(
                        text = title,
                        style = MaterialTheme.typography.titleMedium,
                        textAlign = TextAlign.Center,
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(top = 6.dp, bottom = 4.dp)
                            .transformedListItem(this, spec)
                    )
                }
                item {
                    Text(
                        text = stringResource(R.string.components_superset_rotation_description),
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        textAlign = TextAlign.Center,
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(bottom = 10.dp)
                            .transformedListItem(this, spec)
                    )
                }
                items(options.size) { index ->
                    val option = options[index]
                    val itemModifier = Modifier
                        .fillMaxWidth()
                        .heightIn(min = 56.dp)
                        .transformedHeight(this, spec)
                    if (option.isCurrent) {
                        CurrentPickerOptionButton(
                            modifier = itemModifier,
                            transformation = SurfaceTransformation(spec),
                            text = stringResource(R.string.components_current_suffix, option.name),
                        )
                    } else {
                        ButtonWithText(
                            modifier = itemModifier,
                            transformation = SurfaceTransformation(spec),
                            text = option.name,
                            onClick = { onSelect(option.memberIndex) }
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
                        onClick = onDismiss
                    )
                }
            }
        }
    }
}

@WearDevicePreviews
@Composable
private fun SupersetStartMemberPickerOverlayPreview() {
    MaterialTheme(
        colorScheme = darkScheme,
        typography = baseline,
    ) {
        SupersetStartMemberPickerOverlay(
            show = true,
            title = "Choose the starting movement for the rotating superset",
            options = listOf(
                SupersetStartMemberOption(
                    memberIndex = 0,
                    name = "Dumbbell Bench Press",
                    isCurrent = false,
                ),
                SupersetStartMemberOption(
                    memberIndex = 1,
                    name = "Single-Arm Cable Lateral Raise",
                    isCurrent = false,
                ),
                SupersetStartMemberOption(
                    memberIndex = 2,
                    name = "Incline Dumbbell Press (Neutral Grip)",
                    isCurrent = true,
                ),
            ),
            onSelect = {},
            onDismiss = {},
        )
    }
}
