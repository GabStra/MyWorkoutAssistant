package com.gabstra.myworkoutassistant.composables

import androidx.compose.ui.text.AnnotatedString
import androidx.compose.foundation.combinedClickable
import androidx.compose.ui.platform.testTag
import com.gabstra.myworkoutassistant.shared.SetHistory
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.wrapContentHeight
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.PlatformTextStyle
import androidx.compose.ui.text.TextMeasurer
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.style.LineHeightStyle
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import kotlin.math.roundToInt
import androidx.compose.ui.unit.sp
import androidx.wear.compose.foundation.lazy.TransformingLazyColumnScope
import androidx.wear.compose.foundation.lazy.items
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text
import androidx.wear.compose.material3.lazy.TransformationSpec
import androidx.wear.compose.material3.lazy.transformedHeight
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.presentation.theme.workoutSecondaryContent
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.FormatTime
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.shared.Green
import com.gabstra.myworkoutassistant.shared.Red
import com.gabstra.myworkoutassistant.shared.Yellow
import com.gabstra.myworkoutassistant.shared.formatWeight
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.utils.CalibrationHelper
import com.gabstra.myworkoutassistant.shared.workout.display.ExerciseSetDisplayRow
import com.gabstra.myworkoutassistant.shared.workout.display.buildExerciseSetDisplayRows
import com.gabstra.myworkoutassistant.shared.workout.display.buildSupersetSetDisplayRows
import com.gabstra.myworkoutassistant.shared.workout.display.buildUnilateralSideLabel
import com.gabstra.myworkoutassistant.shared.workout.display.buildWorkoutSetDisplayIdentifier
import com.gabstra.myworkoutassistant.shared.workout.display.buildSupersetAwareRowLabel
import com.gabstra.myworkoutassistant.shared.workout.display.formatWorkoutRestRowLabel
import com.gabstra.myworkoutassistant.shared.workout.display.resolveSupersetExercisePrefix
import com.gabstra.myworkoutassistant.shared.workout.display.findDisplayRowIndex
import com.gabstra.myworkoutassistant.shared.workout.display.setLikeIdOrNull
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import java.util.UUID

enum class ProgressState { PAST, CURRENT, FUTURE }

@Composable
internal fun progressRowAccentColor(
    progressState: ProgressState,
    rowIndex: Int,
    currentRowIndex: Int,
): Color {
    val completedColor = MaterialTheme.colorScheme.onBackground
    return when (progressState) {
        ProgressState.PAST -> completedColor
        ProgressState.CURRENT -> when {
            rowIndex == currentRowIndex -> MaterialTheme.colorScheme.primary
            rowIndex < currentRowIndex -> completedColor
            else -> MaterialTheme.colorScheme.primary.copy(alpha = 0.5f)
        }
        ProgressState.FUTURE -> MaterialTheme.colorScheme.surfaceContainerHigh
    }
}

private fun trendPreferHigher(current: Int, previous: Int): SetTrendIndicator? = when {
    current > previous -> SetTrendIndicator(glyph = "↑", color = Green)
    current < previous -> SetTrendIndicator(glyph = "↓", color = Red)
    else -> null
}

private fun trendPreferHigher(current: Double, previous: Double): SetTrendIndicator? = when {
    current > previous -> SetTrendIndicator(glyph = "↑", color = Green)
    current < previous -> SetTrendIndicator(glyph = "↓", color = Red)
    else -> null
}

@Composable
private fun ExerciseSetRowFadingCell(
    text: AnnotatedString,
    hideSetListRowText: Boolean,
    style: TextStyle,
    color: Color,
    modifier: Modifier = Modifier,
) {
    if (hideSetListRowText) {
        Box(modifier = modifier)
    } else {
        ScalableFadingText(
            modifier = modifier,
            text = text,
            style = style,
            color = color,
        )
    }
}

internal fun buildSetIdentifier(
    viewModel: AppViewModel,
    exerciseId: UUID,
    setState: WorkoutState.Set,
): String? = buildWorkoutSetDisplayIdentifier(viewModel, exerciseId, setState)

internal fun buildUnilateralSideBadge(
    sideIndex: UInt?,
    intraSetTotal: UInt?,
): String? = buildUnilateralSideLabel(sideIndex, intraSetTotal)

internal fun resolveExerciseSetsScrollTargetIndex(
    viewModel: AppViewModel,
    exercise: Exercise,
    currentSet: com.gabstra.myworkoutassistant.shared.sets.Set,
    stateToMatch: WorkoutState?,
    firstSetListItemIndex: Int,
): Int? {
    val supersetId = viewModel.supersetIdByExerciseId[exercise.id]
    val displayRows = if (supersetId != null) {
        buildSupersetSetDisplayRows(viewModel = viewModel, supersetId = supersetId)
    } else {
        buildExerciseSetDisplayRows(viewModel = viewModel, exerciseId = exercise.id)
    }
    if (displayRows.isEmpty()) return null

    val setIndex = stateToMatch?.let {
        findDisplayRowIndex(
            displayRows = displayRows,
            stateToMatch = it,
            fallbackSetId = currentSet.id
        )
    } ?: 0
    return (firstSetListItemIndex + setIndex).coerceAtLeast(firstSetListItemIndex)
}

internal data class SetTrendIndicator(
    val glyph: String,
    val color: Color,
)

internal fun buildSetTrendIndicator(setState: WorkoutState.Set): SetTrendIndicator? {
    return when (compareSets(setState.historicalSetData, setState.currentSetData)) {
        SetComparison.BETTER -> SetTrendIndicator(glyph = "↑", color = Green)
        SetComparison.WORSE -> SetTrendIndicator(glyph = "↓", color = Red)
        SetComparison.MIXED -> SetTrendIndicator(glyph = "~", color = Yellow)
        SetComparison.EQUAL -> null
    }
}

internal fun resolveSetTrendIndicator(setState: WorkoutState.Set): SetTrendIndicator? {
    val isWorkSet = when (val set = setState.set) {
        is WeightSet -> set.subCategory == SetSubCategory.WorkSet
        is com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet ->
            set.subCategory == SetSubCategory.WorkSet
        else -> false
    }
    if (!isWorkSet) return null
    return buildSetTrendIndicator(setState)
}

internal fun userEditedTrendForWeight(setState: WorkoutState.Set): SetTrendIndicator? {
    val previousSetData = setState.previousSetData ?: return null
    val currentSetData = setState.currentSetData
    return when {
        previousSetData is WeightSetData && currentSetData is WeightSetData ->
            trendPreferHigher(currentSetData.actualWeight, previousSetData.actualWeight)
        previousSetData is BodyWeightSetData && currentSetData is BodyWeightSetData ->
            trendPreferHigher(currentSetData.additionalWeight, previousSetData.additionalWeight)
        else -> null
    }
}

