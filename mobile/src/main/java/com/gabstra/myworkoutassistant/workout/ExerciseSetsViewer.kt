package com.gabstra.myworkoutassistant.workout

import com.gabstra.myworkoutassistant.shared.workoutcomponents.formatReps
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.LoadedTimerHeader
import com.gabstra.myworkoutassistant.composables.MixedSetTableHeader
import com.gabstra.myworkoutassistant.composables.RestTableHeader
import com.gabstra.myworkoutassistant.composables.SetTableHeaderRow
import com.gabstra.myworkoutassistant.composables.SetTableHeaderUiModel
import com.gabstra.myworkoutassistant.composables.StrengthSetTableHeader
import com.gabstra.myworkoutassistant.composables.TimedSetTableHeader
import com.gabstra.myworkoutassistant.HapticsViewModel
import com.gabstra.myworkoutassistant.shared.formatWeight
import com.gabstra.myworkoutassistant.shared.MediumGray
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.RunningSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.sets.Set as WorkoutSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.utils.CalibrationHelper
import com.gabstra.myworkoutassistant.shared.workout.display.ExerciseSetDisplayRow
import com.gabstra.myworkoutassistant.shared.workout.display.buildExerciseSetDisplayRows
import com.gabstra.myworkoutassistant.shared.workout.display.buildSupersetSetDisplayRows
import com.gabstra.myworkoutassistant.shared.workout.display.buildWorkoutRestRowLabel
import com.gabstra.myworkoutassistant.shared.workout.display.buildWorkoutSetDisplayIdentifier
import com.gabstra.myworkoutassistant.shared.workout.display.buildSupersetAwareRowLabel
import com.gabstra.myworkoutassistant.shared.workout.display.resolveSupersetExercisePrefix
import com.gabstra.myworkoutassistant.shared.workout.display.findDisplayRowIndex
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.viewmodels.WorkoutViewModel
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import java.util.Locale
import java.util.UUID

fun FormatTime(seconds: Int): String {
    val hours = seconds / 3600
    val minutes = (seconds % 3600) / 60
    val remainingSeconds = seconds % 60
    return if (hours > 0) {
        String.format(Locale.US, "%02d:%02d:%02d", hours, minutes, remainingSeconds)
    } else {
        String.format(Locale.US, "%02d:%02d", minutes, remainingSeconds)
    }
}

