package com.gabstra.myworkoutassistant.composables.workout.pages

import com.gabstra.myworkoutassistant.composables.exerciseRowLabels
import com.gabstra.myworkoutassistant.composables.exerciseRowInset
import com.gabstra.myworkoutassistant.composables.exerciseRowHeight
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.RestHistory
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.formatWeight
import com.gabstra.myworkoutassistant.shared.workout.display.buildSetDisplayIdentifier
import com.gabstra.myworkoutassistant.shared.workout.display.displayCounterKindForSubCategory
import com.gabstra.myworkoutassistant.shared.workout.display.toSupersetLetter
import com.gabstra.myworkoutassistant.composables.ExercisesPagePreparedRows
import com.gabstra.myworkoutassistant.composables.ExercisesPageRowModel
import android.widget.Toast
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.gabstra.myworkoutassistant.screens.CompletedSetEditor
import com.gabstra.myworkoutassistant.screens.canEditCompletedSet
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.launch
import androidx.compose.animation.core.spring
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.FlingBehavior
import androidx.compose.foundation.gestures.ScrollScope
import androidx.compose.foundation.gestures.ScrollableDefaults
import androidx.compose.foundation.gestures.Orientation
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.wrapContentHeight
import androidx.compose.foundation.pager.PagerDefaults
import androidx.compose.foundation.pager.PagerState
import androidx.compose.foundation.pager.VerticalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.draw.drawWithCache
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.nestedscroll.NestedScrollConnection
import androidx.compose.ui.input.nestedscroll.NestedScrollSource
import androidx.compose.ui.input.nestedscroll.nestedScroll
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalViewConfiguration
import androidx.compose.ui.platform.ViewConfiguration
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
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.Velocity
import androidx.compose.ui.unit.dp
import androidx.wear.compose.foundation.lazy.TransformingLazyColumn
import androidx.wear.compose.foundation.lazy.TransformingLazyColumnScope
import androidx.wear.compose.foundation.lazy.TransformingLazyColumnState
import androidx.wear.compose.foundation.lazy.rememberTransformingLazyColumnState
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
import com.gabstra.myworkoutassistant.composables.ExerciseSetsTableHeader
import com.gabstra.myworkoutassistant.composables.ExerciseSetsViewer
import com.gabstra.myworkoutassistant.composables.ExercisesPageRowContentType
import com.gabstra.myworkoutassistant.composables.ExercisesPageRowLabels
import com.gabstra.myworkoutassistant.composables.ExercisesRestRow
import com.gabstra.myworkoutassistant.composables.ExerciseNameText
import com.gabstra.myworkoutassistant.composables.ProgressState
import com.gabstra.myworkoutassistant.composables.RestSetsTableHeader
import com.gabstra.myworkoutassistant.composables.ScalableFadingText
import com.gabstra.myworkoutassistant.composables.WorkoutPagerLayoutTokens
import com.gabstra.myworkoutassistant.composables.WorkoutPagerPageSafeAreaPadding
import com.gabstra.myworkoutassistant.composables.WorkoutStepIndicatorText
import com.gabstra.myworkoutassistant.composables.buildExercisesPagePreparedRows
import com.gabstra.myworkoutassistant.composables.ExerciseTableCache
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.FormatTime
import com.gabstra.myworkoutassistant.data.HapticsHelper
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.preview.WearDevicePreviews
import com.gabstra.myworkoutassistant.preview.WearPreviewDevices
import com.gabstra.myworkoutassistant.screens.setCurrentWorkoutState
import com.gabstra.myworkoutassistant.screens.setFieldValue
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.MediumDarkGray
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.workout.display.ExerciseSetDisplayRow
import com.gabstra.myworkoutassistant.shared.workout.display.buildExerciseSetDisplayRows
import com.gabstra.myworkoutassistant.shared.workout.display.resolveSupersetExercisePrefix
import com.gabstra.myworkoutassistant.shared.workout.state.ExerciseChildItem
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateContainer
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateMachine
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateSequenceItem
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.RepCountingMode
import java.util.UUID
import kotlin.math.abs
import kotlin.math.sqrt

private fun resolveExerciseOrSupersetId(viewModel: AppViewModel, exerciseId: UUID): UUID =
    viewModel.supersetIdByExerciseId[exerciseId] ?: exerciseId

// Both single exercises and supersets start with one scrolling title and table header item.
internal fun resolveExercisesPageScrollTargetIndex(selectedSetIndex: Int): Int =
    if (selectedSetIndex <= 0) 0 else selectedSetIndex + 1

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
            is ExercisesPageItem.SupersetPage -> page.exercises.any { it.id == selectedExercise.id } || page.supersetId == selectedExerciseOrSupersetId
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

private fun resolvePageCurrentSet(state: WorkoutState?) = when (state) {
    is WorkoutState.Set -> state.set
    is WorkoutState.Rest -> state.set
    is WorkoutState.CalibrationLoadSelection -> state.calibrationSet
    is WorkoutState.CalibrationRIRSelection -> state.calibrationSet
    is WorkoutState.AutoRegulationRIRSelection -> state.workSet
    else -> null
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

@Composable
private fun rememberTitleHeight(style: TextStyle): Dp {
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
        with(density) { oneLineLayout.size.height.toDp().coerceAtLeast(26.dp) }
    }
}

private const val PageSnapFraction = 0.04f
private val PageSnapAnimation = spring<Float>(stiffness = 1200f, visibilityThreshold = 1f)