internal fun userEditedTrendForReps(setState: WorkoutState.Set): SetTrendIndicator? {
    val previousSetData = setState.previousSetData ?: return null
    val currentSetData = setState.currentSetData
    return when {
        previousSetData is WeightSetData && currentSetData is WeightSetData ->
            trendPreferHigher(currentSetData.actualReps, previousSetData.actualReps)
        previousSetData is BodyWeightSetData && currentSetData is BodyWeightSetData ->
            trendPreferHigher(currentSetData.actualReps, previousSetData.actualReps)
        else -> null
    }
}

internal fun userEditedTrendForTime(setState: WorkoutState.Set): SetTrendIndicator? {
    val previousSetData = setState.previousSetData ?: return null
    val currentSetData = setState.currentSetData
    return when {
        previousSetData is TimedDurationSetData && currentSetData is TimedDurationSetData ->
            trendPreferHigher(currentSetData.startTimer, previousSetData.startTimer)
        previousSetData is EnduranceSetData && currentSetData is EnduranceSetData ->
            trendPreferHigher(currentSetData.startTimer, previousSetData.startTimer)
        else -> null
    }
}

private fun isWorkSet(setState: WorkoutState.Set): Boolean = when (val set = setState.set) {
    is WeightSet -> set.subCategory == SetSubCategory.WorkSet
    is com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet ->
        set.subCategory == SetSubCategory.WorkSet
    else -> false
}

internal fun trendForWeight(setState: WorkoutState.Set): SetTrendIndicator? {
    if (!isWorkSet(setState)) return null
    val prev = setState.historicalSetData ?: return null
    val curr = setState.currentSetData
    return when {
        curr is WeightSetData && prev is WeightSetData ->
            trendPreferHigher(curr.actualWeight, prev.actualWeight)
        curr is BodyWeightSetData && prev is BodyWeightSetData ->
            trendPreferHigher(curr.getWeight(), prev.getWeight())
        else -> null
    }
}

internal fun trendForReps(setState: WorkoutState.Set): SetTrendIndicator? {
    if (!isWorkSet(setState)) return null
    val prev = setState.historicalSetData ?: return null
    val curr = setState.currentSetData
    return when {
        curr is WeightSetData && prev is WeightSetData ->
            trendPreferHigher(curr.actualReps, prev.actualReps)
        curr is BodyWeightSetData && prev is BodyWeightSetData ->
            trendPreferHigher(curr.actualReps, prev.actualReps)
        else -> null
    }
}

internal fun trendForTime(setState: WorkoutState.Set): SetTrendIndicator? {
    val prev = setState.historicalSetData ?: return null
    val curr = setState.currentSetData
    return when {
        curr is TimedDurationSetData && prev is TimedDurationSetData -> {
            val beforeDuration = prev.displayDurationSeconds()
            val afterDuration = curr.displayDurationSeconds()
            trendPreferHigher(afterDuration, beforeDuration)
        }
        curr is EnduranceSetData && prev is EnduranceSetData -> {
            val beforeDuration = prev.displayDurationSeconds()
            val afterDuration = curr.displayDurationSeconds()
            trendPreferHigher(afterDuration, beforeDuration)
        }
        else -> null
    }
}

private const val SetValueColumnWeight = 2f

internal enum class ExerciseSetsHeaderType { WEIGHT, TIME, MIXED }

@Composable
internal fun ExerciseSetsTableHeader(
    modifier: Modifier = Modifier,
    headerType: ExerciseSetsHeaderType,
    compact: Boolean,
    singleSet: Boolean = false,
) {
    val color = if (singleSet) MaterialTheme.colorScheme.workoutSecondaryContent else MaterialTheme.colorScheme.onBackground
    val weightHeader = stringResource(if (singleSet) R.string.set_label_weight else R.string.set_label_weight_kg)
    val baseStyle = MaterialTheme.typography.bodyExtraSmall
    val density = LocalDensity.current
    // Keep a gap between adjacent labels even when the system font scale is large.
    val headerStyle = if (compact) {
        val maxSize = with(density) { 11.dp.toSp() }
        baseStyle.copy(fontSize = minOf(baseStyle.fontSize.value, maxSize.value).sp)
    } else baseStyle
    val minSize = with(density) { minOf(8.sp.toDp(), 8.dp).toSp() }
    val setHeader = stringResource(R.string.components_table_set)
    val repsHeader = stringResource(R.string.set_label_reps)
    val timeHeader = stringResource(R.string.components_table_time_only)
    val resultHeader = stringResource(R.string.components_table_result)
    val detailHeader = stringResource(R.string.components_table_detail)

    Row(
        modifier = modifier.fillMaxWidth().padding(horizontal = ExercisesPageSetRowHorizontalPadding),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        ScalableFadingText(
            text = setHeader, modifier = Modifier.weight(1f).height(16.dp).padding(horizontal = 2.dp),
            style = headerStyle, minTextSize = minSize, color = color,
        )
        ScalableFadingText(
            text = when (headerType) {
                ExerciseSetsHeaderType.WEIGHT -> weightHeader
                ExerciseSetsHeaderType.TIME -> timeHeader
                ExerciseSetsHeaderType.MIXED -> resultHeader
            },
            modifier = Modifier.weight(SetValueColumnWeight).height(16.dp).padding(horizontal = 2.dp),
            style = headerStyle, minTextSize = minSize, color = color,
        )
        if (headerType != ExerciseSetsHeaderType.TIME) {
            ScalableFadingText(
                text = if (headerType == ExerciseSetsHeaderType.MIXED) detailHeader else repsHeader,
                modifier = Modifier.weight(1f).height(16.dp).padding(horizontal = 2.dp),
                style = headerStyle, minTextSize = minSize, color = color,
            )
        }
    }
}

