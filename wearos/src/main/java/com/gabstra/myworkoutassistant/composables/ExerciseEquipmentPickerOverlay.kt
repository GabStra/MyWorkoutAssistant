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
import androidx.wear.compose.material3.ButtonDefaults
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
import com.gabstra.myworkoutassistant.shared.LightGray
import com.gabstra.myworkoutassistant.shared.MediumDarkGray
import java.util.UUID

/**
 * Shared spacing for the Wear picker overlays. The extra top inset keeps long titles clear of the
 * 40mm round bezel chord, and the same values keep equipment, plate and superset pickers aligned.
 */
internal object WearPickerOverlayLayout {
    val HorizontalPadding = WorkoutPagerLayoutTokens.OverlayContentHorizontalPadding
    val TopContentInset = 12.dp
}

data class ExerciseEquipmentPickerOption(
    val equipmentId: UUID?,
    val label: String,
    val isCurrent: Boolean
)

@Composable
fun ExerciseEquipmentPickerOverlay(
    show: Boolean,
    exerciseName: String,
    options: List<ExerciseEquipmentPickerOption>,
    onSelect: (UUID?) -> Unit,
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
                    FadingText(
                        text = exerciseName,
                        style = MaterialTheme.typography.titleMedium,
                        textAlign = TextAlign.Center,
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(start = 16.dp, end = 16.dp, top = 6.dp, bottom = 4.dp)
                            .transformedListItem(this, spec)
                    )
                }
                item {
                    Text(
                        text = stringResource(R.string.components_choose_equipment),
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
                            text = stringResource(R.string.components_current_suffix, option.label),
                        )
                    } else {
                        ButtonWithText(
                            modifier = itemModifier,
                            transformation = SurfaceTransformation(spec),
                            text = option.label,
                            onClick = { onSelect(option.equipmentId) }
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

/**
 * Non-selectable current option row with explicit disabled colors. The Material3 disabled content
 * color (onSurface at 38%) measured ~3.0:1 on the dark disabled container, so use an explicit
 * readable gray while keeping the row disabled and exposed to accessibility services.
 */
@Composable
internal fun CurrentPickerOptionButton(
    modifier: Modifier = Modifier,
    transformation: SurfaceTransformation? = null,
    text: String,
) {
    ButtonWithText(
        modifier = modifier,
        transformation = transformation,
        text = text,
        enabled = false,
        colors = ButtonDefaults.filledTonalButtonColors(
            disabledContainerColor = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.12f),
            disabledContentColor = LightGray,
        ),
        onClick = {},
    )
}

@WearDevicePreviews
@Composable
private fun ExerciseEquipmentPickerOverlayPreview() {
    MaterialTheme(
        colorScheme = darkScheme,
        typography = baseline,
    ) {
        ExerciseEquipmentPickerOverlay(
            show = true,
            exerciseName = "Incline Dumbbell Press",
            options = listOf(
                ExerciseEquipmentPickerOption(
                    equipmentId = UUID.fromString("11111111-1111-1111-1111-111111111111"),
                    label = "Dumbbells",
                    isCurrent = false,
                ),
                ExerciseEquipmentPickerOption(
                    equipmentId = UUID.fromString("22222222-2222-2222-2222-222222222222"),
                    label = "Adjustable Bench Press Station",
                    isCurrent = false,
                ),
                ExerciseEquipmentPickerOption(
                    equipmentId = UUID.fromString("33333333-3333-3333-3333-333333333333"),
                    label = "Dual Cable Crossover Tower",
                    isCurrent = true,
                ),
            ),
            onSelect = {},
            onDismiss = {},
        )
    }
}