@Composable
fun SetTableRow(
    viewModel: WorkoutViewModel,
    modifier: Modifier = Modifier,
    setState: WorkoutState.Set,
    setIdentifier: String? = null,
    sideBadge: String? = null,
    color: Color = MaterialTheme.colorScheme.onBackground,
    weightTextColor: Color? = null,
    hasUnconfirmedLoadSelectionForExercise: Boolean = false,
    header: SetTableHeaderUiModel? = null,
) {
    val equipment = setState.equipmentId?.let { viewModel.getEquipmentById(it) }

    val typography = MaterialTheme.typography
    val itemStyle = remember(typography) { typography.headlineMedium.copy(fontWeight = FontWeight.Bold) }

    val actualWeightTextColor = weightTextColor ?: color

    val isCalibrationSet = when (val set = setState.set) {
        is BodyWeightSet -> set.subCategory == SetSubCategory.CalibrationSet
        is WeightSet -> set.subCategory == SetSubCategory.CalibrationSet
        else -> false
    }

    val isPendingCalibration = CalibrationHelper.shouldShowPendingCalibrationForWorkSet(
        setState = setState,
        hasUnconfirmedLoadSelectionForExercise = hasUnconfirmedLoadSelectionForExercise
    )
    val shouldHideCalibrationExecutionWeight = CalibrationHelper.shouldHideCalibrationExecutionWeight(
        setState = setState,
        hasUnconfirmedLoadSelectionForExercise = hasUnconfirmedLoadSelectionForExercise
    )

    val rowSetContentDescription = when {
        !setIdentifier.isNullOrBlank() && !sideBadge.isNullOrBlank() -> "$setIdentifier$sideBadge"
        !setIdentifier.isNullOrBlank() -> setIdentifier
        !sideBadge.isNullOrBlank() -> sideBadge
        else -> null
    }
    val baseSetDisplayText = rowSetContentDescription ?: ""

    Box(
        modifier = modifier,
    ) {
        Row(
            modifier = Modifier.fillMaxSize(),
            verticalAlignment = Alignment.CenterVertically
        ) {
            ScalableText(
                modifier = Modifier.weight(1f),
                text = baseSetDisplayText,
                style = itemStyle,
                textAlign = TextAlign.Center,
                color = color
            )

            when (val data = setState.currentSetData) {
                is WeightSetData -> {
                    val weightSetData = data
                    val weightText = equipment?.formatWeight(weightSetData.actualWeight) ?: "-"
                    val displayWeightText = when {
                        shouldHideCalibrationExecutionWeight -> stringResource(R.string.loc_calibration_tbd)
                        isCalibrationSet -> weightText
                        isPendingCalibration -> stringResource(R.string.loc_calibration_tbd)
                        else -> weightText
                    }
                    ScalableText(
                        modifier = Modifier.weight(2f),
                        text = displayWeightText,
                        style = itemStyle,
                        textAlign = TextAlign.Center,
                        color = actualWeightTextColor
                    )
                    ScalableText(
                        modifier = Modifier.weight(1f),
                        text = viewModel.exercisesById[setState.exerciseId].formatReps(weightSetData.actualReps),
                        style = itemStyle,
                        textAlign = TextAlign.Center,
                        color = color
                    )
                }

                is BodyWeightSetData -> {
                    val bodyWeightSetData = data
                    val baseWeightText = if (equipment != null && bodyWeightSetData.additionalWeight != 0.0) {
                        equipment.formatWeight(bodyWeightSetData.additionalWeight)
                    } else {
                        stringResource(R.string.loc_body_weight_short)
                    }
                    val weightText = when {
                        shouldHideCalibrationExecutionWeight -> stringResource(R.string.loc_calibration_tbd)
                        isCalibrationSet && equipment != null && bodyWeightSetData.additionalWeight != 0.0 -> baseWeightText
                        isPendingCalibration -> stringResource(R.string.loc_calibration_tbd)
                        else -> baseWeightText
                    }

                    ScalableText(
                        modifier = Modifier.weight(2f),
                        text = weightText,
                        style = itemStyle,
                        textAlign = TextAlign.Center,
                        color = actualWeightTextColor
                    )
                    ScalableText(
                        modifier = Modifier.weight(1f),
                        text = viewModel.exercisesById[setState.exerciseId].formatReps(bodyWeightSetData.actualReps),
                        style = itemStyle,
                        textAlign = TextAlign.Center,
                        color = color
                    )
                }

                is TimedDurationSetData, is EnduranceSetData -> {
                    val (millis, weight) = when (data) {
                        is TimedDurationSetData -> data.startTimer to data.actualWeight
                        is EnduranceSetData -> data.startTimer to data.actualWeight
                    }
                    val showLoad = weight != null && header != null && header.secondaryLabel != null
                    if (showLoad) {
                        ScalableText(
                            modifier = Modifier.weight(header.valueWeight),
                            text = equipment?.formatWeight(weight) ?: formatWeight(weight),
                            style = itemStyle,
                            textAlign = TextAlign.Center,
                            color = actualWeightTextColor,
                        )
                    }
                    ScalableText(
                        modifier = Modifier.weight(if (showLoad) header.detailWeight else header?.valueWeight ?: 3f),
                        text = FormatTime(millis / 1000),
                        style = itemStyle,
                        textAlign = TextAlign.Center,
                        color = color,
                    )
                    if (!showLoad && header != null && header.detailWeight > 0f) {
                        Spacer(Modifier.weight(header.detailWeight))
                    }
                }

                is RunningSetData -> {
                    ScalableText(
                        modifier = Modifier.weight(header?.valueWeight ?: 3f),
                        text = stringResource(R.string.history_running_fallback),
                        style = itemStyle,
                        textAlign = TextAlign.Center,
                        color = color,
                    )
                    if (header != null && header.detailWeight > 0f) Spacer(Modifier.weight(header.detailWeight))
                }

                else -> throw RuntimeException("Unsupported set type")
            }
        }

    }
}

private enum class MobileProgressState { PAST, CURRENT, FUTURE }