@Composable
internal fun RestSetsTableHeader(
    modifier: Modifier = Modifier,
) {
    val headerStyle = MaterialTheme.typography.bodyExtraSmall
    Row(
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = ExercisesPageSetRowHorizontalPadding),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        ScalableFadingText(
            text = stringResource(R.string.components_table_time_only),
            modifier = Modifier
                .weight(1f)
                .height(16.dp),
            style = headerStyle,
            minTextSize = 8.sp,
        )
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun SetTableRow(
    hapticsViewModel: HapticsViewModel,
    viewModel: AppViewModel,
    modifier: Modifier = Modifier,
    setState: WorkoutState.Set,
    setIdentifier: String? = null,
    sideBadge: String? = null,
    index: Int?,
    isCurrentSet: Boolean,
    textColor: Color = MaterialTheme.colorScheme.onBackground,
    hasUnconfirmedLoadSelectionForExercise: Boolean = false,
    hideSetListRowText: Boolean = false,
    itemStyle: TextStyle = MaterialTheme.typography.numeralSmall,
) {
    val equipment = setState.equipmentId?.let { viewModel.getEquipmentById(it) }
    val tbdText = stringResource(R.string.components_value_tbd)
    val bodyWeightAbbrev = stringResource(R.string.set_body_weight_abbrev)
    val isCalibrationSet = CalibrationHelper.isCalibrationSetBySubCategory(setState.set)
    val isPendingCalibration = CalibrationHelper.shouldShowPendingCalibrationForWorkSet(
        setState = setState,
        hasUnconfirmedLoadSelectionForExercise
    )
    val shouldHideCalibrationExecutionWeight = CalibrationHelper.shouldHideCalibrationExecutionWeight(
        setState = setState,
        hasUnconfirmedLoadSelectionForExercise = hasUnconfirmedLoadSelectionForExercise
    )

    Box(
        modifier = modifier,
    ){
        val rowSetContentDescription = when {
            !setIdentifier.isNullOrBlank() && !sideBadge.isNullOrBlank() -> "$setIdentifier$sideBadge"
            !setIdentifier.isNullOrBlank() -> setIdentifier
            !sideBadge.isNullOrBlank() -> sideBadge
            else -> null
        }
        Row(
            modifier = Modifier
                .fillMaxSize()
                .padding(
                    horizontal = ExercisesPageSetRowHorizontalPadding,
                    vertical = ExercisesPageSetRowVerticalPadding,
                )
                .then(
                    rowSetContentDescription?.let { contentDescription ->
                        Modifier.semantics(mergeDescendants = false) {
                            this.contentDescription = contentDescription
                        }
                    } ?: Modifier
                ),
            verticalAlignment = Alignment.CenterVertically
        ) {
            val baseSetDisplayText = rowSetContentDescription ?: ""
            ExerciseSetRowFadingCell(
                text = AnnotatedString(baseSetDisplayText),
                hideSetListRowText = hideSetListRowText,
                style = itemStyle,
                color = textColor,
                modifier = Modifier
                    .weight(1f)
                    .then(
                        if (!setIdentifier.isNullOrBlank()) {
                            Modifier.semantics(mergeDescendants = false) {
                                contentDescription = setIdentifier
                            }
                        } else Modifier
                    ),
            )

            when (setState.currentSetData) {
                is WeightSetData -> {
                    val weightSetData = (setState.currentSetData as WeightSetData)

                    val weightText = equipment?.formatWeight(weightSetData.actualWeight)
                        ?: formatWeight(weightSetData.actualWeight)
                    val displayWeightText = when {
                        shouldHideCalibrationExecutionWeight -> tbdText
                        isCalibrationSet && setState.isCalibrationSet -> weightText
                        isPendingCalibration -> tbdText
                        else -> weightText
                    }

                    Row(
                        modifier = Modifier.weight(SetValueColumnWeight),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(2.5.dp,Alignment.CenterHorizontally)
                    ) {
                        ExerciseSetRowFadingCell(
                            text = wearWeight(displayWeightText),
                            hideSetListRowText = hideSetListRowText,
                            style = itemStyle,
                            color = textColor,
                        )
                    }
                    Row(
                        modifier = Modifier.weight(1f),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(2.5.dp,Alignment.CenterHorizontally)
                    ) {
                        ExerciseSetRowFadingCell(
                            text = repCountFormatter().format(viewModel.exercisesById[setState.exerciseId], weightSetData.actualReps),
                            hideSetListRowText = hideSetListRowText,
                            style = itemStyle,
                            color = textColor,
                        )
                    }
                }

                is BodyWeightSetData -> {
                    val bodyWeightSetData = (setState.currentSetData as BodyWeightSetData)

                    val baseWeightText = if (bodyWeightSetData.additionalWeight != 0.0) {
                        equipment?.formatWeight(bodyWeightSetData.additionalWeight)
                            ?: formatWeight(bodyWeightSetData.additionalWeight)
                    } else {
                        bodyWeightAbbrev
                    }
                    val displayWeightText = when {
                        shouldHideCalibrationExecutionWeight -> tbdText
                        isCalibrationSet && setState.isCalibrationSet && equipment != null && bodyWeightSetData.additionalWeight != 0.0 -> baseWeightText
                        isPendingCalibration -> tbdText
                        else -> baseWeightText
                    }

                    Row(
                        modifier = Modifier.weight(SetValueColumnWeight),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(2.5.dp,Alignment.CenterHorizontally)
                    ) {
                        ExerciseSetRowFadingCell(
                            text = wearWeight(displayWeightText),
                            hideSetListRowText = hideSetListRowText,
                            style = itemStyle,
                            color = textColor,
                        )
                    }
                    Row(
                        modifier = Modifier.weight(1f),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(2.5.dp,Alignment.CenterHorizontally)
                    ) {
                        ExerciseSetRowFadingCell(
                            text = repCountFormatter().format(viewModel.exercisesById[setState.exerciseId], bodyWeightSetData.actualReps),
                            hideSetListRowText = hideSetListRowText,
                            style = itemStyle,
                            color = textColor,
                        )
                    }
                }

                is TimedDurationSetData -> {
                    val timedDurationSetData = (setState.currentSetData as TimedDurationSetData)

                    Row(
                        modifier = Modifier.weight(SetValueColumnWeight),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(2.5.dp,Alignment.CenterHorizontally)
                    ) {
                        ExerciseSetRowFadingCell(
                            text = AnnotatedString(FormatTime(timedDurationSetData.startTimer / 1000)),
                            hideSetListRowText = hideSetListRowText,
                            style = itemStyle,
                            color = textColor,
                        )
                    }
                }

                is EnduranceSetData -> {
                    val enduranceSetData = (setState.currentSetData as EnduranceSetData)

                    Row(
                        modifier = Modifier.weight(SetValueColumnWeight),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(2.5.dp,Alignment.CenterHorizontally)
                    ) {
                        ExerciseSetRowFadingCell(
                            text = AnnotatedString(FormatTime(enduranceSetData.startTimer / 1000)),
                            hideSetListRowText = hideSetListRowText,
                            style = itemStyle,
                            color = textColor,
                        )
                    }
                }

                else -> throw RuntimeException("Unsupported set type")
            }
        }
    }
}

@Composable
private fun SetTableCells(
    cells: ExercisesPageFittedRow,
    style: TextStyle,
    color: Color,
    modifier: Modifier = Modifier,
    setIdentifier: String? = null,
) {
    Box(modifier.fillMaxWidth().padding(horizontal = ExercisesPageSetRowHorizontalPadding)) {
        FastFittedFadingTextCell(
            fittedText = requireNotNull(cells.setText),
            color = color,
            style = style,
            modifier = if (setIdentifier.isNullOrBlank()) Modifier else Modifier.semantics {
                contentDescription = setIdentifier
            },
        )
        FastFittedFadingTextCell(requireNotNull(cells.valueText), color, style)
        cells.repsText?.let { FastFittedFadingTextCell(it, color, style) }
    }
}

@Composable
private fun CenteredLabelContent(
    text: String,
    modifier: Modifier = Modifier,
    fittedText: ExercisesPageFittedTextCell?,
    textColor: Color,
    hideSetListRowText: Boolean,
) {
    val itemStyle = MaterialTheme.typography.numeralSmall
    Box(
        modifier = modifier
            .fillMaxWidth()
            .padding(vertical = ExercisesPageSetRowVerticalPadding, horizontal = ExercisesPageSetRowHorizontalPadding),
        contentAlignment = Alignment.Center
    ) {
        if (!hideSetListRowText && fittedText != null) {
            FastFittedFadingTextCell(
                fittedText = fittedText,
                color = textColor,
                style = itemStyle,
            )
        } else if (!hideSetListRowText) {
            ScalableText(
                text = text,
                color = textColor,
                style = itemStyle,
            )
        }
    }
}

// Keep the same outline, type and progress treatment for every kind of workout step.
@Composable
private fun ExerciseRowFrame(
    progressState: ProgressState,
    rowIndex: Int,
    currentRowIndex: Int,
    modifier: Modifier = Modifier,
    rowHeight: Dp = ExercisesPageSetRowHeight,
    content: @Composable (Color) -> Unit,
) {
    val state = when {
        progressState != ProgressState.CURRENT -> progressState
        rowIndex < currentRowIndex -> ProgressState.PAST
        rowIndex > currentRowIndex -> ProgressState.FUTURE
        else -> ProgressState.CURRENT
    }
    val colors = MaterialTheme.colorScheme
    val textColor = when (state) {
        ProgressState.PAST -> colors.onBackground
        ProgressState.CURRENT -> colors.primary
        ProgressState.FUTURE -> colors.onBackground.copy(alpha = 0.68f)
    }
    val outline = if (state == ProgressState.FUTURE) colors.outline else textColor
    val shape = RoundedCornerShape(25)
    Box(
        modifier = modifier
            .fillMaxWidth()
            .height(rowHeight)
            .background(colors.background, shape)
            .border(BorderStroke(1.dp, outline), shape),
        contentAlignment = Alignment.Center,
    ) {
        content(textColor)
    }
}

@Composable
internal fun ExercisesRestRow(
    text: String,
    fittedText: ExercisesPageFittedTextCell?,
    progressState: ProgressState,
    rowIndex: Int,
    currentRowIndex: Int,
    modifier: Modifier = Modifier,
    hideSetListRowText: Boolean = false,
) {
    ExerciseRowFrame(progressState, rowIndex, currentRowIndex, modifier) { accent ->
        CenteredLabelContent(
            text = text,
            fittedText = fittedText,
            textColor = accent,
            hideSetListRowText = hideSetListRowText,
        )
    }
}

private val ExercisesPageSetRowHeight = 25.dp

internal fun exerciseRowHeight(compact: Boolean) = if (compact) 23.dp else ExercisesPageSetRowHeight
internal fun exerciseRowInset(compact: Boolean) = if (compact) 16.dp else 20.dp

@Composable
internal fun exerciseRowLabels() = ExercisesPageRowLabels(
    repCount = repCountFormatter(),
    tbd = stringResource(R.string.components_value_tbd),
    bodyWeightAbbrev = stringResource(R.string.set_body_weight_abbrev),
    calibrationWarmupLabel = stringResource(R.string.components_calibration_warmup_label),
    pendingCalibrationLoad = stringResource(R.string.components_calibration_pending_load),
    selectLoad = stringResource(R.string.components_row_select_load),
    setRir = stringResource(R.string.components_row_set_rir),
)
private val ExercisesPageSetRowHorizontalPadding = 5.dp
private val ExercisesPageSetRowVerticalPadding = 2.5.dp

@Immutable
internal data class ExercisesPageFittedTextCell(
    val text: AnnotatedString,
    val fontSize: TextUnit,
    val inkWidth: Dp,
    val containerWidth: Dp,
    val containerHeight: Dp,
    val overflows: Boolean,
    val start: Dp = 0.dp,
)

@Immutable
internal data class ExercisesPageFittedRow(
    val key: String,
    val setText: ExercisesPageFittedTextCell? = null,
    val valueText: ExercisesPageFittedTextCell? = null,
    val repsText: ExercisesPageFittedTextCell? = null,
    val centeredText: ExercisesPageFittedTextCell? = null,
)

@Immutable
internal data class ExercisesPageFittedRows(
    val rowHeight: Dp,
    val preparedRows: ExercisesPagePreparedRows,
    val rowsByKey: Map<String, ExercisesPageFittedRow>,
)

/** Keep the five most recently used tables for this pager, not their UI or scroll state. */
internal class ExerciseTableCache(
    private val style: TextStyle,
    private val measurer: TextMeasurer,
    private val density: Density,
    private val restFormat: String,
) {
    private val tables = object : LinkedHashMap<UUID, ExerciseTable>(5, 0.75f, true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<UUID, ExerciseTable>) = size > 5
    }

    fun table(id: UUID): ExerciseTable = tables.getOrPut(id) {
        ExerciseTable { rows, width, height ->
            buildExercisesPageFittedRows(rows, width, height, style, measurer, density, restFormat)
        }
    }
}

