package com.gabstra.myworkoutassistant.composables.workout.pages

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.wrapContentHeight
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.preview.WearPreviewDevices
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.wear.compose.foundation.lazy.TransformingLazyColumn
import androidx.wear.compose.foundation.lazy.TransformingLazyColumnScope
import androidx.wear.compose.foundation.lazy.TransformingLazyColumnState
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.ScreenScaffold
import androidx.wear.compose.material3.ScrollIndicator
import androidx.wear.compose.material3.ScrollIndicatorDefaults
import androidx.wear.compose.material3.Text
import androidx.wear.compose.material3.lazy.ResponsiveTransformationSpec
import androidx.wear.compose.material3.lazy.TransformationVariableSpec
import androidx.wear.compose.material3.lazy.rememberTransformationSpec
import androidx.wear.compose.material3.lazy.transformedHeight
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.ExerciseNameText
import com.gabstra.myworkoutassistant.composables.ExerciseSetsViewer
import com.gabstra.myworkoutassistant.composables.ExerciseSetsTableHeader
import com.gabstra.myworkoutassistant.composables.ExerciseSetsHeaderType
import com.gabstra.myworkoutassistant.composables.ExercisesPageRowContentType
import com.gabstra.myworkoutassistant.composables.ExercisesPageRowLabels
import com.gabstra.myworkoutassistant.composables.FadingText
import com.gabstra.myworkoutassistant.composables.PreviousNextNavigationHeader
import com.gabstra.myworkoutassistant.composables.ScalableFadingText
import com.gabstra.myworkoutassistant.composables.ProgressState
import com.gabstra.myworkoutassistant.composables.ExercisesRestRow
import com.gabstra.myworkoutassistant.composables.RestSetsTableHeader
import com.gabstra.myworkoutassistant.composables.WorkoutPagerPageSafeAreaPadding
import com.gabstra.myworkoutassistant.composables.WorkoutStepIndicatorText
import com.gabstra.myworkoutassistant.composables.buildExercisesPagePreparedRows
import com.gabstra.myworkoutassistant.composables.rememberExercisesPageFittedRows
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.FormatTime
import com.gabstra.myworkoutassistant.data.HapticsHelper
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.screens.setCurrentWorkoutState
import com.gabstra.myworkoutassistant.screens.setFieldValue
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.MediumDarkGray
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.workout.display.buildExerciseSetDisplayRows
import com.gabstra.myworkoutassistant.shared.workout.display.ExerciseSetDisplayRow
import com.gabstra.myworkoutassistant.shared.workout.display.resolveSupersetExercisePrefix
import com.gabstra.myworkoutassistant.shared.workout.state.ExerciseChildItem
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateContainer
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateMachine
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateSequenceItem
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import java.util.UUID
import kotlin.math.asin
import kotlin.math.cos
import kotlin.math.sin
import kotlin.math.sqrt

private fun resolveExerciseOrSupersetId(viewModel: AppViewModel, exerciseId: UUID): UUID =
    viewModel.supersetIdByExerciseId[exerciseId] ?: exerciseId

internal fun resolveExercisesPageFirstSetListItemIndex(hasSupersetMemberNamesItem: Boolean): Int =
    1 + if (hasSupersetMemberNamesItem) 1 else 0

internal fun resolveExercisesPageScrollTargetIndex(
    firstSetListItemIndex: Int,
    selectedSetIndex: Int,
    hasSupersetMemberNamesItem: Boolean,
): Int = if (hasSupersetMemberNamesItem && selectedSetIndex == 0) {
    firstSetListItemIndex - 1
} else {
    firstSetListItemIndex + selectedSetIndex
}

private fun getRepresentativeExercise(viewModel: AppViewModel, exerciseOrSupersetId: UUID): Exercise {
    val supersetExercises = viewModel.exercisesBySupersetId[exerciseOrSupersetId]
    return if (supersetExercises != null) {
        supersetExercises.first()
    } else {
        viewModel.exercisesById[exerciseOrSupersetId]!!
    }
}

internal sealed class ExercisesPageItem {
    abstract val representativeExercise: Exercise

    data class ExercisePage(
        val exercise: Exercise,
    ) : ExercisesPageItem() {
        override val representativeExercise: Exercise = exercise
    }

    data class SupersetPage(
        val supersetId: UUID,
        val exercises: List<Exercise>,
    ) : ExercisesPageItem() {
        override val representativeExercise: Exercise = exercises.first()
    }

    data class RestPage(
        val restState: WorkoutState.Rest,
        val previousDisplayName: AnnotatedString,
        val nextDisplayName: AnnotatedString,
        override val representativeExercise: Exercise,
    ) : ExercisesPageItem()
}

private data class ExercisesPageStateMatchKey(
    val type: String,
    val exerciseId: UUID?,
    val setLikeId: UUID?,
    val order: UInt?,
)

private fun buildExercisesPageStateMatchKey(state: WorkoutState?): ExercisesPageStateMatchKey? = when (state) {
    is WorkoutState.Set -> ExercisesPageStateMatchKey(
        type = "set",
        exerciseId = state.exerciseId,
        setLikeId = state.set.id,
        order = state.setIndex
    )
    is WorkoutState.Rest -> ExercisesPageStateMatchKey(
        type = "rest",
        exerciseId = state.exerciseId,
        setLikeId = state.set.id,
        order = state.order
    )
    is WorkoutState.CalibrationLoadSelection -> ExercisesPageStateMatchKey(
        type = "calibration_load",
        exerciseId = state.exerciseId,
        setLikeId = state.calibrationSet.id,
        order = state.setIndex
    )
    is WorkoutState.CalibrationRIRSelection -> ExercisesPageStateMatchKey(
        type = "calibration_rir",
        exerciseId = state.exerciseId,
        setLikeId = state.calibrationSet.id,
        order = state.setIndex
    )
    is WorkoutState.AutoRegulationRIRSelection -> ExercisesPageStateMatchKey(
        type = "auto_regulation_rir",
        exerciseId = state.exerciseId,
        setLikeId = state.workSet.id,
        order = state.setIndex
    )
    else -> null
}

internal fun resolveExercisesPageActiveState(
    workoutState: WorkoutState?,
    fallbackSetState: WorkoutState.Set? = null,
): WorkoutState? {
    if (workoutState !is WorkoutState.Rest || workoutState.exerciseId == null) return workoutState

    return when (val nextExecutableState = workoutState.nextState ?: fallbackSetState) {
        is WorkoutState.Set -> nextExecutableState
        is WorkoutState.CalibrationLoadSelection -> nextExecutableState
        is WorkoutState.CalibrationRIRSelection -> nextExecutableState
        is WorkoutState.AutoRegulationRIRSelection -> nextExecutableState
        else -> workoutState
    }
}

private fun resolveRestPageRepresentativeExercise(
    viewModel: AppViewModel,
    restState: WorkoutState.Rest,
): Exercise? {
    val nextExerciseId = when (val nextState = restState.nextState ?: return null) {
        is WorkoutState.Set -> nextState.exerciseId
        is WorkoutState.CalibrationLoadSelection -> nextState.exerciseId
        is WorkoutState.CalibrationRIRSelection -> nextState.exerciseId
        is WorkoutState.AutoRegulationRIRSelection -> nextState.exerciseId
        else -> null
    } ?: return null
    return viewModel.exercisesById[nextExerciseId]
}

private fun resolveSequenceItemRepresentativeExercise(
    viewModel: AppViewModel,
    item: WorkoutStateSequenceItem,
): Exercise? {
    return when (item) {
        is WorkoutStateSequenceItem.Container -> {
            when (val container = item.container) {
                is WorkoutStateContainer.ExerciseState -> viewModel.exercisesById[container.exerciseId]
                is WorkoutStateContainer.SupersetState ->
                    viewModel.exercisesBySupersetId[container.supersetId]?.firstOrNull()
            }
        }
        is WorkoutStateSequenceItem.RestBetweenExercises -> resolveRestPageRepresentativeExercise(viewModel, item.rest)
    }
}