@Composable
private fun mobileProgressRowAccentColor(
    progressState: MobileProgressState,
    rowIndex: Int,
    currentRowIndex: Int,
): Color {
    val completedColor = MaterialTheme.colorScheme.onBackground
    return when (progressState) {
        MobileProgressState.PAST -> completedColor
        MobileProgressState.CURRENT -> when {
            rowIndex == currentRowIndex -> MaterialTheme.colorScheme.primary
            rowIndex < currentRowIndex -> completedColor
            else -> MaterialTheme.colorScheme.primary.copy(alpha = 0.8f)
        }
        // Wear maps surfaceContainerHigh to MediumGray. Mobile intentionally uses a
        // darker value for that token globally, so use the shared Wear row color here.
        MobileProgressState.FUTURE -> MediumGray
    }
}

@Composable
private fun CenteredLabelRow(
    modifier: Modifier,
    text: String,
    textColor: Color,
) {
    val itemStyle = MaterialTheme.typography.headlineMedium.copy(fontWeight = FontWeight.Bold)
    Box(
        modifier = modifier
            .fillMaxSize()
            .padding(1.dp),
        contentAlignment = Alignment.Center
    ) {
        ScalableText(
            text = text,
            style = itemStyle,
            textAlign = TextAlign.Center,
            color = textColor
        )
    }
}