// WorkoutState is mutable. A reference or set ID alone misses edits, and comparing entire
// states can traverse rest.nextState. Snapshot just the mutable inputs used for display.
private class TableRowSource(private val state: WorkoutState) {
    private val set = when (state) {
        is WorkoutState.Set -> state.set
        is WorkoutState.Rest -> state.set
        else -> null
    }
    private val side = (state as? WorkoutState.Set)?.intraSetCounter
    // A running timer must not invalidate the table on every tick.
    private fun WorkoutState.Set.displayData() = when (val data = currentSetData) {
        is TimedDurationSetData -> data.displayDurationSeconds()
        is EnduranceSetData -> data.displayDurationSeconds()
        else -> data
    }

    private val data = (state as? WorkoutState.Set)?.displayData()

    fun matches(other: WorkoutState): Boolean = state === other && when (other) {
        is WorkoutState.Set -> set == other.set && side == other.intraSetCounter && data == other.displayData()
        is WorkoutState.Rest -> set == other.set
        else -> true
    }
}

internal class ExerciseTable(
    private val measure: (ExercisesPagePreparedRows, Dp, Dp) -> ExercisesPageFittedRows,
) {
    private var sources = emptyList<TableRowSource>()
    private var target = 0
    private var prepared: ExercisesPagePreparedRows? = null
    private var fitted: ExercisesPageFittedRows? = null
    private var fittedWidth = Dp.Unspecified

    fun prepare(
        rows: List<ExerciseSetDisplayRow>,
        targetIndex: Int,
        build: () -> ExercisesPagePreparedRows,
    ): ExercisesPagePreparedRows {
        val previous = prepared
        if (previous != null && targetIndex == target && sources.size == rows.size &&
            rows.indices.all { sources[it].matches(rows[it].workoutState()) }
        ) return previous

        val result = build()
        sources = rows.map { TableRowSource(it.workoutState()) }
        target = targetIndex
        prepared = result
        fitted = null
        return result
    }

    fun fit(
        rows: ExercisesPagePreparedRows,
        width: Dp,
        height: Dp,
    ): ExercisesPageFittedRows {
        val previous = fitted
        if (previous != null && previous.preparedRows === rows &&
            fittedWidth == width && previous.rowHeight == height
        ) return previous
        val result = measure(rows, width, height)
        fittedWidth = width
        fitted = result
        return result
    }
}