@Composable
internal fun workoutPageFlingBehavior(pager: PagerState) = PagerDefaults.flingBehavior(
    state = pager,
    // Short watch flicks can end with little measured velocity.
    snapPositionalThreshold = PageSnapFraction,
    snapAnimationSpec = PageSnapAnimation,
)

// Keep a drag and its fling with the list if it started away from the requested edge.
// Otherwise the pager receives the leftover distance when the final row comes into view.
private class SetListGestureBoundary(
    private val state: TransformingLazyColumnState,
    private val listFling: FlingBehavior,
) : NestedScrollConnection, FlingBehavior {
    private var atStart = false
    private var atEnd = false
    private var listMoved = false

    fun beginGesture() {
        atStart = !state.canScrollBackward
        atEnd = !state.canScrollForward
        listMoved = false
    }

    fun canPage(deltaY: Float): Boolean = !listMoved && if (deltaY < 0f) atEnd else atStart

    override suspend fun ScrollScope.performFling(initialVelocity: Float): Float {
        // List velocity is positive towards the end; pointer deltas have the opposite sign.
        // Return outward velocity immediately. Otherwise the list runs its entire decay
        // against the consumed side-effect deltas below before the pager can snap.
        if (canPage(-initialVelocity)) return initialVelocity
        return with(listFling) { performFling(initialVelocity) }
    }

    override fun onPostScroll(consumed: Offset, available: Offset, source: NestedScrollSource): Offset {
        if (consumed.y != 0f) listMoved = true
        return if (!canPage(available.y) || source != NestedScrollSource.UserInput) {
            Offset(0f, available.y)
        } else {
            Offset.Zero
        }
    }

    override suspend fun onPostFling(consumed: Velocity, available: Velocity): Velocity {
        return if (canPage(available.y)) Velocity.Zero else Velocity(0f, available.y)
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
                text = formattedRest,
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

internal class CompletedReview(
    val rows: List<SetHistory>,
    val rests: List<RestHistory>,
    val saving: Boolean,
    val recordedExercises: Map<UUID, Exercise> = emptyMap(),
    val onEdit: ((SetHistory) -> Unit)? = null
) {
    val isPreviousSession: Boolean get() = recordedExercises.isNotEmpty()

    fun pages(viewModel: AppViewModel): List<ExercisesPageItem> =
        rows.groupBy { it.supersetId ?: it.exerciseId }.values.mapNotNull { group ->
            val members = group.distinctBy { it.exerciseId }.sortedBy { it.supersetExerciseIndex }
                .mapNotNull { row ->
                    val exercise = recordedExercises[row.exerciseId] ?: viewModel.exercisesById[row.exerciseId] ?: return@mapNotNull null
                    row.exerciseNameSnapshot?.let { exercise.copy(name = it) } ?: exercise
                }
            val first = members.firstOrNull() ?: return@mapNotNull null
            group.first().supersetId?.let { ExercisesPageItem.SupersetPage(it, members) }
                ?: ExercisesPageItem.ExercisePage(first)
        }

    fun prepare(page: ExercisesPageItem, labels: ExercisesPageRowLabels, viewModel: AppViewModel): ExercisesPagePreparedRows {
        val members = if (page is ExercisesPageItem.SupersetPage) page.exercises else listOf(page.representativeExercise)
        val ids = members.map { it.id }
        val counters = mutableMapOf<Pair<UUID?, com.gabstra.myworkoutassistant.shared.workout.display.SetDisplayCounterKind>, Int>()
        val sets = rows.filter { it.exerciseId in ids }.map { row ->
            val data = row.setData
            val category = when (data) {
                is WeightSetData -> data.subCategory
                is BodyWeightSetData -> data.subCategory
                else -> null
            }
            val kind = displayCounterKindForSubCategory(category)
            val key = row.exerciseId to kind
            val number = (counters[key] ?: 0) + 1
            counters[key] = number
            val prefix = if (page is ExercisesPageItem.SupersetPage) toSupersetLetter(ids.indexOf(row.exerciseId)) else null
            val identifier = buildSetDisplayIdentifier(number, prefix, kind)
            val equipment = row.equipmentIdSnapshot?.let(viewModel::getEquipmentById)
            fun load(kg: Double) = equipment?.formatWeight(kg) ?: formatWeight(kg)
            val value = when (data) {
                is WeightSetData -> load(data.actualWeight)
                is BodyWeightSetData -> if (data.additionalWeight == 0.0) labels.bodyWeightAbbrev else load(data.additionalWeight)
                is TimedDurationSetData -> FormatTime((data.startTimer - data.endTimer).coerceAtLeast(0) / 1000)
                is EnduranceSetData -> FormatTime(data.endTimer / 1000)
                else -> "✓"
            }
            val reps = when (data) {
                is WeightSetData -> data.actualReps
                is BodyWeightSetData -> data.actualReps
                else -> null
            }
            row.executionSequence to ExercisesPageRowModel(
                rowIndex = 0, key = row.id.toString(), contentType = ExercisesPageRowContentType.Set,
                setIdentifier = identifier, setText = identifier, valueText = value,
                repsText = reps?.let { labels.repCount.format(recordedExercises[row.exerciseId] ?: viewModel.exercisesById[row.exerciseId], it) },
                editableSet = row.takeIf(::canEditCompletedSet)
            )
        }
        val pauses = rests.filter { it.exerciseId in ids }.mapNotNull { row ->
            val rest = row.setData as? RestSetData ?: return@mapNotNull null
            row.executionSequence to ExercisesPageRowModel(
                rowIndex = 0, key = row.id.toString(), contentType = ExercisesPageRowContentType.Rest,
                restSeconds = (rest.startTimer - rest.endTimer).coerceAtLeast(0)
            )
        }
        return ExercisesPagePreparedRows(
            (sets + pauses).sortedBy { it.first }.mapIndexed { index, pair -> pair.second.copy(rowIndex = index) }, 0
        )
    }
}

@Composable
internal fun PreviousSessionPage(
    review: CompletedReview,
    exercise: Exercise,
    viewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
) {
    var selected by remember(review, exercise.id) { mutableStateOf(exercise) }
    ExercisesPage(
        selectedExercise = selected,
        currentExercise = exercise,
        workoutState = null,
        viewModel = viewModel,
        hapticsViewModel = hapticsViewModel,
        showAllAsCompleted = true,
        review = review,
        onPageSelected = { page, _ -> selected = page },
    )
}

@Composable
internal fun ExercisesPage(
    selectedExercise: Exercise,
    selectedRestPageId: UUID? = null,
    workoutState: WorkoutState?,
    viewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
    currentExercise: Exercise,
    showAllAsCompleted: Boolean = false,
    /** Optional whitelist used by read-only views to render only exercises with recorded data. */
    includedExerciseIds: Set<UUID>? = null,
    review: CompletedReview? = null,
    onPageSelected: (Exercise, UUID?) -> Unit
) {
    val pageItems = remember(
        viewModel.allWorkoutStates.size,
        viewModel.supersetIdByExerciseId,
        viewModel.exercisesBySupersetId,
        includedExerciseIds, review,
    ) {
        if (review != null) return@remember review.pages(viewModel)
        val items = buildExercisesPageItems(viewModel)
        if (includedExerciseIds == null) items else items.filter { it.representativeExercise.id in includedExerciseIds }
    }
    if (pageItems.isEmpty()) return
    // Looking ahead copies the remaining workout. Only an unlinked, in-exercise
    // rest needs the fallback, and both the highlight and scroll target use it.
    val fallbackSet = remember(viewModel, workoutState, viewModel.allWorkoutStates.size) {
        if (workoutState is WorkoutState.Rest && workoutState.exerciseId != null && workoutState.nextState == null) {
            viewModel.getFirstSetStateAfterCurrent()
        } else null
    }
    val activeWorkoutState = resolveExercisesPageActiveState(workoutState, fallbackSet)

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
    val currentPageIndex = remember(pageItems, workoutState, currentExercise.id, fallbackSet, viewModel.allWorkoutStates.size) {
        derivedStateOf {
            resolveExercisesPageCurrentItemIndex(
                items = pageItems,
                workoutState = workoutState,
                fallbackSetState = fallbackSet,
                viewModel = viewModel
            )
        }
    }

    val pager = rememberPagerState(initialPage = selectedPageIndex.value) { pageItems.size }
    LaunchedEffect(selectedPageIndex.value) {
        if (pager.settledPage != selectedPageIndex.value) pager.scrollToPage(selectedPageIndex.value)
    }
    val settled = pager.settledPage
    LaunchedEffect(settled) {
        val page = pageItems.getOrNull(settled) ?: return@LaunchedEffect
        if (settled != selectedPageIndex.value) {
            onPageSelected(page.representativeExercise, (page as? ExercisesPageItem.RestPage)?.restState?.set?.id)
        }
    }

    // A short flick can have only one move sample before finger-up. Start the
    // vertical scroll sooner, without changing the horizontal workout pager.
    val configuration = LocalViewConfiguration.current
    val flickConfiguration = remember(configuration) {
        object : ViewConfiguration by configuration {
            override val touchSlop = configuration.touchSlop / 2f
        }
    }
    CompositionLocalProvider(LocalViewConfiguration provides flickConfiguration) {
        ExercisePagerContent(
            pager, pageItems, currentPageIndex.value, workoutState, activeWorkoutState,
            viewModel, review, showAllAsCompleted,
        )
    }
}

// The host echoes selection back after each snap. Keep that state out of the
// table composition: only a change in the actual workout should update rows.
@Composable
private fun ExercisePagerContent(
    pager: PagerState,
    pageItems: List<ExercisesPageItem>,
    currentPageIndex: Int,
    workoutState: WorkoutState?,
    activeWorkoutState: WorkoutState?,
    viewModel: AppViewModel,
    review: CompletedReview?,
    showAllAsCompleted: Boolean,
) {
    // Keep the pager's direction-reversal handling, but let its scrollable receive
    // edge flicks. SetListGestureBoundary already consumes flings that moved rows.
    val defaultConnection = PagerDefaults.pageNestedScrollConnection(pager, Orientation.Vertical)
    val pageConnection = remember(defaultConnection) {
        object : NestedScrollConnection by defaultConnection {
            override suspend fun onPostFling(consumed: Velocity, available: Velocity) = Velocity.Zero
        }
    }
    val liveWorkoutState by viewModel.workoutState.collectAsState()
    var editing by remember(viewModel) { mutableStateOf<SetHistory?>(null) }
    val recordedSet: ((WorkoutState.Set) -> SetHistory?)? = if (!showAllAsCompleted && review == null) {
        val history by viewModel.executedSetsHistoryFlow.collectAsState()
        // Resolve eligibility separately from cached table measurements, including after Back.
        remember(viewModel, history, liveWorkoutState) {
            { state: WorkoutState.Set -> viewModel.recordedSetForEdit(state)?.takeIf(::canEditCompletedSet) }
        }
    } else null
    val selectedPageRowLabels = exerciseRowLabels()

    // Keep tables only for this pager and rendering environment. The measurer follows
    // density, font scale, layout direction and the font resolver.
    val measurer = rememberTextMeasurer()
    val density = LocalDensity.current
    val style = MaterialTheme.typography.numeralSmall
    val restFormat = stringResource(R.string.components_rest_row)
    val tables = remember(
        viewModel, review, selectedPageRowLabels, LocalConfiguration.current.locales,
        viewModel.exercisesById, viewModel.exercisesBySupersetId, viewModel.supersetIdByExerciseId,
        viewModel.workoutStore.equipments, style, measurer, density, restFormat,
    ) { ExerciseTableCache(style, measurer, density, restFormat) }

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

    BoxWithConstraints(Modifier.fillMaxSize()) {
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
        val footerMaskHeight =
            if (isHostPagePadded) 18.dp else WorkoutPagerLayoutTokens.StepCounterBandHeight
        // A rest is a page too. Keep the exercise on its far side ready so landing
        // on rest never synchronously builds (or discards) the next table.
        val radius = minOf(2, pageItems.lastIndex)
        var warmPages by remember(pager, pageItems) {
            val start = pager.settledPage
            mutableStateOf(start - 1..start + 1)
        }
        LaunchedEffect(pager, pageItems) {
            snapshotFlow { if (pager.isScrollInProgress) null else pager.settledPage }
                .collectLatest { page ->
                    if (page == null) return@collectLatest
                    val target = page - radius..page + radius
                    if (target == warmPages) return@collectLatest
                    // Let the footer settle and another flick interrupt speculative work.
                    delay(200)
                    warmPages = target
                }
        }
        val scope = rememberCoroutineScope()
        VerticalPager(
            state = pager,
            modifier = Modifier.fillMaxSize(),
            pageNestedScrollConnection = pageConnection,
            beyondViewportPageCount = radius,
            flingBehavior = workoutPageFlingBehavior(pager),
            overscrollEffect = null,
        ) { index ->
            // Pager measures beyond both visible pages during a drag. Avoid promoting
            // that extra slot until idle, but never show an empty page on a continuous drag.
            val renderStep by remember(pager, index, pageItems) {
                derivedStateOf {
                    index in warmPages ||
                        abs(index - pager.currentPage - pager.currentPageOffsetFraction) < 1f
                }
            }
            if (!renderStep) {
                Box(Modifier.fillMaxSize())
                return@VerticalPager
            }
            ExerciseStep(
                onEdgeFlick = { direction ->
                    val target = index + direction
                    if (target in pageItems.indices && pager.currentPage == index && !pager.isScrollInProgress) {
                        scope.launch {
                            pager.animateScrollToPage(target, animationSpec = PageSnapAnimation)
                        }
                    }
                },
                pageOffsetPx = {
                    pager.layoutInfo.visiblePagesInfo.firstOrNull { it.index == index }?.offset
                },
                review = review,
                recordedSet = recordedSet,
                onEdit = if (review != null) review.onEdit else { row -> editing = row },
                selectedPageItem = pageItems[index],
                rowLabels = selectedPageRowLabels,
                tables = tables,
                transformationSpec = transformationSpec,
                maxWidth = maxWidth,
                maxHeight = maxHeight,
                isHostPagePadded = isHostPagePadded,
                footerMaskHeight = footerMaskHeight,
                selectedProgressState = when {
                    showAllAsCompleted || index < currentPageIndex -> ProgressState.PAST
                    index > currentPageIndex -> ProgressState.FUTURE
                    else -> ProgressState.CURRENT
                },
                activeWorkoutState = activeWorkoutState,
                selectedSetStateToMatch = if (index == currentPageIndex && !showAllAsCompleted) {
                    workoutState ?: liveWorkoutState
                } else liveWorkoutState,
                viewModel = viewModel,
            )
        }
        ExercisePageFooter(
            pager = pager,
            saving = review?.saving == true,
            previousSession = review?.isPreviousSession == true,
            modifier = Modifier
                .align(Alignment.BottomCenter)
                .fillMaxWidth()
                .height(footerMaskHeight)
                .background(MaterialTheme.colorScheme.background)
                .wrapContentHeight(Alignment.Top),
        )
        if (pageItems.size > 1) {
            ExercisePageDots(
                pager = pager,
                count = pageItems.size,
                modifier = Modifier.align(Alignment.CenterEnd).padding(end = 7.dp),
            )
        }
    }
    editing?.let { row ->
        ActiveSetEditor(viewModel, row, onDismiss = { editing = null })
    }
}

@Composable
private fun ActiveSetEditor(viewModel: AppViewModel, row: SetHistory, onDismiss: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var saving by remember(row.id) { mutableStateOf(false) }
    Dialog(
        onDismissRequest = { if (!saving) onDismiss() },
        properties = DialogProperties(usePlatformDefaultWidth = false),
    ) {
        CompletedSetEditor(
            row = row,
            saving = saving,
            exercise = viewModel.exercisesById[row.exerciseId],
            onSave = { data ->
                saving = true
                scope.launch {
                    try {
                        viewModel.correctActiveWorkoutSet(row, data, context)
                        onDismiss()
                    } catch (cancelled: CancellationException) {
                        throw cancelled
                    } catch (error: Exception) {
                        saving = false
                        Toast.makeText(context, R.string.completed_set_editor_error, Toast.LENGTH_SHORT).show()
                    }
                }
            },
            onDismiss = onDismiss,
        )
    }
}

@Composable
private fun ExercisePageFooter(
    pager: PagerState,
    saving: Boolean,
    previousSession: Boolean,
    modifier: Modifier,
) {
    val settled = pager.settledPage
    WorkoutStepIndicatorText(
        stepLabel = if (saving) {
            stringResource(R.string.completed_set_editor_saving)
        } else if (previousSession) {
            stringResource(R.string.page_previous_session_step_indicator, settled + 1, pager.pageCount)
        } else {
            stringResource(R.string.page_exercises_step_indicator, settled + 1, pager.pageCount)
        },
        modifier = modifier,
    )
}

@Composable
internal fun ExercisePageDots(pager: PagerState, count: Int, modifier: Modifier) {
    val selectedColor = MaterialTheme.colorScheme.onSurface
    val visible = minOf(count, 5)
    // Only the paint changes at the midpoint. Do not remeasure a column of dots.
    Box(
        modifier.width(6.dp).height((10 + (visible - 1) * 9).dp).drawBehind {
            val current = pager.currentPage
            val first = (current - visible / 2).coerceIn(0, count - visible)
            val clippedStart = first > 0
            val clippedEnd = first + visible < count
            var y = (if (clippedStart) 1.dp.toPx() else 0f) + (if (clippedEnd) 1.dp.toPx() else 0f)
            repeat(visible) { position ->
                val selected = first + position == current
                val continues = (position == 0 && clippedStart) || (position == visible - 1 && clippedEnd)
                val width = (if (continues) 3.dp else 5.dp).toPx()
                val height = if (selected) 10.dp.toPx() else width
                drawRoundRect(
                    color = if (selected) selectedColor else MediumDarkGray,
                    topLeft = Offset((size.width - width) / 2f, y),
                    size = Size(width, height),
                    cornerRadius = CornerRadius(width / 2f),
                )
                y += height + 4.dp.toPx()
            }
        }
    )
}

@Composable
private fun ExerciseStep(
    onEdgeFlick: (Int) -> Unit,
    pageOffsetPx: () -> Int?,
    rowLabels: ExercisesPageRowLabels,
    tables: ExerciseTableCache,
    transformationSpec: androidx.wear.compose.material3.lazy.TransformationSpec,
    maxWidth: Dp,
    maxHeight: Dp,
    review: CompletedReview?,
    recordedSet: ((WorkoutState.Set) -> SetHistory?)?,
    onEdit: ((SetHistory) -> Unit)?,
    selectedPageItem: ExercisesPageItem,
    isHostPagePadded: Boolean,
    footerMaskHeight: Dp,
    selectedProgressState: ProgressState,
    activeWorkoutState: WorkoutState?,
    selectedSetStateToMatch: WorkoutState?,
    viewModel: AppViewModel,
) {
    val exercise = selectedPageItem.representativeExercise
    val table = when (selectedPageItem) {
        is ExercisesPageItem.RestPage -> null
        is ExercisesPageItem.SupersetPage -> tables.table(selectedPageItem.supersetId)
        is ExercisesPageItem.ExercisePage -> tables.table(exercise.id)
    }
    val currentSet = resolvePageCurrentSet(activeWorkoutState)
    val selectedPagePreparedRows = when {
        table == null -> null
        review != null -> table.prepare(emptyList(), 0) {
            review.prepare(selectedPageItem, rowLabels, viewModel)
        }
        currentSet == null -> null
        // Supersets retain the eligibility check for their first member.
        selectedPageItem is ExercisesPageItem.SupersetPage &&
            buildExerciseSetDisplayRows(viewModel, exercise.id).isEmpty() -> null
        else -> buildExercisesPagePreparedRows(
            table = table,
            viewModel = viewModel,
            exercise = exercise,
            currentSet = currentSet,
            stateToMatch = selectedSetStateToMatch,
            labels = rowLabels,
        ).takeIf { it.rowModels.isNotEmpty() }
    }
    val targetItemIndex = when {
        selectedPageItem is ExercisesPageItem.RestPage -> 1 // After the fixed header spacer.
        selectedPagePreparedRows == null -> null
        else -> resolveExercisesPageScrollTargetIndex(selectedPagePreparedRows.setIndex)
    }
    val headerType = selectedPagePreparedRows?.headerType
    val isSelectedPageScrollable = selectedPageItem !is ExercisesPageItem.RestPage
    val titleStyle = exercisePageTitleStyle()
    val titleHeightDp = if (selectedPageItem is ExercisesPageItem.RestPage) rememberTitleHeight(titleStyle) else 0.dp
    val headerOverlayHeightDp = if (selectedPageItem is ExercisesPageItem.RestPage) {
        titleHeightDp + 18.dp
    } else {
        0.dp
    }
    val setsViewerDescription = stringResource(
        if (review?.isPreviousSession == true) R.string.wear_last_session_cd
        else R.string.page_exercises_cd_sets_viewer
    )

    // Every step fills the pager. Reuse its constraints rather than subcomposing each table.
    Box(
        modifier = Modifier
            .fillMaxSize()
            .semantics { contentDescription = setsViewerDescription }
    ) {
        val compact = maxWidth <= 200.dp
        val rowHorizontalPadding = exerciseRowInset(compact)
        val itemSpacingDp = if (compact) 2.dp else 3.dp
        val supersetTitleGap = if (compact) 5.dp else 7.dp
        val titleInset = (WorkoutPagerLayoutTokens.ExercisePageTitleInset - rowHorizontalPadding)
            .coerceAtLeast(0.dp)
        val pageTopInset = if (isHostPagePadded) {
            0.dp
        } else {
            val topPadding = WorkoutPagerPageSafeAreaPadding.calculateTopPadding()
            // On compact faces take the extra title gap from above, keeping the first set visible.
            if (compact && selectedPageItem is ExercisesPageItem.SupersetPage) {
                topPadding - (supersetTitleGap - itemSpacingDp)
            } else topPadding
        }
        val topSection = headerOverlayHeightDp + pageTopInset
        // The standalone list extends below the widest part of a round screen. Keep
        // the whole last row inside the circle, not just above the step label.
        val bottomInset = if (!isHostPagePadded && LocalConfiguration.current.isScreenRound) {
            val radius = maxWidth.value / 2f
            val halfRow = radius - rowHorizontalPadding.value
            (radius - sqrt(radius * radius - halfRow * halfRow)).dp.coerceAtLeast(footerMaskHeight)
        } else {
            footerMaskHeight
        }
        // Reserve room for the previous, active and upcoming rows on compact round screens.
        // Leave the normal row size intact on larger watches and scroll on very short hosts.
        val selectedRowHeightDp = with(LocalDensity.current) {
            val available = (maxHeight - topSection - bottomInset).roundToPx()
            val maxRowHeight = exerciseRowHeight(compact)
            (available / 3 - itemSpacingDp.roundToPx()).toDp().coerceIn(22.dp, maxRowHeight)
        }

        // Centre the track on the display, not the rows. The workout host reserves
        // more space below the page than above it; standalone pages fill the face.
        val trackTopPadding = if (isHostPagePadded) {
            WorkoutPagerPageSafeAreaPadding.calculateBottomPadding() -
                WorkoutPagerPageSafeAreaPadding.calculateTopPadding()
        } else {
            0.dp
        }

        // The fixed bands are part of the list geometry, so a scroll limit means
        // the edge row is clear of both overlays. Keep the whole face swipeable.
        val listContentPadding = PaddingValues(
            start = rowHorizontalPadding,
            end = rowHorizontalPadding,
            top = pageTopInset,
            bottom = bottomInset,
        )
        val density = LocalDensity.current
        val visibleBandCenterShiftPx = with(density) { ((topSection - bottomInset) / 2).roundToPx() }
        val selectedScrollTargetOffsetPx =
            if (targetItemIndex != null) -visibleBandCenterShiftPx else 0
        val initialAnchorItemIndex = targetItemIndex ?: 0
        val transformingLazyColumnState = key(
            initialAnchorItemIndex,
            selectedScrollTargetOffsetPx,
        ) {
            rememberTransformingLazyColumnState(
                initialAnchorItemIndex = initialAnchorItemIndex,
                initialAnchorItemScrollOffset = selectedScrollTargetOffsetPx
            )
        }
        val listFling = ScrollableDefaults.flingBehavior()
        val boundary = remember(transformingLazyColumnState, listFling) {
            SetListGestureBoundary(transformingLazyColumnState, listFling)
        }
        val surface = MaterialTheme.colorScheme.background
        val listViewportModifier = Modifier
            .fillMaxSize()
            .drawWithCache {
                val footerTop = size.height - footerMaskHeight.toPx()
                val fade = 4.dp.toPx()
                onDrawWithContent {
                    drawContent()
                    // The footer is fixed in pager coordinates, not list coordinates.
                    // Read placement only at draw time; a swipe must not recompose rows.
                    val pageOffset = pageOffsetPx() ?: return@onDrawWithContent
                    val bottom = footerTop - pageOffset
                    if (bottom in 0f..size.height &&
                        (pageOffset != 0 || transformingLazyColumnState.canScrollForward)
                    ) {
                        // Fade the row as a unit before the footer can slice through its digits.
                        val row = transformingLazyColumnState.layoutInfo.visibleItems.lastOrNull {
                            it.offset < bottom && it.contentType is ExercisesPageRowContentType
                        }
                        if (row != null) {
                            val rowBottom = row.offset + row.transformedHeight
                            val alpha = ((rowBottom - bottom) / fade).coerceIn(0f, 1f)
                            if (alpha > 0f) {
                                drawRect(
                                    color = surface,
                                    topLeft = Offset(0f, row.offset.toFloat()),
                                    size = Size(size.width, row.transformedHeight.toFloat()),
                                    alpha = alpha,
                                )
                            }
                        }
                    }
                }
            }
            .pointerInput(boundary, onEdgeFlick) {
                awaitEachGesture {
                    val down = awaitFirstDown(requireUnconsumed = false, pass = PointerEventPass.Initial)
                    boundary.beginGesture()
                    // On a very quick flick the first sample past touch slop can be UP.
                    // Scrollable needs a MOVE to start a drag. Observe, never consume,
                    // and let any native drag or row scroll own the gesture.
                    while (true) {
                        val change = awaitPointerEvent(PointerEventPass.Final).changes.singleOrNull()
                            ?: break
                        if (change.id != down.id || change.uptimeMillis - down.uptimeMillis > 220L) break
                        val delta = change.position - down.position
                        if (abs(delta.x) > viewConfiguration.touchSlop && abs(delta.x) >= abs(delta.y)) break
                        if (change.pressed) continue
                        if (abs(delta.y) >= size.height * PageSnapFraction &&
                            abs(delta.y) > abs(delta.x) && boundary.canPage(delta.y)
                        ) {
                            onEdgeFlick(if (delta.y < 0f) 1 else -1)
                        }
                        break
                    }
                }
            }
            .nestedScroll(boundary)
        val rowMaxWidth =
            (maxWidth - rowHorizontalPadding * 2).coerceAtLeast(0.dp)
        val fittedRows = selectedPagePreparedRows?.let { rows ->
            table?.fit(rows, rowMaxWidth, selectedRowHeightDp)
        }

        ScreenScaffold(
            modifier = Modifier.fillMaxSize(),
            scrollState = transformingLazyColumnState,
            scrollIndicator = {
                if (isSelectedPageScrollable) {
                    // Mirror the set scroll arc, leaving the right edge for page dots.
                    Box(
                        Modifier.fillMaxSize().padding(top = trackTopPadding).graphicsLayer { scaleX = -1f },
                        contentAlignment = Alignment.CenterEnd,
                    ) {
                        ScrollIndicator(
                            state = transformingLazyColumnState,
                            colors = ScrollIndicatorDefaults.colors(
                                indicatorColor = MaterialTheme.colorScheme.onBackground,
                                trackColor = MediumDarkGray
                            )
                        )
                    }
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
            } else {
                TransformingLazyColumn(
                    modifier = listViewportModifier,
                    state = transformingLazyColumnState,
                    flingBehavior = boundary,
                    overscrollEffect = null,
                    verticalArrangement = Arrangement.spacedBy(itemSpacingDp, Alignment.Top),
                    contentPadding = listContentPadding
                ) {
                    item {
                        Column(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalAlignment = Alignment.CenterHorizontally,
                        ) {
                            val title = if (selectedPageItem is ExercisesPageItem.SupersetPage) {
                                stringResource(R.string.page_exercises_superset)
                            } else {
                                selectedPageItem.representativeExercise.name
                            }
                            ExerciseNameText(
                                text = title,
                                modifier = Modifier.fillMaxWidth().padding(horizontal = titleInset),
                                style = titleStyle,
                                maxLines = Int.MAX_VALUE,
                            )
                            if (selectedPageItem is ExercisesPageItem.SupersetPage) {
                                SupersetMemberNames(
                                    exercises = selectedPageItem.exercises,
                                    viewModel = viewModel,
                                    compact = compact,
                                    modifier = Modifier.padding(top = supersetTitleGap),
                                )
                            }
                            if (headerType != null) {
                                ExerciseSetsTableHeader(
                                    modifier = Modifier.padding(top = itemSpacingDp),
                                    headerType = headerType,
                                    compact = compact,
                                )
                            }
                        }
                    }
                    if (fittedRows == null) {
                        EmptyExerciseSetsContent()
                    } else {
                        ExerciseSetsViewer(
                            transformationSpec = transformationSpec,
                            onEdit = onEdit,
                            recordedSet = recordedSet,
                            progressState = selectedProgressState,
                            fittedRows = fittedRows,
                        )
                    }
                }
            }
        }

        if (selectedPageItem is ExercisesPageItem.RestPage) {
            Column(
                modifier = Modifier
                    .align(Alignment.TopCenter)
                    .fillMaxWidth()
                    // Mask the rows under the header without covering the top of the scroll arc.
                    .padding(horizontal = rowHorizontalPadding)
                    .background(MaterialTheme.colorScheme.background)
                    .padding(top = pageTopInset)
                    .height(headerOverlayHeightDp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.SpaceBetween,
            ) {
                ScalableFadingText(
                    text = stringResource(R.string.page_exercises_rest_title),
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = titleInset)
                        .height(titleHeightDp),
                    style = titleStyle,
                    minTextSize = titleStyle.fontSize * 0.8f,
                )
                RestSetsTableHeader(modifier = Modifier)
            }
        }
    }
}

@Composable
private fun SupersetMemberNames(
    exercises: List<Exercise>,
    viewModel: AppViewModel,
    compact: Boolean,
    modifier: Modifier = Modifier,
) {
    val style = MaterialTheme.typography.bodyMedium
    val letterWidth = with(LocalDensity.current) { style.fontSize.toDp() }
    Column(
        modifier = modifier.padding(bottom = if (compact) 0.dp else 2.dp),
        verticalArrangement = Arrangement.spacedBy(if (compact) 3.5.dp else 5.dp),
    ) {
        exercises.forEach { exercise ->
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(4.dp),
                verticalAlignment = Alignment.Top,
            ) {
                Text(
                    text = resolveSupersetExercisePrefix(viewModel, exercise.id).orEmpty(),
                    modifier = Modifier.width(letterWidth),
                    style = style,
                    fontWeight = FontWeight.Bold,
                    textAlign = TextAlign.Start,
                )
                Text(
                    text = exercise.name,
                    modifier = Modifier.weight(1f),
                    style = style,
                    textAlign = TextAlign.Start,
                    maxLines = Int.MAX_VALUE,
                )
            }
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

private fun buildExercisesPagePreviewFixture(mixed: Boolean = false): ExercisesPagePreviewFixture {
    val viewModel = AppViewModel()
    val firstExercise = Exercise(
        id = UUID.fromString("71000000-0000-0000-0000-000000000001"),
        enabled = true,
        name = "Incline Barbell Bench Press",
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
                id = UUID.fromString("72000000-0000-0000-0000-000000000008"),
                timeInSeconds = 160,
                subCategory = SetSubCategory.WorkSet
            ),
            WeightSet(
                id = UUID.fromString("72000000-0000-0000-0000-000000000009"),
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
        name = "Incline Dumbbell Chest Press",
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
        name = if (mixed) "Plank" else "Single-Arm Dumbbell Row",
        notes = "",
        sets = if (mixed) {
            listOf(TimedDurationSet(UUID.fromString("72000000-0000-0000-0000-000000000007"), 45_000, false, true))
        } else listOf(
            WeightSet(
                id = UUID.fromString("72000000-0000-0000-0000-000000000007"),
                reps = 12,
                weight = 22.0,
                subCategory = SetSubCategory.WorkSet
            )
        ),
        exerciseType = if (mixed) ExerciseType.COUNTDOWN else ExerciseType.WEIGHT,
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
        previousSetData = if (mixed) null else WeightSetData(actualReps = 10, actualWeight = 20.0, volume = 200.0),
        currentSetDataState = androidx.compose.runtime.mutableStateOf(
            if (mixed) TimedDurationSetData(45_000, 45_000, autoStart = false, autoStop = true)
            else WeightSetData(actualReps = 12, actualWeight = 22.0, volume = 264.0)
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
                    ExerciseChildItem.Normal(
                        firstExerciseRestState.copy(
                            set = firstExercise.sets[3] as RestSet,
                            order = 4u,
                            currentSetDataState = mutableStateOf(RestSetData(startTimer = 160, endTimer = 160)),
                        )
                    ),
                    ExerciseChildItem.Normal(
                        firstExerciseSecondSetState.copy(set = firstExercise.sets[4], setIndex = 5u)
                    )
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
    name = "Alternating Exercise Page [Watch4 40mm]",
    group = "ExercisesPage",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Alternating Exercise Page [Watch7 44mm]",
    group = "ExercisesPage",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExercisesPageAlternatingPreview() {
    val fixture = remember {
        buildExercisesPagePreviewFixture().also { page ->
            val exercise = page.firstExercise.copy(name = "Alternating Curl", repCountingMode = RepCountingMode.PER_SIDE)
            page.viewModel.exercisesById = page.viewModel.exercisesById + (exercise.id to exercise)
            page.firstSetState.currentSetData = WeightSetData(120, 10.0, 1200.0)
            page.firstExerciseSecondSetState.currentSetData = WeightSetData(12, 12.5, 150.0)
        }
    }
    val context = LocalContext.current
    val hapticsViewModel = remember(context) { HapticsViewModel(context, HapticsHelper(context)) }

    CompositionLocalProvider(LocalDensity provides Density(LocalDensity.current.density, 1.45f)) {
        MyWorkoutAssistantTheme {
            val exercise = fixture.viewModel.exercisesById.getValue(fixture.firstExercise.id)
            ExercisesPage(
                selectedExercise = exercise,
                workoutState = fixture.firstSetState,
                viewModel = fixture.viewModel,
                hapticsViewModel = hapticsViewModel,
                currentExercise = exercise,
                onPageSelected = { _, _ -> },
            )
        }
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
private fun ExercisesPageSupersetPagePreview() = SupersetPreviewContent(mixed = false)

@WearDevicePreviews
@Composable
private fun MixedSupersetPreview() = SupersetPreviewContent(mixed = true)

@Composable
private fun SupersetPreviewContent(mixed: Boolean) {
    val fixture = remember(mixed) { buildExercisesPagePreviewFixture(mixed) }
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
    ManySetsPreviewContent()
}

@Preview(
    name = "In Workout Last Set [Watch4 40mm]",
    group = "ExercisesPage",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "In Workout Last Set [Watch7 44mm]",
    group = "ExercisesPage",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExercisesPageManySetsInWorkoutPreview() {
    Box(
        Modifier
            .fillMaxSize()
            .background(Color.Black)
            .padding(WorkoutPagerPageSafeAreaPadding)
    ) {
        ManySetsPreviewContent()
    }
}

@Composable
private fun ManySetsPreviewContent() {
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

@WearDevicePreviews
@Composable
private fun ExercisesPageUpcomingPreview() {
    val fixture = remember { buildExercisesPagePreviewFixture() }
    ExerciseProgressPreview(fixture, fixture.supersetExercise, fixture.firstSetState)
}

@WearDevicePreviews
@Composable
private fun ExercisesPageCompletedPreview() {
    val fixture = remember { buildExercisesPagePreviewFixture() }
    ExerciseProgressPreview(fixture, fixture.firstExercise, fixture.supersetSetState)
}

@Composable
private fun ExerciseProgressPreview(
    fixture: ExercisesPagePreviewFixture,
    selection: Exercise,
    current: WorkoutState.Set,
) {
    val context = LocalContext.current
    val haptics = remember(context) { HapticsViewModel(context, HapticsHelper(context)) }
    MyWorkoutAssistantTheme {
        ExercisesPage(
            selectedExercise = selection,
            workoutState = current,
            viewModel = fixture.viewModel,
            hapticsViewModel = haptics,
            currentExercise = fixture.viewModel.exercisesById.getValue(current.exerciseId),
            onPageSelected = { _, _ -> },
        )
    }
}