private fun resolveSequenceItemDisplayName(
    viewModel: AppViewModel,
    item: WorkoutStateSequenceItem,
): AnnotatedString? {
    return when (item) {
        is WorkoutStateSequenceItem.Container -> {
            when (val container = item.container) {
                is WorkoutStateContainer.ExerciseState ->
                    viewModel.exercisesById[container.exerciseId]?.let { AnnotatedString(it.name) }
                is WorkoutStateContainer.SupersetState ->
                    viewModel.exercisesBySupersetId[container.supersetId]
                        ?.takeIf { it.isNotEmpty() }
                        ?.let(::buildSupersetDisplayName)
            }
        }
        is WorkoutStateSequenceItem.RestBetweenExercises -> null
    }
}

internal fun buildExercisesPageItems(viewModel: AppViewModel): List<ExercisesPageItem> {
    val sequenceItems = viewModel.getWorkoutSequenceItems()
    return sequenceItems.mapIndexedNotNull { index, item ->
        when (item) {
            is WorkoutStateSequenceItem.Container -> {
                when (val container = item.container) {
                    is WorkoutStateContainer.ExerciseState -> {
                        viewModel.exercisesById[container.exerciseId]?.let(ExercisesPageItem::ExercisePage)
                    }
                    is WorkoutStateContainer.SupersetState -> {
                        viewModel.exercisesBySupersetId[container.supersetId]
                            ?.takeIf { it.isNotEmpty() }
                            ?.let { exercises ->
                                ExercisesPageItem.SupersetPage(
                                    supersetId = container.supersetId,
                                    exercises = exercises
                                )
                            }
                    }
                }
            }
            is WorkoutStateSequenceItem.RestBetweenExercises -> {
                val nextExercise = resolveRestPageRepresentativeExercise(viewModel, item.rest) ?: return@mapIndexedNotNull null
                val previousItem = sequenceItems
                    .subList(0, index)
                    .asReversed()
                    .firstOrNull { previousItem ->
                        resolveSequenceItemRepresentativeExercise(viewModel, previousItem) != null
                    } ?: return@mapIndexedNotNull null
                val previousDisplayName = resolveSequenceItemDisplayName(viewModel, previousItem)
                    ?: return@mapIndexedNotNull null
                val nextSequenceItem = sequenceItems
                    .drop(index + 1)
                    .firstOrNull()
                val nextDisplayName = nextSequenceItem
                    ?.let { resolveSequenceItemDisplayName(viewModel, it) }
                    ?: AnnotatedString(nextExercise.name)

                ExercisesPageItem.RestPage(
                    restState = item.rest,
                    previousDisplayName = previousDisplayName,
                    nextDisplayName = nextDisplayName,
                    representativeExercise = nextExercise
                )
            }
        }
    }
}

internal fun resolveExercisesPageItemIndex(
    items: List<ExercisesPageItem>,
    selectedExercise: Exercise,
    viewModel: AppViewModel,
): Int {
    val selectedExerciseOrSupersetId = resolveExerciseOrSupersetId(viewModel, selectedExercise.id)

    val directExerciseOrSupersetIndex = items.indexOfFirst { page ->
        when (page) {
            is ExercisesPageItem.ExercisePage -> page.exercise.id == selectedExercise.id
            is ExercisesPageItem.SupersetPage -> page.supersetId == selectedExerciseOrSupersetId
            is ExercisesPageItem.RestPage -> false
        }
    }
    if (directExerciseOrSupersetIndex >= 0) return directExerciseOrSupersetIndex

    val restIndex = items.indexOfFirst { page ->
        page is ExercisesPageItem.RestPage && page.representativeExercise.id == selectedExercise.id
    }
    return restIndex.takeIf { it >= 0 } ?: 0
}

internal fun resolveExercisesPageDisplayCounter(
    items: List<ExercisesPageItem>,
    selectedPageIndex: Int,
): String? {
    if (items.isEmpty() || selectedPageIndex !in items.indices) return null

    val countedPageIndices = items.mapIndexedNotNull { index, item ->
        index.takeIf { item !is ExercisesPageItem.RestPage }
    }
    if (countedPageIndices.size <= 1) return null

    val selectedItem = items[selectedPageIndex]
    val displayIndex = when (selectedItem) {
        is ExercisesPageItem.RestPage -> {
            countedPageIndices.indexOfFirst { index ->
                when (val item = items[index]) {
                    is ExercisesPageItem.ExercisePage ->
                        item.exercise.id == selectedItem.representativeExercise.id
                    is ExercisesPageItem.SupersetPage ->
                        item.exercises.any { exercise -> exercise.id == selectedItem.representativeExercise.id }
                    is ExercisesPageItem.RestPage -> false
                }
            }
        }
        else -> countedPageIndices.indexOf(selectedPageIndex)
    }.takeIf { it >= 0 } ?: return null

    return "${displayIndex + 1}/${countedPageIndices.size}"
}

internal fun resolveExercisesPageCurrentItemIndex(
    items: List<ExercisesPageItem>,
    workoutState: WorkoutState?,
    fallbackSetState: WorkoutState.Set? = null,
    viewModel: AppViewModel,
): Int {
    if (items.isEmpty()) return -1
    if (workoutState is WorkoutState.Rest && workoutState.exerciseId == null) {
        val restIndex = items.indexOfFirst { page ->
            page is ExercisesPageItem.RestPage && page.restState == workoutState
        }
        if (restIndex >= 0) return restIndex
    }

    val activeState = resolveExercisesPageActiveState(workoutState, fallbackSetState)
    val activeExerciseId = when (activeState) {
        is WorkoutState.Set -> activeState.exerciseId
        is WorkoutState.CalibrationLoadSelection -> activeState.exerciseId
        is WorkoutState.CalibrationRIRSelection -> activeState.exerciseId
        is WorkoutState.AutoRegulationRIRSelection -> activeState.exerciseId
        is WorkoutState.Rest -> activeState.exerciseId
        else -> null
    } ?: return 0
    val activeExerciseOrSupersetId = resolveExerciseOrSupersetId(viewModel, activeExerciseId)
    return items.indexOfFirst { page ->
        when (page) {
            is ExercisesPageItem.ExercisePage -> page.exercise.id == activeExerciseId
            is ExercisesPageItem.SupersetPage -> page.supersetId == activeExerciseOrSupersetId
            is ExercisesPageItem.RestPage -> false
        }
    }.takeIf { it >= 0 } ?: 0
}

private fun resolvePageCurrentSet(
    pageItem: ExercisesPageItem,
    activeWorkoutState: WorkoutState?,
): com.gabstra.myworkoutassistant.shared.sets.Set? {
    return when (pageItem) {
        is ExercisesPageItem.RestPage -> when (activeWorkoutState) {
            is WorkoutState.Set -> activeWorkoutState.set
            is WorkoutState.CalibrationLoadSelection -> activeWorkoutState.calibrationSet
            is WorkoutState.CalibrationRIRSelection -> activeWorkoutState.calibrationSet
            is WorkoutState.AutoRegulationRIRSelection -> activeWorkoutState.workSet
            else -> null
        }
        else -> when (activeWorkoutState) {
            is WorkoutState.Set -> activeWorkoutState.set
            is WorkoutState.Rest -> activeWorkoutState.set
            is WorkoutState.CalibrationLoadSelection -> activeWorkoutState.calibrationSet
            is WorkoutState.CalibrationRIRSelection -> activeWorkoutState.calibrationSet
            is WorkoutState.AutoRegulationRIRSelection -> activeWorkoutState.workSet
            else -> null
        }
    }
}

private fun buildSupersetDisplayName(exercises: List<Exercise>): AnnotatedString {
    return buildAnnotatedString {
        exercises.forEachIndexed { index, exercise ->
            if (index > 0) append(" ↔ ")
            append(exercise.name)
            append(" ")
            append("(")
            append(('A' + index).toString())
            append(")")
        }
    }
}

@Composable
private fun exercisePageTitleStyle(): TextStyle =
    MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.SemiBold)

/**
 * Title slot height for the compact fading set-sheet title. The slot keeps the single-line
 * title vertically centred where the wrapped two-line layout used to place it. Reserve the
 * measured font line box twice instead of the declared [TextStyle.lineHeight], which can be
 * smaller than Roboto's natural ascent + descent at title size.
 */