private data class SetColumn(val start: Int, val width: Int)
private data class SetColumns(val set: SetColumn, val value: SetColumn, val reps: SetColumn? = null)

/** Start at the fixed 1:2:1 header centers. Borrow unused space before reducing type. */
private fun setColumns(inner: Int, gap: Int, set: Int, value: Int, reps: Int): SetColumns {
    val available = inner - 2 * gap
    val total = set + value + reps
    fun allocate(width: Int) = if (total <= available) width else width * available / total
    val left = allocate(set)
    val right = allocate(reps)
    val middle = if (total <= available) value else available - left - right
    val slack = available - left - middle - right
    val headerInset = inner / 8
    val start = (headerInset - left / 2).coerceIn(0, slack)
    val end = (headerInset - right / 2).coerceIn(0, slack - start)
    val rightStart = inner - end - right
    val middleStart = ((inner - middle) / 2).coerceIn(start + left + gap, rightStart - gap - middle)
    return SetColumns(SetColumn(start, left), SetColumn(middleStart, middle), SetColumn(rightStart, right))
}

internal fun buildExercisesPageFittedRows(
    preparedRows: ExercisesPagePreparedRows,
    rowMaxWidth: Dp,
    rowMaxHeight: Dp,
    style: TextStyle,
    textMeasurer: TextMeasurer,
    density: Density,
    restRowFormat: String,
): ExercisesPageFittedRows = with(density) {
    // Match Compose's per-edge pixel rounding. Fit once for the whole page, not just visible rows.
    val innerWidth = (rowMaxWidth.roundToPx() - 2 * ExercisesPageSetRowHorizontalPadding.roundToPx()).coerceAtLeast(3)
    val height = rowMaxHeight.roundToPx() - 2 * ExercisesPageSetRowVerticalPadding.roundToPx()
    val body = SetCellFitter(textMeasurer, density, style, height, 11.dp)
    val sets = preparedRows.rowModels.filter { it.contentType == ExercisesPageRowContentType.Set }
    fun needed(value: (ExercisesPageRowModel) -> AnnotatedString?) =
        sets.maxOfOrNull { value(it)?.let(body::width) ?: 0 } ?: 0

    val columns = if (preparedRows.headerType == ExerciseSetsHeaderType.TIME) {
        // Match the SET / TIME weights used by the header and the upcoming set on Rest.
        val split = (innerWidth / (1f + SetValueColumnWeight)).roundToInt()
        SetColumns(SetColumn(0, split), SetColumn(split, innerWidth - split))
    } else {
        setColumns(
            inner = innerWidth,
            gap = minOf(3.dp.roundToPx(), (innerWidth - 3) / 2),
            set = needed { it.setText?.let(::AnnotatedString) },
            value = needed { preparedRows.formattedValue(it) },
            reps = needed { it.repsText },
        )
    }
    fun cell(text: AnnotatedString, column: SetColumn) =
        body.fit(text, column.width).copy(start = column.start.toDp())

    val calibration = SetCellFitter(textMeasurer, density, style, minOf(height, 16.dp.roundToPx()), 11.dp)
    val rows = preparedRows.rowModels.associate { model ->
        val fitted = if (model.contentType == ExercisesPageRowContentType.Set) {
            ExercisesPageFittedRow(
                key = model.key,
                setText = cell(AnnotatedString(model.setText.orEmpty()), columns.set),
                valueText = cell(preparedRows.formattedValue(model), columns.value),
                repsText = model.repsText?.let { cell(it, requireNotNull(columns.reps)) },
            )
        } else {
            val fitter = if (model.contentType == ExercisesPageRowContentType.Rest) body else calibration
            ExercisesPageFittedRow(
                key = model.key,
                centeredText = fitter.fit(AnnotatedString(buildCenteredRowText(model, restRowFormat)), innerWidth),
            )
        }
        model.key to fitted
    }
    ExercisesPageFittedRows(
        rowHeight = rowMaxHeight,
        preparedRows = preparedRows,
        rowsByKey = rows,
    )
}

private fun buildCenteredRowText(
    rowModel: ExercisesPageRowModel,
    restRowFormat: String,
): String {
    val restSeconds = rowModel.restSeconds
    return if (rowModel.contentType == ExercisesPageRowContentType.Rest && restSeconds != null) {
        formatWorkoutRestRowLabel(restSeconds, restRowFormat)
    } else {
        rowModel.centeredText.orEmpty()
    }
}