@Composable
fun ExerciseSetsViewer(
    modifier: Modifier = Modifier,
    viewModel: WorkoutViewModel,
    hapticsViewModel: HapticsViewModel,
    exercise: Exercise,
    currentSet: WorkoutSet,
    customColor: Color? = null,
    customBorderColor: Color? = null,
    customTextColor: Color? = null,
    customMarkAsDone: Boolean? = null,
    overrideSetIndex: Int? = null,
    isFutureExercise: Boolean = false,
) {
    val supersetId = viewModel.supersetIdByExerciseId[exercise.id]
    val displayRows: List<ExerciseSetDisplayRow> = remember(exercise.id, supersetId, viewModel.allWorkoutStates.size) {
        if (supersetId != null) {
            buildSupersetSetDisplayRows(viewModel = viewModel, supersetId = supersetId)
        } else {
            buildExerciseSetDisplayRows(viewModel = viewModel, exerciseId = exercise.id)
        }
    }
    val headers = displayRows.asSequence().mapNotNull { row ->
        when (val data = (row as? ExerciseSetDisplayRow.SetRow)?.state?.currentSetData) {
            is WeightSetData, is BodyWeightSetData -> StrengthSetTableHeader
            is TimedDurationSetData -> if (data.actualWeight == null) TimedSetTableHeader else LoadedTimerHeader
            is EnduranceSetData -> if (data.actualWeight == null) TimedSetTableHeader else LoadedTimerHeader
            is RunningSetData -> SetTableHeaderUiModel(primaryLabel = "RUN")
            else -> null
        }
    }.distinct().take(2).toList()
    val header = when {
        headers.size > 1 -> MixedSetTableHeader
        headers.isNotEmpty() -> headers.first()
        displayRows.any { it is ExerciseSetDisplayRow.RestRow } -> RestTableHeader
        else -> null
    }

    val currentWorkoutState by viewModel.workoutState.collectAsState()
    val setIndex = overrideSetIndex ?: findDisplayRowIndex(
        displayRows = displayRows,
        stateToMatch = currentWorkoutState,
        fallbackSetId = currentSet.id
    )

    val exerciseIdsForLoadFlag: Set<UUID> = remember(displayRows) {
        displayRows.mapNotNull { row ->
            (row as? ExerciseSetDisplayRow.SetRow)?.state?.exerciseId
        }.toSet()
    }

    val hasUnconfirmedLoadByExerciseId: Map<UUID, Boolean> = remember(
        exerciseIdsForLoadFlag,
        viewModel.allWorkoutStates.size,
    ) {
        exerciseIdsForLoadFlag.associateWith { exerciseId ->
            CalibrationHelper.hasUnconfirmedLoadSelectionForExercise(
                allWorkoutStates = viewModel.allWorkoutStates,
                exerciseId = exerciseId
            )
        }
    }

    val density = LocalDensity.current

    val itemHeightDp = 46.dp
    val rowHeightDp = 42.dp
    val targetScrollPosition = if (setIndex in displayRows.indices) {
        with(density) { (setIndex * itemHeightDp.toPx()).toInt() }
    } else {
        0
    }
    val scrollState = key(exercise.id) {
        rememberScrollState(initial = targetScrollPosition)
    }

    val progressState = when {
        customMarkAsDone == true -> MobileProgressState.PAST
        isFutureExercise || customMarkAsDone == false -> MobileProgressState.FUTURE
        else -> MobileProgressState.CURRENT
    }

    LaunchedEffect(setIndex, exercise.id) {
        if (scrollState.value != targetScrollPosition) {
            scrollState.scrollTo(targetScrollPosition)
        }
    }

    @Composable
    fun MeasuredSetTableRow(
        displayRow: ExerciseSetDisplayRow,
        rowIndex: Int,
    ) {
        val rowAccentColor = mobileProgressRowAccentColor(
            progressState = progressState,
            rowIndex = rowIndex,
            currentRowIndex = setIndex,
        )
        val borderColor = customBorderColor ?: customColor ?: rowAccentColor
        val textColor = customTextColor ?: customColor ?: rowAccentColor
        val weightTextColor = textColor

        Row(
            modifier = Modifier
                .fillMaxWidth()
                .height(itemHeightDp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            val rowModifier = Modifier
                .fillMaxWidth()
                .height(rowHeightDp)
                .clip(MaterialTheme.shapes.extraLarge)
                .background(MaterialTheme.colorScheme.background)
                .border(BorderStroke(1.dp, borderColor), MaterialTheme.shapes.extraLarge)

            when (displayRow) {
                is ExerciseSetDisplayRow.SetRow -> SetTableRow(
                    modifier = rowModifier,
                    viewModel = viewModel,
                    setState = displayRow.state,
                    header = header,
                    setIdentifier = buildWorkoutSetDisplayIdentifier(
                        viewModel = viewModel,
                        exerciseId = displayRow.state.exerciseId,
                        setState = displayRow.state
                    ),
                    sideBadge = displayRow.sideBadge,
                    color = textColor,
                    weightTextColor = weightTextColor,
                    hasUnconfirmedLoadSelectionForExercise = hasUnconfirmedLoadByExerciseId[displayRow.state.exerciseId]
                        ?: false
                )
                is ExerciseSetDisplayRow.CalibrationLoadSelectRow -> CenteredLabelRow(
                    modifier = rowModifier,
                    text = buildSupersetAwareRowLabel(
                        supersetPrefix = resolveSupersetExercisePrefix(
                            viewModel = viewModel,
                            exerciseId = displayRow.state.exerciseId,
                        ),
                        label = stringResource(R.string.loc_select_load),
                    ),
                    textColor = textColor
                )
                is ExerciseSetDisplayRow.CalibrationRIRRow -> CenteredLabelRow(
                    modifier = rowModifier,
                    text = buildSupersetAwareRowLabel(
                        supersetPrefix = resolveSupersetExercisePrefix(
                            viewModel = viewModel,
                            exerciseId = displayRow.state.exerciseId,
                        ),
                        label = stringResource(R.string.loc_set_rir),
                    ),
                    textColor = textColor
                )
                is ExerciseSetDisplayRow.RestRow -> CenteredLabelRow(
                    modifier = rowModifier,
                    text = buildWorkoutRestRowLabel(
                        restState = displayRow.state,
                        labelFormat = stringResource(R.string.loc_scr_rest_row),
                    ),
                    textColor = textColor
                )
            }
        }
    }

    val prototypeItem = @Composable {
        val firstRow = displayRows.firstOrNull()
        if (firstRow != null) {
            MeasuredSetTableRow(displayRow = firstRow, rowIndex = 0)
        }
    }

    Column(modifier = modifier) {
        if (header != null) {
            SetTableHeaderRow(
                header = header,
                headerColor = MaterialTheme.colorScheme.onBackground,
                horizontalPadding = 2.dp,
                verticalPadding = 0.dp,
            )
        }
        DynamicHeightColumn(
            modifier = Modifier.weight(1f).fillMaxWidth(),
            prototypeItem = { prototypeItem() },
        ) {
            Column(modifier = Modifier.fillMaxWidth().verticalScroll(scrollState)) {
                displayRows.forEachIndexed { index, displayRow ->
                    MeasuredSetTableRow(displayRow, index)
                }
            }
        }
    }
}