@Composable
private fun rememberTwoLineTitleHeight(style: TextStyle): Dp {
    val density = LocalDensity.current
    val textMeasurer = rememberTextMeasurer()
    return remember(style, density, textMeasurer) {
        val oneLineLayout = textMeasurer.measure(
            text = AnnotatedString("Ag"),
            style = style,
            maxLines = 1,
            softWrap = false,
            overflow = TextOverflow.Clip,
        )
        with(density) { (oneLineLayout.size.height * 2).toDp() }
    }
}

private data class ExercisesPageIndicatorPlacement(
    val horizontalInset: Dp,
    val verticalOffset: Dp,
    val contentGutter: Dp,
)

/**
 * Places the stock Wear Material3 scroll indicator inside the physical round display.
 *
 * The library draws the indicator as an arc concentric with its own box, not with the display:
 * while the box is centred the arc keeps `edgePadding` of clearance, but a vertical offset moves
 * the arc's centre away from the display centre and the lower end of the arc crosses the round
 * boundary (the square preview bitmap does not clip it, so the overflow is easy to miss). Push
 * the arc inward just enough (up to [INDICATOR_INSET_BUDGET]) and clamp the vertical offset so
 * every point of the outer stroke stays within the display circle. The inset also makes the arc
 * curl back towards the rows near its top/bottom ends, so return the end gutter the list must
 * reserve.
 *
 * The constants mirror the defaults of `androidx.wear.compose.material3.ScrollIndicator`
 * (`edgePadding = 2.dp`, `indicatorWidth = 5.dp`/`6.dp` on large screens, `indicatorHeight =
 * 50.dp`, `gapHeight = 3.dp`). If those defaults change, the previews will show the arc leaving
 * the circle again.
 */
private fun resolveExercisesPageIndicatorPlacement(
    pageWidth: Dp,
    pageHeight: Dp,
    visibleTop: Dp,
    visibleBottom: Dp,
    rowHorizontalPadding: Dp,
): ExercisesPageIndicatorPlacement {
    val diameter = minOf(pageWidth, pageHeight)
    val screenRadius = diameter / 2f
    val edgePadding = 2.dp
    val indicatorWidth = if (pageWidth >= 225.dp) 6.dp else 5.dp
    val indicatorHeight = 50.dp
    val gapHeight = 3.dp

    val usableRadius = screenRadius - edgePadding
    val centerlineRadius = usableRadius - indicatorWidth / 2f
    val usableRadiusValue = usableRadius.value
    val indicatorHalfHeightRatio = (indicatorHeight.value / 2f) / usableRadiusValue
    val gapHalfRatio =
        ((indicatorWidth.value + gapHeight.value) / 2f) / usableRadiusValue
    val halfSweepRadians =
        asin(indicatorHalfHeightRatio.coerceIn(0f, 1f)) +
            asin(gapHalfRatio.coerceIn(0f, 1f))
    val cosSweep = cos(halfSweepRadians)
    val sinSweep = sin(halfSweepRadians)

    val desiredVerticalOffset =
        ((visibleTop - (pageHeight - visibleBottom)) / 2f).coerceAtLeast(0.dp)
    val centerlineRadiusValue = centerlineRadius.value
    val insetBudgetValue = INDICATOR_INSET_BUDGET.value

    // Largest downward shift available within the inset budget. The endpoint of the arc is the
    // point furthest from the display centre; requiring it to touch the allowed circle gives
    // (r cos(sweep) - dx)^2 + (dy + r sin(sweep))^2 = r^2.
    val maxVerticalOffsetValue =
        -centerlineRadiusValue * sinSweep +
            sqrt(
                (centerlineRadiusValue * centerlineRadiusValue * sinSweep * sinSweep +
                    2f * centerlineRadiusValue * cosSweep * insetBudgetValue -
                    insetBudgetValue * insetBudgetValue)
                    .coerceAtLeast(0f)
            )
    val verticalOffsetValue = desiredVerticalOffset.value
        .coerceAtMost(maxVerticalOffsetValue.coerceAtLeast(0f))

    // Use the smallest inset that keeps that vertical position inside the circle, so the rows
    // only give up as much width as the chosen offset actually requires.
    val endpointVerticalExtent =
        verticalOffsetValue + centerlineRadiusValue * sinSweep
    val requiredInsetValue =
        centerlineRadiusValue * cosSweep -
            sqrt(
                (centerlineRadiusValue * centerlineRadiusValue -
                    endpointVerticalExtent * endpointVerticalExtent)
                    .coerceAtLeast(0f)
            )
    val horizontalInset = requiredInsetValue
        .coerceIn(0f, insetBudgetValue)
        .dp
    val verticalOffset = verticalOffsetValue.dp

    // At its top/bottom ends the arc bends back towards the middle of the screen. Reserve a
    // matching end gutter so even the first and last rows stay left of the track.
    val requiredContentGutter =
        screenRadius - rowHorizontalPadding + horizontalInset -
            centerlineRadius * cosSweep + indicatorWidth / 2f + 2.dp
    val contentGutter = requiredContentGutter.coerceAtLeast(0.dp)

    return ExercisesPageIndicatorPlacement(
        horizontalInset = horizontalInset,
        verticalOffset = verticalOffset,
        contentGutter = contentGutter,
    )
}

private val INDICATOR_INSET_BUDGET = 10.dp

@Composable
private fun ExercisePageFixedHeader(
    modifier: Modifier = Modifier,
    pageItem: ExercisesPageItem,
    displayCounter: String?,
    headerType: ExerciseSetsHeaderType?,
    tableHorizontalInset: Dp,
    tableEndInset: Dp = 0.dp,
    titleStyle: TextStyle,
    titleHeight: Dp,
    canSelectPrevious: Boolean,
    canSelectNext: Boolean,
    onSelectPrevious: () -> Unit,
    onSelectNext: () -> Unit,
) {
    // The navigation arrows own a full 48.dp accessible touch target at each end of the
    // header. The title must not run underneath those targets, so the title slot starts
    // where the touch targets end. A scalable title keeps the primary exercise name
    // readable on 40mm round screens by shrinking to fit before falling back to the
    // marquee fade, matching the treatment already used for the superset label.
    val navigationButtonSize = 48.dp
    val titleHorizontalPadding = navigationButtonSize
    val navigationIconSize = 24.dp

    Box(
        modifier = modifier.fillMaxWidth(),
    ) {
        PreviousNextNavigationHeader(
            modifier = Modifier
                .align(Alignment.TopCenter)
                .fillMaxWidth(),
            canSelectPrevious = canSelectPrevious,
            canSelectNext = canSelectNext,
            onSelectPrevious = onSelectPrevious,
            onSelectNext = onSelectNext,
            buttonSize = navigationButtonSize,
            iconSize = navigationIconSize,
        ) {
            // The title is drawn as a sibling below so it is not constrained by the
            // navigation header's 44.dp content inset.
        }

        Box(
            modifier = Modifier
                .align(Alignment.TopCenter)
                .fillMaxWidth()
                .height(titleHeight)
                .padding(horizontal = titleHorizontalPadding),
            contentAlignment = Alignment.Center,
        ) {
            val titleText = when (pageItem) {
                is ExercisesPageItem.SupersetPage -> stringResource(R.string.page_exercises_superset)
                is ExercisesPageItem.ExercisePage -> pageItem.exercise.name
                is ExercisesPageItem.RestPage -> error("Rest pages use RestPageFixedHeader")
            }
            ScalableFadingText(
                text = titleText,
                modifier = Modifier.fillMaxWidth().height(32.dp),
                style = titleStyle,
                minTextSize = titleStyle.fontSize * 0.8f,
            )
        }

/*        Box(
            modifier = Modifier.fillMaxWidth(),
            contentAlignment = Alignment.Center
        ) {
            when (pageItem) {
                is ExercisesPageItem.SupersetPage -> {
                    SupersetMetadataStrip(containerLabel = displayCounter)
                }
                is ExercisesPageItem.ExercisePage -> {
                    ExerciseMetadataStrip(
                        exerciseLabel = displayCounter,
                        supersetExerciseIndex = null,
                        supersetExerciseTotal = null,
                        sideIndicator = null,
                        currentSideIndex = null
                    )
                }
                is ExercisesPageItem.RestPage -> error("Rest pages use RestPageFixedHeader")
            }
        }*/

        if (headerType != null) {
            ExerciseSetsTableHeader(
                modifier = Modifier
                    .align(Alignment.BottomCenter)
                    .padding(
                        start = tableHorizontalInset,
                        end = tableHorizontalInset + tableEndInset,
                    ),
                headerType = headerType,
            )
        }
    }


}