/** Measure the final line box as well as its width: a minimum sp size can exceed a short row. */
private class SetCellFitter(
    private val measurer: TextMeasurer,
    private val density: Density,
    style: TextStyle,
    private val heightPx: Int,
    private val minSize: Dp,
) {
    private val base = pageExercisesBaseTextStyle(style)
    private val natural = mutableMapOf<AnnotatedString, Int>()
    private val fitted = mutableMapOf<Pair<AnnotatedString, Int>, ExercisesPageFittedTextCell>()

    private fun measure(text: AnnotatedString, size: TextUnit) = measurer.measure(
        text = text,
        style = base.copy(fontSize = size, lineHeight = size),
        maxLines = 1,
        softWrap = false,
    ).size

    // A common height fit keeps digits the same size across rows, including /side labels.
    private val preferredSize by lazy {
        var size = base.fontSize
        repeat(5) {
            val height = measure(AnnotatedString("012/"), size).height
            if (height <= heightPx) return@lazy size
            size *= (heightPx - 0.5f) / height
        }
        size
    }

    fun width(text: AnnotatedString): Int = natural.getOrPut(text) { measure(text, preferredSize).width }

    fun fit(text: AnnotatedString, widthPx: Int): ExercisesPageFittedTextCell = fitted.getOrPut(text to widthPx) {
        var size = preferredSize
        var width = width(text)
        val floor = minOf(with(density) { minSize.toSp().value }, size.value)
        // Recheck the rounded layout rather than assuming font scaling is linear.
        while (width > widthPx && size.value > floor) {
            size = maxOf(floor, size.value * (widthPx - 0.5f) / width).sp
            width = measure(text, size).width
        }
        with(density) {
            ExercisesPageFittedTextCell(
                text = text,
                fontSize = size,
                inkWidth = width.toDp(),
                containerWidth = widthPx.toDp(),
                containerHeight = heightPx.toDp(),
                overflows = width > widthPx,
            )
        }
    }
}

private fun pageExercisesBaseTextStyle(style: TextStyle): TextStyle {
    return style.copy(
        platformStyle = PlatformTextStyle(includeFontPadding = false),
        lineHeightStyle = LineHeightStyle(
            alignment = LineHeightStyle.Alignment.Center,
            trim = LineHeightStyle.Trim.Both
        )
    )
}

@Composable
private fun FastFittedFadingTextCell(
    fittedText: ExercisesPageFittedTextCell,
    color: Color,
    style: TextStyle,
    modifier: Modifier = Modifier,
) {
    val baseStyle = remember(style) { pageExercisesBaseTextStyle(style) }
    val marquee = if (fittedText.overflows) {
        Modifier.trackableMarquee(
            state = rememberTrackableMarqueeState(),
            iterations = Int.MAX_VALUE,
            edgeFadeWidth = DefaultMarqueeFadeWidth,
            edgeFadeColor = MaterialTheme.colorScheme.background,
        )
    } else Modifier

    Box(
        modifier = modifier
            .offset(x = fittedText.start)
            .width(fittedText.containerWidth)
            .height(fittedText.containerHeight)
            .clipToBounds(),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = fittedText.text,
            style = baseStyle.copy(fontSize = fittedText.fontSize, lineHeight = fittedText.fontSize),
            color = color,
            maxLines = 1,
            textAlign = TextAlign.Center,
            softWrap = false,
            overflow = TextOverflow.Clip,
            modifier = marquee.width(fittedText.inkWidth).wrapContentHeight(unbounded = true),
        )
    }
}

internal enum class ExercisesPageRowContentType {
    Set,
    Rest,
    CalibrationLoad,
    CalibrationWarmup,
    CalibrationRir
}

@Immutable
internal data class ExercisesPagePreparedRows(
    val rowModels: List<ExercisesPageRowModel>,
    val setIndex: Int,
    val showHeader: Boolean = true,
) {
    val headerType: ExerciseSetsHeaderType = run {
        var hasReps = false
        var hasTime = false
        for (row in rowModels) {
            if (row.contentType != ExercisesPageRowContentType.Set) continue
            if (row.repsText == null) hasTime = true else hasReps = true
            if (hasReps && hasTime) return@run ExerciseSetsHeaderType.MIXED
        }
        if (hasReps) ExerciseSetsHeaderType.WEIGHT else ExerciseSetsHeaderType.TIME
    }

    fun formattedValue(row: ExercisesPageRowModel): AnnotatedString {
        val text = row.valueText.orEmpty()
        return if (row.repsText != null && (!showHeader || headerType == ExerciseSetsHeaderType.MIXED)) {
            wearWeight(text)
        } else {
            AnnotatedString(text)
        }
    }
}

@Immutable
internal data class ExercisesPageRowModel(
    val rowIndex: Int,
    val key: String,
    val contentType: ExercisesPageRowContentType,
    val setIdentifier: String? = null,
    val semanticsLabel: String? = null,
    val setText: String? = null,
    val valueText: String? = null,
    val repsText: AnnotatedString? = null,
    val centeredText: String? = null,
    val restSeconds: Int? = null,
    val editableSet: SetHistory? = null,
    val liveSet: WorkoutState.Set? = null,
)

/** Localized labels used by the set-row builders, which are not composable. */
internal data class ExercisesPageRowLabels(
    val repCount: RepCountFormatter,
    val tbd: String,
    val bodyWeightAbbrev: String,
    val calibrationWarmupLabel: String,
    val pendingCalibrationLoad: String,
    val selectLoad: String,
    val setRir: String,
)

internal data class ExercisesPageSetRowTexts(
    val valueText: String,
    val repsText: AnnotatedString?,
)

internal fun buildExercisesPagePreparedRows(
    table: ExerciseTable,
    viewModel: AppViewModel,
    exercise: Exercise,
    currentSet: com.gabstra.myworkoutassistant.shared.sets.Set,
    stateToMatch: WorkoutState?,
    labels: ExercisesPageRowLabels,
): ExercisesPagePreparedRows {
    val supersetId = viewModel.supersetIdByExerciseId[exercise.id]
    val displayRows = if (supersetId != null) {
        buildSupersetSetDisplayRows(viewModel = viewModel, supersetId = supersetId)
    } else {
        buildExerciseSetDisplayRows(viewModel = viewModel, exerciseId = exercise.id)
    }
    val setIndex = stateToMatch?.let {
        findDisplayRowIndex(
            displayRows = displayRows,
            stateToMatch = it,
            fallbackSetId = currentSet.id
        )
    } ?: 0
    return table.prepare(displayRows, setIndex) {
        prepareDisplayRows(viewModel, displayRows, setIndex, labels)
    }
}

private fun prepareDisplayRows(
    viewModel: AppViewModel,
    displayRows: List<ExerciseSetDisplayRow>,
    setIndex: Int,
    labels: ExercisesPageRowLabels,
): ExercisesPagePreparedRows {
    val hasUnconfirmedLoadByExerciseId = buildHasUnconfirmedLoadByExerciseId(viewModel, displayRows)
    val displayRowSlots = expandCalibrationWarmupPlaceholderSlots(displayRows)
    val expandedSetIndex = displayRowSlots.indexOfFirst { slot ->
        slot.sourceRowIndex == setIndex && !slot.isWarmupPlaceholder
    }.coerceAtLeast(0)
    val rowModels = displayRowSlots.mapIndexed { expandedRowIndex, slot ->
        if (slot.isWarmupPlaceholder) {
            val loadSelectionRow = slot.displayRow as ExerciseSetDisplayRow.CalibrationLoadSelectRow
            buildCalibrationWarmupPlaceholderRowModel(
                viewModel = viewModel,
                loadSelectionState = loadSelectionRow.state,
                rowIndex = expandedRowIndex,
                labels = labels,
            )
        } else {
            val displayRow = slot.displayRow
            buildExercisesPageRowModel(
                viewModel = viewModel,
                displayRow = displayRow,
                rowIndex = expandedRowIndex,
                hasUnconfirmedLoadSelectionForExercise = (displayRow as? ExerciseSetDisplayRow.SetRow)
                    ?.state
                    ?.exerciseId
                    ?.let { hasUnconfirmedLoadByExerciseId[it] }
                    ?: false,
                labels = labels,
            )
        }
    }

    return ExercisesPagePreparedRows(
        rowModels = rowModels,
        setIndex = expandedSetIndex
    )
}

internal data class CalibrationWarmupDisplayRowSlot(
    val displayRow: ExerciseSetDisplayRow,
    val sourceRowIndex: Int,
    val isWarmupPlaceholder: Boolean,
)

internal fun expandCalibrationWarmupPlaceholderSlots(
    displayRows: List<ExerciseSetDisplayRow>,
): List<CalibrationWarmupDisplayRowSlot> = buildList {
    displayRows.forEachIndexed { rowIndex, displayRow ->
        add(
            CalibrationWarmupDisplayRowSlot(
                displayRow = displayRow,
                sourceRowIndex = rowIndex,
                isWarmupPlaceholder = false,
            )
        )
        if (displayRow is ExerciseSetDisplayRow.CalibrationLoadSelectRow) {
            add(
                CalibrationWarmupDisplayRowSlot(
                    displayRow = displayRow,
                    sourceRowIndex = rowIndex,
                    isWarmupPlaceholder = true,
                )
            )
        }
    }
}

private fun buildCalibrationWarmupPlaceholderRowModel(
    viewModel: AppViewModel,
    loadSelectionState: WorkoutState.CalibrationLoadSelection,
    rowIndex: Int,
    labels: ExercisesPageRowLabels,
): ExercisesPageRowModel {
    val supersetPrefix = resolveSupersetExercisePrefix(
        viewModel = viewModel,
        exerciseId = loadSelectionState.exerciseId,
    )
    val setIdentifier = buildCalibrationWarmupPlaceholderSetIdentifier(
        supersetPrefix = supersetPrefix,
        warmupLabel = labels.calibrationWarmupLabel,
    )
    return ExercisesPageRowModel(
        rowIndex = rowIndex,
        key = "calibration-warmup-placeholder-${loadSelectionState.exerciseId}-${loadSelectionState.calibrationSet.id}",
        contentType = ExercisesPageRowContentType.CalibrationWarmup,
        semanticsLabel = "$setIdentifier, ${labels.pendingCalibrationLoad}",
        centeredText = setIdentifier,
    )
}

internal fun buildCalibrationWarmupPlaceholderSetIdentifier(
    supersetPrefix: String?,
    warmupLabel: String = "W?",
): String = buildSupersetAwareRowLabel(
    supersetPrefix = supersetPrefix,
    label = warmupLabel,
)

private fun buildHasUnconfirmedLoadByExerciseId(
    viewModel: AppViewModel,
    displayRows: List<ExerciseSetDisplayRow>,
): Map<UUID, Boolean> {
    val exerciseIdsForLoadFlag = displayRows.mapNotNull { row ->
        (row as? ExerciseSetDisplayRow.SetRow)?.state?.exerciseId
    }.toSet()
    return if (exerciseIdsForLoadFlag.isEmpty()) {
        emptyMap()
    } else {
        exerciseIdsForLoadFlag.associateWith { exerciseId ->
            CalibrationHelper.hasUnconfirmedLoadSelectionForExercise(
                allWorkoutStates = viewModel.allWorkoutStates,
                exerciseId = exerciseId
            )
        }
    }
}

private fun buildExercisesPageRowModel(
    viewModel: AppViewModel,
    displayRow: ExerciseSetDisplayRow,
    rowIndex: Int,
    hasUnconfirmedLoadSelectionForExercise: Boolean,
    labels: ExercisesPageRowLabels,
): ExercisesPageRowModel {
    return when (displayRow) {
        is ExerciseSetDisplayRow.SetRow -> {
            val setState = displayRow.state
            val setIdentifier = buildSetIdentifier(
                viewModel = viewModel,
                exerciseId = setState.exerciseId,
                setState = setState
            )
            val sideBadge = displayRow.sideBadge
            val rowSetContentDescription = when {
                !setIdentifier.isNullOrBlank() && !sideBadge.isNullOrBlank() -> "$setIdentifier$sideBadge"
                !setIdentifier.isNullOrBlank() -> setIdentifier
                !sideBadge.isNullOrBlank() -> sideBadge
                else -> null
            }
            val rowTexts = buildExercisesPageSetRowTexts(
                viewModel = viewModel,
                setState = setState,
                hasUnconfirmedLoadSelectionForExercise = hasUnconfirmedLoadSelectionForExercise,
                labels = labels,
            )

            ExercisesPageRowModel(
                rowIndex = rowIndex,
                key = buildExercisesPageRowKey(displayRow, rowIndex),
                contentType = ExercisesPageRowContentType.Set,
                setIdentifier = setIdentifier,
                semanticsLabel = rowSetContentDescription,
                setText = rowSetContentDescription.orEmpty(),
                liveSet = setState,
                valueText = rowTexts.valueText,
                repsText = rowTexts.repsText,
            )
        }

        is ExerciseSetDisplayRow.RestRow -> ExercisesPageRowModel(
            rowIndex = rowIndex,
            key = buildExercisesPageRowKey(displayRow, rowIndex),
            contentType = ExercisesPageRowContentType.Rest,
            restSeconds = (displayRow.state.set as? RestSet)?.timeInSeconds,
        )

        is ExerciseSetDisplayRow.CalibrationLoadSelectRow -> ExercisesPageRowModel(
            rowIndex = rowIndex,
            key = buildExercisesPageRowKey(displayRow, rowIndex),
            contentType = ExercisesPageRowContentType.CalibrationLoad,
            centeredText = buildSupersetAwareRowLabel(
                supersetPrefix = resolveSupersetExercisePrefix(
                    viewModel = viewModel,
                    exerciseId = displayRow.state.exerciseId
                ),
                label = labels.selectLoad
            )
        )

        is ExerciseSetDisplayRow.CalibrationRIRRow -> ExercisesPageRowModel(
            rowIndex = rowIndex,
            key = buildExercisesPageRowKey(displayRow, rowIndex),
            contentType = ExercisesPageRowContentType.CalibrationRir,
            centeredText = buildSupersetAwareRowLabel(
                supersetPrefix = resolveSupersetExercisePrefix(
                    viewModel = viewModel,
                    exerciseId = displayRow.state.exerciseId
                ),
                label = labels.setRir
            )
        )
    }
}