@Composable
private fun RestPageFixedHeader(
    modifier: Modifier = Modifier,
    tableHorizontalInset: Dp,
    canSelectPrevious: Boolean,
    canSelectNext: Boolean,
    onSelectPrevious: () -> Unit,
    onSelectNext: () -> Unit,
) {
    val titleStyle = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.SemiBold)
    Box(
        modifier = modifier.fillMaxWidth(),
    ) {
        PreviousNextNavigationHeader(
            modifier = Modifier.align(Alignment.TopCenter),
            canSelectPrevious = canSelectPrevious,
            canSelectNext = canSelectNext,
            onSelectPrevious = onSelectPrevious,
            onSelectNext = onSelectNext,
        ) {
            ExerciseNameText(
                text = stringResource(R.string.page_exercises_rest_title),
                modifier = Modifier.fillMaxWidth(),
                style = titleStyle,
                textAlign = TextAlign.Center,
            )
        }

        RestSetsTableHeader(
            modifier = Modifier
                .align(Alignment.BottomCenter)
                .padding(horizontal = tableHorizontalInset),
        )
    }
}

private fun TransformingLazyColumnScope.RestPageContent(
    restState: WorkoutState.Rest,
    progressState: ProgressState,
    transformationSpec: androidx.wear.compose.material3.lazy.TransformationSpec,
) {
    val restSeconds = (restState.set as? RestSet)?.timeInSeconds ?: 0
    val formattedRest = FormatTime(restSeconds)

    item {
        val restDurationDescription = stringResource(
            R.string.components_rest_duration_row,
            formattedRest,
        )
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .transformedHeight(this, transformationSpec)
                .graphicsLayer { with(transformationSpec) { applyContainerTransformation(scrollProgress) } },
            contentAlignment = Alignment.Center
        ) {
            ExercisesRestRow(
                text = stringResource(R.string.page_exercises_rest, formattedRest),
                fittedText = null,
                progressState = progressState,
                rowIndex = 0,
                currentRowIndex = 0,
                modifier = Modifier
                    .fillMaxWidth()
                    .semantics {
                        contentDescription = restDurationDescription
                    },
            )
        }
    }
}

private fun TransformingLazyColumnScope.EmptyExerciseSetsContent() {
    item {
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .padding(top = 8.dp),
            contentAlignment = Alignment.Center,
        ) {
            Text(
                text = stringResource(R.string.page_exercises_no_sets),
                modifier = Modifier.fillMaxWidth(),
                style = MaterialTheme.typography.bodyMedium,
                textAlign = TextAlign.Center,
            )
        }
    }
}

private fun TransformingLazyColumnScope.InvisibleListSpacer(height: Dp) {
    item {
        Spacer(
            modifier = Modifier
                .fillMaxWidth()
                .height(height)
        )
    }
}

@Composable
fun ExercisesPage(
    selectedExercise: Exercise,
    selectedRestPageId: UUID? = null,
    workoutState: WorkoutState?,
    viewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
    currentExercise: Exercise,
    showAllAsCompleted: Boolean = false,
    /** Optional whitelist used by read-only views to render only exercises with recorded data. */
    includedExerciseIds: Set<UUID>? = null,
    onPageSelected: (Exercise, UUID?) -> Unit
) {
    val pageItems = remember(
        viewModel.allWorkoutStates.size,
        viewModel.supersetIdByExerciseId,
        viewModel.exercisesBySupersetId,
        includedExerciseIds,
    ) {
        buildExercisesPageItems(viewModel).filter { pageItem ->
            includedExerciseIds == null || pageItem.representativeExercise.id in includedExerciseIds
        }
    }
    val activeWorkoutState = remember(workoutState, viewModel.allWorkoutStates.size) {
        resolveExercisesPageActiveState(
            workoutState = workoutState,
            fallbackSetState = viewModel.getFirstSetStateAfterCurrent()
        )
    }

    val selectedPageIndex = remember(pageItems, selectedExercise, selectedRestPageId, workoutState, viewModel.allWorkoutStates.size) {
        derivedStateOf {
            if (selectedRestPageId != null) {
                pageItems.indexOfFirst { page ->
                    page is ExercisesPageItem.RestPage && page.restState.set.id == selectedRestPageId
                }.takeIf { it >= 0 } ?: 0
            } else {
                resolveExercisesPageItemIndex(
                    items = pageItems,
                    selectedExercise = selectedExercise,
                    viewModel = viewModel
                )
            }
        }
    }
    val currentPageIndex = remember(pageItems, workoutState, currentExercise.id, viewModel.allWorkoutStates.size) {
        derivedStateOf {
            resolveExercisesPageCurrentItemIndex(
                items = pageItems,
                workoutState = workoutState,
                fallbackSetState = viewModel.getFirstSetStateAfterCurrent(),
                viewModel = viewModel
            )
        }
    }

    val selectedPageItem = pageItems.getOrNull(selectedPageIndex.value)
    val selectedPageHasDisplayableRows = remember(
        selectedPageItem,
        viewModel.allWorkoutStates.size,
    ) {
        val pageItem = selectedPageItem
        pageItem != null && pageItem !is ExercisesPageItem.RestPage &&
            buildExerciseSetDisplayRows(
                viewModel = viewModel,
                exerciseId = pageItem.representativeExercise.id,
            ).isNotEmpty()
    }
    val liveWorkoutState by viewModel.workoutState.collectAsState()
    val pageCount = pageItems.size
    val selectPageAt: (Int) -> Unit = { pageIndex ->
        pageItems.getOrNull(pageIndex)?.let { page ->
            hapticsViewModel.doGentleVibration()
            onPageSelected(
                page.representativeExercise,
                (page as? ExercisesPageItem.RestPage)?.restState?.set?.id
            )
        }
    }
    val displayCounter = remember(pageItems, selectedPageIndex.value) {
        resolveExercisesPageDisplayCounter(
            items = pageItems,
            selectedPageIndex = selectedPageIndex.value
        )
    }
    val selectedStepLabel = if (pageItems.isEmpty() || selectedPageIndex.value !in pageItems.indices) {
        null
    } else {
        stringResource(R.string.page_exercises_step_indicator, selectedPageIndex.value + 1, pageItems.size)
    }
    // Item 0 is the spacer used to reserve room for the fixed header overlay.
    val hasSupersetMemberNamesItem = selectedPageItem is ExercisesPageItem.SupersetPage
    val firstSetListItemIndex = resolveExercisesPageFirstSetListItemIndex(hasSupersetMemberNamesItem)
    val selectedProgressState = when {
        showAllAsCompleted -> ProgressState.PAST
        selectedPageIndex.value < currentPageIndex.value -> ProgressState.PAST
        selectedPageIndex.value > currentPageIndex.value -> ProgressState.FUTURE
        else -> ProgressState.CURRENT
    }
    val selectedSetStateToMatch = if (selectedProgressState == ProgressState.CURRENT) {
        workoutState ?: liveWorkoutState
    } else {
        liveWorkoutState
    }
    val selectedPageCurrentSet = selectedPageItem?.let { page ->
        if (page is ExercisesPageItem.RestPage) null else resolvePageCurrentSet(page, activeWorkoutState)
    }
    val selectedPagePreparedRowsKey = remember(
        selectedPageItem,
        selectedPageCurrentSet,
        selectedSetStateToMatch,
        viewModel.allWorkoutStates.size
    ) {
        Triple(
            selectedPageItem,
            selectedPageCurrentSet?.id,
            buildExercisesPageStateMatchKey(selectedSetStateToMatch) to viewModel.allWorkoutStates.size
        )
    }
    val selectedPageRowLabels = ExercisesPageRowLabels(
        tbd = stringResource(R.string.components_value_tbd),
        bodyWeightAbbrev = stringResource(R.string.set_body_weight_abbrev),
        calibrationWarmupLabel = stringResource(R.string.components_calibration_warmup_label),
        pendingCalibrationLoad = stringResource(R.string.components_calibration_pending_load),
        selectLoad = stringResource(R.string.components_row_select_load),
        setRir = stringResource(R.string.components_row_set_rir),
    )
    val selectedPagePreparedRows = remember(
        selectedPagePreparedRowsKey,
        selectedPageRowLabels,
    ) {
        val pageItem = selectedPageItem
        val currentSet = selectedPageCurrentSet
        if (pageItem != null && pageItem !is ExercisesPageItem.RestPage && currentSet != null) {
            buildExercisesPagePreparedRows(
                viewModel = viewModel,
                exercise = pageItem.representativeExercise,
                currentSet = currentSet,
                stateToMatch = selectedSetStateToMatch,
                labels = selectedPageRowLabels,
            )
        } else {
            null
        }
    }
    val targetItemIndex = remember(
        selectedPageItem,
        selectedPagePreparedRows,
        firstSetListItemIndex,
    ) {
        when {
            selectedPageItem == null -> null
            selectedPageItem is ExercisesPageItem.RestPage -> firstSetListItemIndex
            selectedPagePreparedRows == null -> null
            else -> resolveExercisesPageScrollTargetIndex(
                firstSetListItemIndex = firstSetListItemIndex,
                selectedSetIndex = selectedPagePreparedRows.setIndex,
                hasSupersetMemberNamesItem = hasSupersetMemberNamesItem,
            ).coerceAtLeast(firstSetListItemIndex - if (hasSupersetMemberNamesItem) 1 else 0)
        }
    }
    val transformationSpec = rememberTransformationSpec(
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
    var isAutoScrolling by remember { mutableStateOf(false) }

    val setRows = selectedPagePreparedRows?.rowModels.orEmpty().filter { it.contentType == ExercisesPageRowContentType.Set }
    val hasReps = setRows.any { it.repsText != null }
    val hasTime = setRows.any { it.repsText == null }
    val headerType = when {
        selectedPagePreparedRows == null -> null
        !selectedPageHasDisplayableRows -> null
        hasReps && hasTime -> ExerciseSetsHeaderType.MIXED
        hasReps -> ExerciseSetsHeaderType.WEIGHT
        else -> ExerciseSetsHeaderType.TIME
    }
    val isSelectedPageScrollable = remember(selectedPageItem, selectedPagePreparedRows) {
        when (selectedPageItem) {
            is ExercisesPageItem.RestPage,
            null -> false
            else -> (selectedPagePreparedRows?.rowModels?.size ?: 0) > 1
        }
    }
    // One header height for every page item: a shorter rest overlay shifted the nav strip,
    // the table header and the whole row region vertically when swiping rest ↔ exercise.
    // The title slot is measured from the real font line box so the fading title stays
    // centred and the column header underneath it is never clipped or overlapped.
    val titleStyle = exercisePageTitleStyle()
    val titleHeightDp = rememberTwoLineTitleHeight(titleStyle)
    // The fixed header stacks the title slot above the table header. Reserve both heights
    // explicitly so the marquee and the column labels keep their own vertical bands.
    val tableHeaderHeightDp = 16.dp
    val headerVerticalGapDp = 4.dp
    val headerOverlayHeightDp =
        (titleHeightDp + tableHeaderHeightDp + headerVerticalGapDp).coerceAtLeast(60.dp)
    val setsViewerDescription = stringResource(R.string.page_exercises_cd_sets_viewer)

    BoxWithConstraints(
        modifier = Modifier
            .fillMaxSize()
            .semantics { contentDescription = setsViewerDescription }
    ) {
        val rowHorizontalPadding = if (maxWidth <= 200.dp) 16.dp else 20.dp
        val selectorHorizontalPadding = if (maxWidth <= 200.dp) 8.dp else 20.dp
        // ExerciseScreen and RestScreen already wrap their pager pages in
        // WorkoutPagerPageSafeAreaPadding. Applying the same top inset here again doubled the
        // gap between the system clock and the title. Standalone hosts (workout preview,
        // calibration) do not pad the page, so keep owning the top inset unless the host's
        // padding is observable in the space available to this page.
        val hostPageInsetHeight =
            WorkoutPagerPageSafeAreaPadding.calculateTopPadding() +
                WorkoutPagerPageSafeAreaPadding.calculateBottomPadding()
        val availableHeight = LocalConfiguration.current.screenHeightDp.dp
        val isHostPagePadded =
            (availableHeight - maxHeight) >= (hostPageInsetHeight - 0.5.dp)
        val pageTopInset = if (isHostPagePadded) {
            0.dp
        } else {
            WorkoutPagerPageSafeAreaPadding.calculateTopPadding()
        }
        val topSection = headerOverlayHeightDp + pageTopInset
        val stepIndicatorReservedHeightDp = 30.dp
        val selectedRowHeightDp = 25.dp
        val itemSpacingDp = 5.dp
        val maximumVisibleRows = 4
        val visibleRowsHeight =
            selectedRowHeightDp * maximumVisibleRows +
                    itemSpacingDp * (maximumVisibleRows - 1)

        // One spacing exists between the invisible header spacer and the first row.
        val firstRowTop = topSection + itemSpacingDp

        // The footer is drawn below the scroll viewport, so only the viewport needs to
        // reserve its height: otherwise rows can render underneath the "Step" label.
        val footerMaskHeight = (
                maxHeight - firstRowTop - visibleRowsHeight
                ).coerceAtLeast(stepIndicatorReservedHeightDp)

        // The stock ScrollIndicator is only concentric with the display while its box is centred.
        // Any vertical offset moves the arc's centre away from the display centre, and because the
        // arc already runs close to the edge, its lower end crosses the physical round boundary.
        // A square preview cannot show that clip, so keep the arc inside the circle by insetting it
        // horizontally and capping the vertical offset, and reserve the matching end gutter below.
        val indicatorPlacement = resolveExercisesPageIndicatorPlacement(
            pageWidth = maxWidth,
            pageHeight = maxHeight,
            visibleTop = topSection,
            visibleBottom = maxHeight - footerMaskHeight,
            rowHorizontalPadding = rowHorizontalPadding,
        )
        val indicatorGutter =
            if (isSelectedPageScrollable) indicatorPlacement.contentGutter else 0.dp

        val listContentPadding = PaddingValues(
            top = pageTopInset,
            bottom = 0.dp,
        )
        // End the scroll viewport above the fixed footer instead of letting rows
        // render behind the opaque "Step" mask while the user scrolls.
        val listViewportModifier = Modifier
            .fillMaxSize()
            .padding(
                start = rowHorizontalPadding,
                end = rowHorizontalPadding + indicatorGutter,
            )
            .padding(bottom = footerMaskHeight)
        // TransformingLazyColumnState anchors a target item at the centre of the scroll
        // viewport. That viewport starts at the top of the page, but the fixed title and
        // column-header overlay hides its upper part, so centring the selected row in the
        // viewport can leave the row underneath the header. Centre it in the visible band
        // between the header and the footer instead. A positive scrollOffset moves the
        // anchor towards the start, so the downward shift is negative.
        val density = LocalDensity.current
        val visibleBandCenterShiftPx = with(density) { (topSection / 2).roundToPx() }
        val selectedScrollTargetOffsetPx =
            if (targetItemIndex != null) -visibleBandCenterShiftPx else 0
        val initialAnchorItemIndex = targetItemIndex ?: 0
        val transformingLazyColumnState: TransformingLazyColumnState = remember(
            selectedPageIndex.value,
            initialAnchorItemIndex,
            selectedScrollTargetOffsetPx,
        ) {
            TransformingLazyColumnState(
                initialAnchorItemIndex = initialAnchorItemIndex,
                initialAnchorItemScrollOffset = selectedScrollTargetOffsetPx
            )
        }
        val rowMaxWidth =
            (maxWidth - rowHorizontalPadding * 2 - indicatorGutter).coerceAtLeast(0.dp)
        val fittedRows = rememberExercisesPageFittedRows(
            preparedRows = selectedPagePreparedRows,
            rowMaxWidth = rowMaxWidth,
            rowMaxHeight = selectedRowHeightDp,
        )
        LaunchedEffect(targetItemIndex, selectedPageIndex.value, selectedScrollTargetOffsetPx) {
            val targetIndex = targetItemIndex ?: return@LaunchedEffect
            if (isAutoScrolling) return@LaunchedEffect
            isAutoScrolling = true
            try {
                transformingLazyColumnState.scrollToItem(
                    index = targetIndex,
                    scrollOffset = selectedScrollTargetOffsetPx
                )
            } finally {
                isAutoScrolling = false
            }
        }

        ScreenScaffold(
            modifier = Modifier.fillMaxSize(),
            scrollState = transformingLazyColumnState,
            scrollIndicator = {
                if (isSelectedPageScrollable) {
                    ScrollIndicator(
                        state = transformingLazyColumnState,
                        modifier = Modifier.offset(
                            x = -indicatorPlacement.horizontalInset,
                            y = indicatorPlacement.verticalOffset,
                        ),
                        colors = ScrollIndicatorDefaults.colors(
                            indicatorColor = MaterialTheme.colorScheme.onBackground,
                            trackColor = MediumDarkGray
                        )
                    )
                }
            }
        ) { _ ->
            if (selectedPageItem is ExercisesPageItem.RestPage) {
                TransformingLazyColumn(
                    modifier = listViewportModifier,
                    state = transformingLazyColumnState,
                    userScrollEnabled = false,
                    verticalArrangement = Arrangement.spacedBy(itemSpacingDp, Alignment.Top),
                    contentPadding = listContentPadding
                ) {
                    InvisibleListSpacer(headerOverlayHeightDp)
                    RestPageContent(
                        restState = selectedPageItem.restState,
                        progressState = selectedProgressState,
                        transformationSpec = transformationSpec
                    )
                }
            } else if (selectedPageItem != null) {
                val currentSet = resolvePageCurrentSet(selectedPageItem, activeWorkoutState)
                if (!selectedPageHasDisplayableRows) {
                    TransformingLazyColumn(
                        modifier = listViewportModifier,
                        state = transformingLazyColumnState,
                        userScrollEnabled = false,
                        verticalArrangement = Arrangement.spacedBy(itemSpacingDp, Alignment.Top),
                        contentPadding = listContentPadding
                    ) {
                        InvisibleListSpacer(headerOverlayHeightDp)
                        EmptyExerciseSetsContent()
                    }
                } else if (currentSet != null) {
                    TransformingLazyColumn(
                        modifier = listViewportModifier,
                        state = transformingLazyColumnState,
                        userScrollEnabled = isSelectedPageScrollable && !isAutoScrolling,
                        verticalArrangement = Arrangement.spacedBy(itemSpacingDp, Alignment.Top),
                        contentPadding = listContentPadding
                    ) {
                        InvisibleListSpacer(headerOverlayHeightDp)
                        if (hasSupersetMemberNamesItem) {
                            val supersetPage = selectedPageItem
                            item {
                                Column(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .transformedHeight(this, transformationSpec)
                                        .graphicsLayer {
                                            with(transformationSpec) {
                                                applyContainerTransformation(scrollProgress)
                                            }
                                        },
                                    horizontalAlignment = Alignment.CenterHorizontally,
                                ) {
                                    supersetPage.exercises.forEach { exercise ->
                                        Row(
                                            modifier = Modifier.fillMaxWidth(),
                                            verticalAlignment = Alignment.CenterVertically,
                                        ) {
                                            // Fixed letter column so every name starts at the same x.
                                            Text(
                                                text = resolveSupersetExercisePrefix(
                                                    viewModel = viewModel,
                                                    exerciseId = exercise.id,
                                                ).orEmpty(),
                                                modifier = Modifier.width(14.dp),
                                                style = MaterialTheme.typography.bodyMedium,
                                                textAlign = TextAlign.Start,
                                            )
                                            FadingText(
                                                text = exercise.name,
                                                modifier = Modifier.weight(1f),
                                                style = MaterialTheme.typography.bodyMedium,
                                                textAlign = TextAlign.Start,
                                            )
                                        }
                                    }
                                }
                            }
                        }
                        ExerciseSetsViewer(
                            viewModel = viewModel,
                            exercise = selectedPageItem.representativeExercise,
                            currentSet = currentSet,
                            transformationSpec = transformationSpec,
                            stateToMatch = selectedSetStateToMatch,
                            labels = selectedPageRowLabels,
                            progressState = selectedProgressState,
                            preparedRows = selectedPagePreparedRows,
                            fittedRows = fittedRows,
                            enableFadingText = !transformingLazyColumnState.isScrollInProgress,
                        )
                        // Trailing room lets the last set row scroll fully above the opaque
                        // footer mask instead of stopping half-clipped at the viewport edge.
                        InvisibleListSpacer(footerMaskHeight)
                    }
                }
            }
        }

        if (selectedPageItem != null) {
            Column(
                modifier = Modifier
                    .align(Alignment.TopCenter)
                    .fillMaxWidth()
                    .background(MaterialTheme.colorScheme.background)
                    .padding(horizontal = selectorHorizontalPadding)
            ) {
                when (selectedPageItem) {
                    is ExercisesPageItem.RestPage -> RestPageFixedHeader(
                        modifier = Modifier
                            .padding(top = pageTopInset)
                            .height(headerOverlayHeightDp)
                            .padding(bottom = 2.5.dp),
                        tableHorizontalInset = rowHorizontalPadding - selectorHorizontalPadding,
                        canSelectPrevious = selectedPageIndex.value > 0,
                        canSelectNext = selectedPageIndex.value < pageCount - 1,
                        onSelectPrevious = { selectPageAt(selectedPageIndex.value - 1) },
                        onSelectNext = { selectPageAt(selectedPageIndex.value + 1) },
                    )
                    else -> ExercisePageFixedHeader(
                        modifier = Modifier
                            .padding(top = pageTopInset)
                            .height(headerOverlayHeightDp)
                            .padding(bottom = 2.5.dp),
                        pageItem = selectedPageItem,
                        displayCounter = displayCounter,
                        headerType = headerType,
                        tableHorizontalInset = rowHorizontalPadding - selectorHorizontalPadding,
                        tableEndInset = indicatorGutter,
                        titleStyle = titleStyle,
                        titleHeight = titleHeightDp,
                        canSelectPrevious = selectedPageIndex.value > 0,
                        canSelectNext = selectedPageIndex.value < pageCount - 1,
                        onSelectPrevious = { selectPageAt(selectedPageIndex.value - 1) },
                        onSelectNext = { selectPageAt(selectedPageIndex.value + 1) },
                    )
                }
            }
        }

        Box(
            modifier = Modifier
                .align(Alignment.BottomCenter)
                .fillMaxWidth()
                .height(footerMaskHeight)
                .background(MaterialTheme.colorScheme.background)
        ) {
            WorkoutStepIndicatorText(
                stepLabel = selectedStepLabel,
                modifier = Modifier
                    .fillMaxWidth()
                    //.offset(y = -WorkoutPagerLayoutTokens.BottomIndicatorSpacing)
                    .padding(horizontal = 20.dp)
                    .height(stepIndicatorReservedHeightDp)
                    .wrapContentHeight(Alignment.Top)
            )
        }

    }
}

private data class ExercisesPagePreviewFixture(
    val viewModel: AppViewModel,
    val firstExercise: Exercise,
    val supersetExercise: Exercise,
    val selectedExercise: Exercise,
    val currentExercise: Exercise,
    val firstSetState: WorkoutState.Set,
    val firstExerciseSecondSetState: WorkoutState.Set,
    val supersetSetState: WorkoutState.Set,
    val restState: WorkoutState.Rest,
)

private data class ExercisesPageManySetsPreviewFixture(
    val viewModel: AppViewModel,
    val exercise: Exercise,
    val lastSetState: WorkoutState.Set,
)

private fun buildExercisesPagePreviewFixture(): ExercisesPagePreviewFixture {
    val viewModel = AppViewModel()
    val firstExercise = Exercise(
        id = UUID.fromString("71000000-0000-0000-0000-000000000001"),
        enabled = true,
        name = "Bench Press",
        notes = "",
        sets = listOf(
            WeightSet(
                id = UUID.fromString("72000000-0000-0000-0000-000000000001"),
                reps = 8,
                weight = 80.0,
                subCategory = SetSubCategory.WorkSet
            ),
            RestSet(
                id = UUID.fromString("72000000-0000-0000-0000-000000000004"),
                timeInSeconds = 120,
                subCategory = SetSubCategory.WorkSet
            ),
            WeightSet(
                id = UUID.fromString("72000000-0000-0000-0000-000000000005"),
                reps = 6,
                weight = 82.5,
                subCategory = SetSubCategory.WorkSet
            ),
            RestSet(
                id = UUID.fromString("72000000-0000-0000-0000-000000000004"),
                timeInSeconds = 160,
                subCategory = SetSubCategory.WorkSet
            ),
            WeightSet(
                id = UUID.fromString("72000000-0000-0000-0000-000000000005"),
                reps = 6,
                weight = 82.5,
                subCategory = SetSubCategory.WorkSet
            )
        ),
        exerciseType = ExerciseType.WEIGHT,
        minReps = 6,
        maxReps = 10,
        lowerBoundMaxHRPercent = null,
        upperBoundMaxHRPercent = null,
        equipmentId = null,
        bodyWeightPercentage = null,
        generateWarmUpSets = false,
        keepScreenOn = false,
        showCountDownTimer = false,
        requiresLoadCalibration = false
    )
    val secondExercise = Exercise(
        id = UUID.fromString("71000000-0000-0000-0000-000000000002"),
        enabled = true,
        name = "Barbell Row",
        notes = "",
        sets = listOf(
            WeightSet(
                id = UUID.fromString("72000000-0000-0000-0000-000000000002"),
                reps = 10,
                weight = 60.0,
                subCategory = SetSubCategory.WorkSet
            )
        ),
        exerciseType = ExerciseType.WEIGHT,
        minReps = 6,
        maxReps = 12,
        lowerBoundMaxHRPercent = null,
        upperBoundMaxHRPercent = null,
        equipmentId = null,
        bodyWeightPercentage = null,
        generateWarmUpSets = false,
        keepScreenOn = false,
        showCountDownTimer = false,
        requiresLoadCalibration = false
    )
    val supersetExerciseA = Exercise(
        id = UUID.fromString("71000000-0000-0000-0000-000000000003"),
        enabled = true,
        name = "Incline Dumbbell Press Press Press",
        notes = "",
        sets = listOf(
            WeightSet(
                id = UUID.fromString("72000000-0000-0000-0000-000000000006"),
                reps = 12,
                weight = 24.0,
                subCategory = SetSubCategory.WorkSet
            )
        ),
        exerciseType = ExerciseType.WEIGHT,
        minReps = 8,
        maxReps = 15,
        lowerBoundMaxHRPercent = null,
        upperBoundMaxHRPercent = null,
        equipmentId = null,
        bodyWeightPercentage = null,
        generateWarmUpSets = false,
        keepScreenOn = false,
        showCountDownTimer = false,
        requiresLoadCalibration = false
    )
    val supersetExerciseB = Exercise(
        id = UUID.fromString("71000000-0000-0000-0000-000000000004"),
        enabled = true,
        name = "One-arm Row",
        notes = "",
        sets = listOf(
            WeightSet(
                id = UUID.fromString("72000000-0000-0000-0000-000000000007"),
                reps = 12,
                weight = 22.0,
                subCategory = SetSubCategory.WorkSet
            )
        ),
        exerciseType = ExerciseType.WEIGHT,
        minReps = 8,
        maxReps = 15,
        lowerBoundMaxHRPercent = null,
        upperBoundMaxHRPercent = null,
        equipmentId = null,
        bodyWeightPercentage = null,
        generateWarmUpSets = false,
        keepScreenOn = false,
        showCountDownTimer = false,
        requiresLoadCalibration = false
    )

    val firstSetState = WorkoutState.Set(
        exerciseId = firstExercise.id,
        set = firstExercise.sets.first(),
        setIndex = 1u,
        previousSetData = WeightSetData(actualReps = 8, actualWeight = 77.5, volume = 620.0),
        currentSetDataState = androidx.compose.runtime.mutableStateOf(
            WeightSetData(actualReps = 8, actualWeight = 80.0, volume = 640.0)
        ),
        hasNoHistory = false,
        skipped = false,
        currentBodyWeight = 0.0,
        streak = 1,
        progressionState = null,
        isWarmupSet = false,
        equipmentId = null
    )
    val secondSetState = WorkoutState.Set(
        exerciseId = secondExercise.id,
        set = secondExercise.sets.first(),
        setIndex = 1u,
        previousSetData = WeightSetData(actualReps = 10, actualWeight = 57.5, volume = 575.0),
        currentSetDataState = androidx.compose.runtime.mutableStateOf(
            WeightSetData(actualReps = 10, actualWeight = 60.0, volume = 600.0)
        ),
        hasNoHistory = false,
        skipped = false,
        currentBodyWeight = 0.0,
        streak = 1,
        progressionState = null,
        isWarmupSet = false,
        equipmentId = null
    )
    val firstExerciseRestState = WorkoutState.Rest(
        set = firstExercise.sets[1] as RestSet,
        order = 2u,
        currentSetDataState = androidx.compose.runtime.mutableStateOf(
            RestSetData(startTimer = 120, endTimer = 75)
        ),
        exerciseId = firstExercise.id
    )
    val firstExerciseSecondSetState = WorkoutState.Set(
        exerciseId = firstExercise.id,
        set = firstExercise.sets[2],
        setIndex = 3u,
        previousSetData = WeightSetData(actualReps = 6, actualWeight = 80.0, volume = 480.0),
        currentSetDataState = androidx.compose.runtime.mutableStateOf(
            WeightSetData(actualReps = 6, actualWeight = 82.5, volume = 495.0)
        ),
        hasNoHistory = false,
        skipped = false,
        currentBodyWeight = 0.0,
        streak = 1,
        progressionState = null,
        isWarmupSet = false,
        equipmentId = null
    )
    val restState = WorkoutState.Rest(
        set = RestSet(
            id = UUID.fromString("72000000-0000-0000-0000-000000000003"),
            timeInSeconds = 90,
            subCategory = SetSubCategory.WorkSet
        ),
        order = 2u,
        currentSetDataState = androidx.compose.runtime.mutableStateOf(
            RestSetData(startTimer = 90, endTimer = 45)
        ),
        exerciseId = null,
        nextState = secondSetState
    )
    val supersetSetState = WorkoutState.Set(
        exerciseId = supersetExerciseA.id,
        set = supersetExerciseA.sets.first(),
        setIndex = 1u,
        previousSetData = WeightSetData(actualReps = 10, actualWeight = 22.0, volume = 220.0),
        currentSetDataState = androidx.compose.runtime.mutableStateOf(
            WeightSetData(actualReps = 12, actualWeight = 24.0, volume = 288.0)
        ),
        hasNoHistory = false,
        skipped = false,
        currentBodyWeight = 0.0,
        streak = 1,
        progressionState = null,
        isWarmupSet = false,
        equipmentId = null
    )
    val supersetPartnerSetState = WorkoutState.Set(
        exerciseId = supersetExerciseB.id,
        set = supersetExerciseB.sets.first(),
        setIndex = 1u,
        previousSetData = WeightSetData(actualReps = 10, actualWeight = 20.0, volume = 200.0),
        currentSetDataState = androidx.compose.runtime.mutableStateOf(
            WeightSetData(actualReps = 12, actualWeight = 22.0, volume = 264.0)
        ),
        hasNoHistory = false,
        skipped = false,
        currentBodyWeight = 0.0,
        streak = 1,
        progressionState = null,
        isWarmupSet = false,
        equipmentId = null
    )
    val supersetId = UUID.fromString("73000000-0000-0000-0000-000000000001")

    val sequence = listOf(
        WorkoutStateSequenceItem.Container(
            WorkoutStateContainer.ExerciseState(
                exerciseId = firstExercise.id,
                childItems = mutableListOf(
                    ExerciseChildItem.Normal(firstSetState),
                    ExerciseChildItem.Normal(firstExerciseRestState),
                    ExerciseChildItem.Normal(firstExerciseSecondSetState),
                    ExerciseChildItem.Normal(firstExerciseRestState),
                    ExerciseChildItem.Normal(firstExerciseSecondSetState)
                )
            )
        ),
        WorkoutStateSequenceItem.RestBetweenExercises(restState),
        WorkoutStateSequenceItem.Container(
            WorkoutStateContainer.ExerciseState(
                exerciseId = secondExercise.id,
                childItems = mutableListOf(ExerciseChildItem.Normal(secondSetState))
            )
        ),
        WorkoutStateSequenceItem.Container(
            WorkoutStateContainer.SupersetState(
                supersetId = supersetId,
                childStates = mutableListOf(supersetSetState, supersetPartnerSetState)
            )
        )
    )
    val stateMachine = WorkoutStateMachine.fromSequence(sequence, startIndex = 1)

    viewModel.exercisesById = mapOf(
        firstExercise.id to firstExercise,
        secondExercise.id to secondExercise,
        supersetExerciseA.id to supersetExerciseA,
        supersetExerciseB.id to supersetExerciseB
    )
    viewModel.supersetIdByExerciseId = mapOf(
        supersetExerciseA.id to supersetId,
        supersetExerciseB.id to supersetId
    )
    viewModel.exercisesBySupersetId = mapOf(
        supersetId to listOf(supersetExerciseA, supersetExerciseB)
    )
    setFieldValue(viewModel, "stateMachine", stateMachine)
    setCurrentWorkoutState(viewModel, restState)

    return ExercisesPagePreviewFixture(
        viewModel = viewModel,
        firstExercise = firstExercise,
        supersetExercise = supersetExerciseA,
        selectedExercise = secondExercise,
        currentExercise = firstExercise,
        firstSetState = firstSetState,
        firstExerciseSecondSetState = firstExerciseSecondSetState,
        supersetSetState = supersetSetState,
        restState = restState
    )
}

private fun buildExercisesPageManySetsPreviewFixture(): ExercisesPageManySetsPreviewFixture {
    val viewModel = AppViewModel()
    val exerciseId = UUID.fromString("74000000-0000-0000-0000-000000000001")
    val sets = (1..18).map { index ->
        WeightSet(
            id = UUID.fromString("75000000-0000-0000-0000-${index.toString().padStart(12, '0')}"),
            reps = 8,
            weight = 80.0 + index,
            subCategory = SetSubCategory.WorkSet
        )
    }
    val exercise = Exercise(
        id = exerciseId,
        enabled = true,
        name = "Long Set List",
        notes = "",
        sets = sets,
        exerciseType = ExerciseType.WEIGHT,
        minReps = 6,
        maxReps = 10,
        lowerBoundMaxHRPercent = null,
        upperBoundMaxHRPercent = null,
        equipmentId = null,
        bodyWeightPercentage = null,
        generateWarmUpSets = false,
        keepScreenOn = false,
        showCountDownTimer = false,
        requiresLoadCalibration = false
    )
    val setStates = sets.mapIndexed { index, set ->
        val setNumber = index + 1
        WorkoutState.Set(
            exerciseId = exercise.id,
            set = set,
            setIndex = setNumber.toUInt(),
            previousSetData = WeightSetData(
                actualReps = 8,
                actualWeight = set.weight - 2.5,
                volume = (set.weight - 2.5) * 8
            ),
            currentSetDataState = androidx.compose.runtime.mutableStateOf(
                WeightSetData(
                    actualReps = 8,
                    actualWeight = set.weight,
                    volume = set.weight * 8
                )
            ),
            hasNoHistory = false,
            skipped = false,
            currentBodyWeight = 0.0,
            streak = 1,
            progressionState = null,
            isWarmupSet = false,
            equipmentId = null
        )
    }
    val sequence = listOf(
        WorkoutStateSequenceItem.Container(
            WorkoutStateContainer.ExerciseState(
                exerciseId = exercise.id,
                childItems = setStates.map { state ->
                    ExerciseChildItem.Normal(state)
                }.toMutableList()
            )
        )
    )
    val lastSetState = setStates.last()

    viewModel.exercisesById = mapOf(exercise.id to exercise)
    setFieldValue(viewModel, "stateMachine", WorkoutStateMachine.fromSequence(sequence, startIndex = setStates.lastIndex))
    setCurrentWorkoutState(viewModel, lastSetState)

    return ExercisesPageManySetsPreviewFixture(
        viewModel = viewModel,
        exercise = exercise,
        lastSetState = lastSetState
    )
}

@Preview(
    name = "Standalone Rest Page [Watch4 40mm]",
    group = "ExercisesPage",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Standalone Rest Page [Watch7 44mm]",
    group = "ExercisesPage",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExercisesPageRestPagePreview() {
    val fixture = remember { buildExercisesPagePreviewFixture() }
    val context = LocalContext.current
    val hapticsViewModel = remember(context) { HapticsViewModel(context, HapticsHelper(context)) }

    MyWorkoutAssistantTheme {
        ExercisesPage(
            selectedExercise = fixture.selectedExercise,
            selectedRestPageId = fixture.restState.set.id,
            workoutState = fixture.restState,
            viewModel = fixture.viewModel,
            hapticsViewModel = hapticsViewModel,
            currentExercise = fixture.currentExercise,
            onPageSelected = { _, _ -> }
        )
    }
}

@Preview(
    name = "Normal Exercise Page [Watch4 40mm]",
    group = "ExercisesPage",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Normal Exercise Page [Watch7 44mm]",
    group = "ExercisesPage",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExercisesPageExercisePagePreview() {
    val fixture = remember { buildExercisesPagePreviewFixture() }
    val context = LocalContext.current
    val hapticsViewModel = remember(context) { HapticsViewModel(context, HapticsHelper(context)) }

    MyWorkoutAssistantTheme {
        ExercisesPage(
            selectedExercise = fixture.firstExercise,
            selectedRestPageId = null,
            workoutState = fixture.firstSetState,
            viewModel = fixture.viewModel,
            hapticsViewModel = hapticsViewModel,
            currentExercise = fixture.firstExercise,
            onPageSelected = { _, _ -> }
        )
    }
}

@Preview(
    name = "Exercise Page Done Sets Filled [Watch4 40mm]",
    group = "ExercisesPage",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Exercise Page Done Sets Filled [Watch7 44mm]",
    group = "ExercisesPage",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExercisesPageExercisePageDoneSetsPreview() {
    val fixture = remember { buildExercisesPagePreviewFixture() }
    val context = LocalContext.current
    val hapticsViewModel = remember(context) { HapticsViewModel(context, HapticsHelper(context)) }

    MyWorkoutAssistantTheme {
        ExercisesPage(
            selectedExercise = fixture.firstExercise,
            selectedRestPageId = null,
            workoutState = fixture.firstExerciseSecondSetState,
            viewModel = fixture.viewModel,
            hapticsViewModel = hapticsViewModel,
            currentExercise = fixture.firstExercise,
            onPageSelected = { _, _ -> }
        )
    }
}

@Preview(
    name = "Superset Exercise Page [Watch4 40mm]",
    group = "ExercisesPage",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Superset Exercise Page [Watch7 44mm]",
    group = "ExercisesPage",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExercisesPageSupersetPagePreview() {
    val fixture = remember { buildExercisesPagePreviewFixture() }
    val context = LocalContext.current
    val hapticsViewModel = remember(context) { HapticsViewModel(context, HapticsHelper(context)) }

    MyWorkoutAssistantTheme {
        ExercisesPage(
            selectedExercise = fixture.supersetExercise,
            selectedRestPageId = null,
            workoutState = fixture.supersetSetState,
            viewModel = fixture.viewModel,
            hapticsViewModel = hapticsViewModel,
            currentExercise = fixture.supersetExercise,
            onPageSelected = { _, _ -> }
        )
    }
}

@Preview(
    name = "Many Sets Last Selected [Watch4 40mm]",
    group = "ExercisesPage",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Many Sets Last Selected [Watch7 44mm]",
    group = "ExercisesPage",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExercisesPageManySetsLastSelectedPreview() {
    val fixture = remember { buildExercisesPageManySetsPreviewFixture() }
    val context = LocalContext.current
    val hapticsViewModel = remember(context) { HapticsViewModel(context, HapticsHelper(context)) }

    MyWorkoutAssistantTheme {
        ExercisesPage(
            selectedExercise = fixture.exercise,
            selectedRestPageId = null,
            workoutState = fixture.lastSetState,
            viewModel = fixture.viewModel,
            hapticsViewModel = hapticsViewModel,
            currentExercise = fixture.exercise,
            onPageSelected = { _, _ -> }
        )
    }
}