internal fun buildExercisesPageSetRowTexts(
    viewModel: AppViewModel,
    setState: WorkoutState.Set,
    hasUnconfirmedLoadSelectionForExercise: Boolean,
    labels: ExercisesPageRowLabels,
): ExercisesPageSetRowTexts {
    val equipment = setState.equipmentId?.let { viewModel.getEquipmentById(it) }
    val isCalibrationSet = CalibrationHelper.isCalibrationSetBySubCategory(setState.set)
    val isPendingCalibration = CalibrationHelper.shouldShowPendingCalibrationForWorkSet(
        setState = setState,
        hasUnconfirmedLoadSelectionForExercise
    )
    val shouldHideCalibrationExecutionWeight = CalibrationHelper.shouldHideCalibrationExecutionWeight(
        setState = setState,
        hasUnconfirmedLoadSelectionForExercise = hasUnconfirmedLoadSelectionForExercise
    )

    return when (val currentSetData = setState.currentSetData) {
        is WeightSetData -> {
            val weightText = equipment?.formatWeight(currentSetData.actualWeight)
                ?: formatWeight(currentSetData.actualWeight)
            val displayWeightText = when {
                shouldHideCalibrationExecutionWeight -> labels.tbd
                isCalibrationSet && setState.isCalibrationSet -> weightText
                isPendingCalibration -> labels.tbd
                else -> weightText
            }
            ExercisesPageSetRowTexts(
                valueText = displayWeightText,
                repsText = labels.repCount.format(viewModel.exercisesById[setState.exerciseId], currentSetData.actualReps),
            )
        }

        is BodyWeightSetData -> {
            val baseWeightText = if (currentSetData.additionalWeight != 0.0) {
                equipment?.formatWeight(currentSetData.additionalWeight)
                    ?: formatWeight(currentSetData.additionalWeight)
            } else {
                labels.bodyWeightAbbrev
            }
            val displayWeightText = when {
                shouldHideCalibrationExecutionWeight -> labels.tbd
                isCalibrationSet && setState.isCalibrationSet && equipment != null && currentSetData.additionalWeight != 0.0 -> baseWeightText
                isPendingCalibration -> labels.tbd
                else -> baseWeightText
            }
            ExercisesPageSetRowTexts(
                valueText = displayWeightText,
                repsText = labels.repCount.format(viewModel.exercisesById[setState.exerciseId], currentSetData.actualReps),
            )
        }

        is TimedDurationSetData -> ExercisesPageSetRowTexts(
            valueText = FormatTime(currentSetData.displayDurationSeconds()),
            repsText = null,
        )

        is EnduranceSetData -> ExercisesPageSetRowTexts(
            valueText = FormatTime(currentSetData.displayDurationSeconds()),
            repsText = null,
        )

        else -> throw RuntimeException("Unsupported set type")
    }
}

private fun buildExercisesPageRowKey(row: ExerciseSetDisplayRow, rowIndex: Int): String {
    return buildString {
        append(row::class.simpleName ?: "row")
        append(":")
        append(row.setLikeIdOrNull()?.toString() ?: "no-set")
        append(":")
        append(rowIndex)
    }
}

@Composable
internal fun MeasuredSetTableRow(
    rowModel: ExercisesPageRowModel,
    fittedRows: ExercisesPageFittedRows,
    progressState: ProgressState,
    hideSetListRowText: Boolean = false,
) {
    val fittedRow = fittedRows.rowsByKey.getValue(rowModel.key)
    ExerciseRowFrame(
        progressState = progressState,
        rowIndex = rowModel.rowIndex,
        currentRowIndex = fittedRows.preparedRows.setIndex,
        rowHeight = fittedRows.rowHeight,
    ) { textColor ->
        if (rowModel.contentType == ExercisesPageRowContentType.Set) {
            if (!hideSetListRowText) {
                SetTableCells(
                    cells = fittedRow,
                    style = MaterialTheme.typography.numeralSmall,
                    color = textColor,
                    setIdentifier = rowModel.setIdentifier,
                    modifier = rowModel.semanticsLabel?.let { label ->
                        Modifier.semantics { contentDescription = label }
                    } ?: Modifier,
                )
            }
        } else {
            CenteredLabelContent(
                modifier = rowModel.semanticsLabel?.let { label ->
                    Modifier.semantics(mergeDescendants = true) { contentDescription = label }
                } ?: Modifier,
                text = buildCenteredRowText(
                    rowModel = rowModel,
                    restRowFormat = stringResource(R.string.components_rest_row),
                ),
                fittedText = fittedRow.centeredText,
                textColor = textColor,
                hideSetListRowText = hideSetListRowText,
            )
        }
    }
}

internal fun TransformingLazyColumnScope.ExerciseSetsViewer(
    transformationSpec: TransformationSpec,
    onEdit: ((SetHistory) -> Unit)?,
    recordedSet: ((WorkoutState.Set) -> SetHistory?)? = null,
    progressState: ProgressState = ProgressState.CURRENT,
    fittedRows: ExercisesPageFittedRows,
    hideSetListRowText: Boolean = false,
) {
    val rows = fittedRows.preparedRows

    items(
        items = rows.rowModels,
        key = { rowModel -> rowModel.key },
        contentType = { rowModel -> rowModel.contentType }
    ) { rowModel ->
        val rowModifier = Modifier
            .fillMaxWidth()
            .transformedHeight(this, transformationSpec)
            .graphicsLayer { with(transformationSpec) { applyContainerTransformation(scrollProgress) } }

        val editableSet = rowModel.editableSet ?: rowModel.liveSet?.let { recordedSet?.invoke(it) }
        Box(
            modifier = if (editableSet != null && onEdit != null) {
                rowModifier.testTag("completedSetRow").combinedClickable(
                    onLongClickLabel = stringResource(R.string.completed_set_editor_title),
                    onLongClick = { onEdit(editableSet) },
                    onClick = {}
                )
            } else rowModifier,
            contentAlignment = Alignment.Center
        ) {
            MeasuredSetTableRow(rowModel, fittedRows, progressState, hideSetListRowText)
        }
    }
}
