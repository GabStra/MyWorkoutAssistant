@file:Suppress("DEPRECATION", "UNCHECKED_CAST")

package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.composables.SeparatedText
import android.content.Context
import androidx.compose.foundation.background
import com.gabstra.myworkoutassistant.presentation.theme.tertiaryContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.pager.VerticalPager
import androidx.compose.foundation.pager.rememberPagerState as rememberVerticalPagerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.layout.AlignmentLine
import androidx.compose.ui.layout.SubcomposeLayout
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalInspectionMode
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.preview.WearPreviewDevices
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import kotlin.math.sqrt
import androidx.navigation.NavController
import androidx.wear.compose.foundation.pager.rememberPagerState
import androidx.wear.compose.material3.MaterialTheme
import com.gabstra.myworkoutassistant.composables.CustomDialogYesOnLongPress
import com.gabstra.myworkoutassistant.composables.CustomHorizontalPager
import com.gabstra.myworkoutassistant.composables.workout.pages.ExerciseAnimationPage
import com.gabstra.myworkoutassistant.composables.ExerciseDetail
import com.gabstra.myworkoutassistant.composables.ExerciseEquipmentPickerOption
import com.gabstra.myworkoutassistant.composables.ExerciseEquipmentPickerOverlay
import com.gabstra.myworkoutassistant.composables.ExerciseIndicator
import com.gabstra.myworkoutassistant.composables.FadingText
import com.gabstra.myworkoutassistant.composables.fittedSetTitleStyle
import com.gabstra.myworkoutassistant.composables.WorkoutStateHeader
import com.gabstra.myworkoutassistant.composables.HeartRateCircularChart
import com.gabstra.myworkoutassistant.composables.HeartRateStatus
import com.gabstra.myworkoutassistant.composables.HrStatusBadge
import com.gabstra.myworkoutassistant.composables.LocalPreviewCalories
import com.gabstra.myworkoutassistant.composables.SetContentBottom
import com.gabstra.myworkoutassistant.composables.LocalTopOverlayController
import com.gabstra.myworkoutassistant.composables.workout.pages.ControlsPage
import com.gabstra.myworkoutassistant.composables.workout.pages.ExercisesPage
import com.gabstra.myworkoutassistant.composables.workout.pages.MusclesPage
import com.gabstra.myworkoutassistant.composables.workout.pages.NotesPage
import com.gabstra.myworkoutassistant.composables.workout.pages.PlatesPage
import com.gabstra.myworkoutassistant.composables.workout.pages.ProgressionComparisonPage
import com.gabstra.myworkoutassistant.composables.workout.pages.PREVIEW_RUN_ROUTE
import com.gabstra.myworkoutassistant.composables.workout.pages.RunningMapPage
import com.gabstra.myworkoutassistant.composables.workout.pages.TitledLinesPage
import com.gabstra.myworkoutassistant.composables.workout.pages.TitledLinesSection
import com.gabstra.myworkoutassistant.composables.workout.pages.TitledLinesSectionPresentation
import com.gabstra.myworkoutassistant.composables.WorkoutPagerLayoutTokens
import com.gabstra.myworkoutassistant.composables.WorkoutPagerPageSafeAreaPadding
import com.gabstra.myworkoutassistant.composables.WorkoutPagerHeaderReservedHeight
import com.gabstra.myworkoutassistant.composables.rememberTopOverlayController
import com.gabstra.myworkoutassistant.composables.rememberWearCoroutineScope
import com.gabstra.myworkoutassistant.composables.PagerPrimaryPageBackHandler
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.HapticsHelper
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.data.circleMask
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.equipments.AccessoryEquipment
import com.gabstra.myworkoutassistant.shared.equipments.Barbell
import com.gabstra.myworkoutassistant.shared.equipments.EquipmentType
import com.gabstra.myworkoutassistant.shared.equipments.isCompatibleWith
import com.gabstra.myworkoutassistant.shared.equipments.Plate
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementRef
import com.gabstra.myworkoutassistant.shared.running.RunningEnvironment
import com.gabstra.myworkoutassistant.shared.running.RunningPrescription
import com.gabstra.myworkoutassistant.shared.running.RunningRoutePoint
import com.gabstra.myworkoutassistant.shared.running.RunningTargetType
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.shared.sets.WeightedEffortSet
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.utils.PlateCalculator
import com.gabstra.myworkoutassistant.shared.utils.PlateauReason
import com.gabstra.myworkoutassistant.shared.utils.PlateauReasonFormatter
import com.gabstra.myworkoutassistant.shared.utils.PlateauSessionReason
import com.gabstra.myworkoutassistant.shared.workout.display.SetDisplayCounterKind
import com.gabstra.myworkoutassistant.shared.workout.display.buildUnilateralSideLabel
import com.gabstra.myworkoutassistant.shared.workout.display.displayCounterKindForSetState
import com.gabstra.myworkoutassistant.shared.workout.state.ProgressionState
import com.gabstra.myworkoutassistant.shared.workout.timer.WorkoutTimerService
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workout.resolveFullNote
import com.gabstra.myworkoutassistant.shared.workout.resolveShortCue
import com.gabstra.myworkoutassistant.preview.createPreviewWorkoutStateMachine
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.RepCountingMode
import com.gabstra.myworkoutassistant.services.RunningTrackingService
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch
import java.lang.reflect.Field
import java.time.LocalDateTime
import java.util.UUID

private val MovementPagerGestureGutter = 40.dp
private val MovementViewportBottomSpacing = 12.5.dp

internal enum class ExerciseHorizontalPage {
    BUTTONS,
    PLATES,
    EXERCISE_DETAIL,
    RUNNING_MAP,
    ANIMATION,
    INFO,
    MUSCLES,
    PROGRESSION_COMPARISON,
    NOTES,
    EXERCISES
}

/**
 * Only the detail page draws the heart-rate chart and exercise indicator as pager overlays.
 * The circular page mask exists to keep page content from painting over that ring, so it must
 * follow the same ownership instead of being applied to every pager page.
 */
internal fun ExerciseHorizontalPage.hostsWorkoutIndicators(): Boolean =
    this == ExerciseHorizontalPage.EXERCISE_DETAIL

private val PREVIEW_FIXED_NOW: LocalDateTime = LocalDateTime.of(2026, 1, 1, 12, 0)

@Composable
fun ExerciseScreen(
    viewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
    state: WorkoutState.Set,
    hearthRateChart: @Composable (Modifier) -> Unit,
    navController: NavController,
    onBeforeGoHome: (() -> Unit)? = null,
    initialPageOverride: Int? = null,
    previewPowerPage: Boolean = false,
    previewRunRoute: List<RunningRoutePoint>? = null,
    previewRunTracker: com.gabstra.myworkoutassistant.services.RunningTrackingState? = null,
    timedCue: String? = null,
    powerPage: (@Composable () -> Unit)? = null,
    hrBadgeHeight: Dp = 0.dp,
) {
    val isPreviewInspection = LocalInspectionMode.current
    var isEditModeEnabled by remember { mutableStateOf(false) }
    val showNextDialog by viewModel.isCustomDialogOpen.collectAsState()
    val isRefreshing by viewModel.isRefreshing.collectAsState()
    val isPaused by viewModel.isPaused
    val coroutineScope = rememberWearCoroutineScope()
    val context = LocalContext.current
    val noneEquipmentLabel = stringResource(R.string.wear_equipment_none)

    val exercise = viewModel.exercisesById[state.exerciseId]!!
    val liveRunStarted by remember {
        RunningTrackingService.state.map { it.running || it.elapsedTimeMillis > 0L }.distinctUntilChanged()
    }.collectAsState(initial = false)
    val runStarted = previewRunTracker?.let { it.running || it.elapsedTimeMillis > 0L } ?: liveRunStarted
    val equipment = exercise.equipmentId?.let { viewModel.getEquipmentById(it) }
    val accessoryEquipmentNames = remember(exercise) {
        (exercise.requiredAccessoryEquipmentIds ?: emptyList()).mapNotNull { id ->
            viewModel.getLinkedSupportName(id)
        }
    }
    val isEquipmentChangeSupported =
        exercise.exerciseType == ExerciseType.WEIGHT || exercise.exerciseType == ExerciseType.BODY_WEIGHT
    val equipmentPickerOptions = remember(
        exercise.exerciseType,
        exercise.equipmentId,
        viewModel.workoutStore.equipments,
        noneEquipmentLabel,
    ) {
        val equipmentOptions = viewModel.workoutStore.equipments
            .filter { it.isCompatibleWith(exercise.exerciseType) }
            .sortedBy { it.name.lowercase() }
            .map { equipmentOption ->
                ExerciseEquipmentPickerOption(
                    equipmentId = equipmentOption.id,
                    label = equipmentOption.name,
                    isCurrent = equipmentOption.id == exercise.equipmentId
                )
            }

        if (exercise.exerciseType == ExerciseType.BODY_WEIGHT) {
            listOf(
                ExerciseEquipmentPickerOption(
                    equipmentId = null,
                    label = noneEquipmentLabel,
                    isCurrent = exercise.equipmentId == null
                )
            ) + equipmentOptions
        } else {
            equipmentOptions
        }
    }
    var showEquipmentPicker by remember(state.set.id) { mutableStateOf(false) }
    var pendingEquipmentId by remember(state.set.id) { mutableStateOf<UUID?>(null) }
    var showEquipmentConfirmation by remember(state.set.id) { mutableStateOf(false) }
    var shouldReturnToExerciseDetailPage by remember(state.set.id) { mutableStateOf(false) }
    val canChangeEquipment =
        isEquipmentChangeSupported &&
            !isEditModeEnabled &&
            !showNextDialog &&
            !showEquipmentPicker &&
            !showEquipmentConfirmation &&
            !state.isCalibrationSet &&
            !isRefreshing

    val showPlatesPage = remember(exercise, equipment) {
        equipment != null &&
            equipment.type == EquipmentType.BARBELL &&
            (exercise.exerciseType == ExerciseType.WEIGHT || exercise.exerciseType == ExerciseType.BODY_WEIGHT)
    }
    val fullNote = resolveFullNote(exercise, state.set)
    val showNotesPage = fullNote.isNotEmpty()
    val showMovementPage = remember(exercise) { exercise.movementRef != null }
    val hasMuscleInfo = remember(exercise.muscleGroups, exercise.secondaryMuscleGroups) {
        !exercise.muscleGroups.isNullOrEmpty() || !exercise.secondaryMuscleGroups.isNullOrEmpty()
    }
    val showProgressionComparisonPage = remember(exercise) {
        val hasResolvedSetHistory = viewModel.getAllExerciseWorkoutStates(exercise.id).any {
            !it.hasNoHistory && it.historicalSetData != null
        }
        !exercise.requiresLoadCalibration &&
            (viewModel.exerciseProgressionByExerciseId.containsKey(exercise.id) || hasResolvedSetHistory) &&
            viewModel.lastSessionWorkout != null &&
            ((viewModel.lastSessionWorkout!!.workoutComponents.filterIsInstance<Exercise>() +
                viewModel.lastSessionWorkout!!.workoutComponents
                    .filterIsInstance<com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset>()
                    .flatMap { it.exercises }).any { it.id == exercise.id })
    }

    // Only flips when a tracked route appears or ends, so the live tracker does not
    // recompose this screen every second. stop() keeps the route, so gate on running too.
    val runRoutePresent by remember {
        RunningTrackingService.state
            .map { (it.running || it.paused) && it.route.isNotEmpty() }
            .distinctUntilChanged()
    }.collectAsState(initial = false)
    val showRunningMapPage = exercise.runningPrescription != null &&
        (runRoutePresent || previewRunRoute != null)

    val pageTypes = remember(
        showPlatesPage,
        showMovementPage,
        hasMuscleInfo,
        showProgressionComparisonPage,
        showNotesPage,
        showRunningMapPage,
    ) {
        mutableListOf<ExerciseHorizontalPage>().apply {
            add(ExerciseHorizontalPage.BUTTONS)
            add(ExerciseHorizontalPage.INFO)
            if (showNotesPage) add(ExerciseHorizontalPage.NOTES)
            if (showPlatesPage) add(ExerciseHorizontalPage.PLATES)
            add(ExerciseHorizontalPage.EXERCISE_DETAIL)
            if (showRunningMapPage) add(ExerciseHorizontalPage.RUNNING_MAP)
            if (hasMuscleInfo) add(ExerciseHorizontalPage.MUSCLES)
            if (showProgressionComparisonPage) add(ExerciseHorizontalPage.PROGRESSION_COMPARISON)
            add(ExerciseHorizontalPage.EXERCISES)
            if (showMovementPage) add(ExerciseHorizontalPage.ANIMATION)
        }
    }

    val exerciseDetailPageIndex = remember(pageTypes) {
        pageTypes.indexOf(ExerciseHorizontalPage.EXERCISE_DETAIL)
    }
    val exercisesPageIndex = remember(pageTypes) {
        pageTypes.indexOf(ExerciseHorizontalPage.EXERCISES)
    }
    val platesPageIndex = remember(pageTypes) {
        pageTypes.indexOf(ExerciseHorizontalPage.PLATES)
    }
    val progressionPageIndex = remember(pageTypes) {
        pageTypes.indexOf(ExerciseHorizontalPage.PROGRESSION_COMPARISON)
    }

    val horizontalPagerState = rememberPagerState(
        initialPage = initialPageOverride?.coerceIn(0, (pageTypes.lastIndex).coerceAtLeast(0)) ?: exerciseDetailPageIndex,
        pageCount = { pageTypes.size }
    )
    val verticalPagerState = rememberVerticalPagerState(
        initialPage = if (previewPowerPage && powerPage != null) 1 else 0,
        pageCount = { if (powerPage != null) 2 else 1 },
    )
    LaunchedEffect(verticalPagerState.currentPage, powerPage != null) {
        viewModel.setExerciseTimerPageVisibility(powerPage == null || verticalPagerState.currentPage == 0)
    }

    LaunchedEffect(state.set.id) {
        val shouldForceDetailPage = initialPageOverride == null
        if (shouldForceDetailPage && horizontalPagerState.currentPage != exerciseDetailPageIndex) {
            horizontalPagerState.scrollToPage(exerciseDetailPageIndex)
        }
        isEditModeEnabled = false
        showEquipmentPicker = false
        showEquipmentConfirmation = false
        pendingEquipmentId = null
        shouldReturnToExerciseDetailPage = false
        if (showNextDialog) {
            viewModel.closeCustomDialog()
        }
    }

    LaunchedEffect(showEquipmentPicker, showEquipmentConfirmation) {
        if (showEquipmentPicker || showEquipmentConfirmation) {
            viewModel.setDimming(false)
        } else if (!showNextDialog) {
            viewModel.reEvaluateDimmingForCurrentState()
        }
    }

    val activeSupersetTimer by viewModel.activeSupersetTimer.collectAsState()
    var shouldResumeTimerAfterDialog by remember(state.set.id) { mutableStateOf(false) }

    val exerciseOrSupersetId = remember(state.exerciseId) {
        viewModel.supersetIdByExerciseId[state.exerciseId] ?: state.exerciseId
    }
    val isSuperset = remember(exerciseOrSupersetId) {
        viewModel.exercisesBySupersetId.containsKey(exerciseOrSupersetId)
    }
    var selectedExercise by remember(state.exerciseId) { mutableStateOf(exercise) }
    var selectedRestPageId by remember(state.exerciseId, state.set.id) { mutableStateOf<UUID?>(null) }
    LaunchedEffect(exercise) {
        if (selectedExercise.id == exercise.id) {
            selectedExercise = exercise
        }
    }

    LaunchedEffect(horizontalPagerState.currentPage) {
        viewModel.setExerciseDetailPageVisibility(
            horizontalPagerState.currentPage == exerciseDetailPageIndex
        )

        val isOnPlatesPage = platesPageIndex >= 0 && horizontalPagerState.currentPage == platesPageIndex
        if (showEquipmentPicker || showEquipmentConfirmation) {
            viewModel.setDimming(false)
        } else if (isOnPlatesPage) {
            viewModel.setDimming(false)
        } else {
            viewModel.reEvaluateDimmingForCurrentState()
        }

        if (horizontalPagerState.currentPage != exercisesPageIndex) {
            selectedExercise = exercise
            selectedRestPageId = null
        }

        if (horizontalPagerState.currentPage != exerciseDetailPageIndex) {
            isEditModeEnabled = false
        }
    }

    DisposableEffect(Unit) {
        onDispose {
            viewModel.setExerciseDetailPageVisibility(true)
            viewModel.setExerciseTimerPageVisibility(true)
        }
    }

    LaunchedEffect(shouldReturnToExerciseDetailPage, exerciseDetailPageIndex) {
        if (shouldReturnToExerciseDetailPage && exerciseDetailPageIndex >= 0) {
            horizontalPagerState.scrollToPage(exerciseDetailPageIndex)
            shouldReturnToExerciseDetailPage = false
        }
    }

    key(state.exerciseId to state.set.id) {
        val activeExerciseContext = buildLocalizedActiveExerciseContextLabel(
            context = context,
            setCounter = viewModel.getSetCounterForExercise(state.exerciseId, state),
            setCounterKind = displayCounterKindForSetState(state),
            hasWarmupSets = viewModel.hasWarmupSetsForExercise(state.exerciseId),
            unilateralSideIndex = viewModel.getUnilateralSideIndex(state),
            intraSetTotal = state.intraSetTotal,
            supersetRound = viewModel.getCurrentSupersetRound()?.let { currentRound ->
                val totalRounds = activeSupersetTimer
                    ?.takeIf { it.supersetId == viewModel.getCurrentSupersetId() }
                    ?.totalRounds
                if (totalRounds != null) "$currentRound/$totalRounds" else "$currentRound"
            },
        )
        @Composable
        fun ExerciseName(maxLines: Int) {
            val screenWidth = LocalConfiguration.current.screenWidthDp.dp
            val compact = screenWidth <= 200.dp
            val detail = maxLines == 2
            val titleInset = when {
                // Keep the title inside the narrow upper arc, including the parent inset.
                detail -> screenWidth * 0.215f - WorkoutPagerLayoutTokens.OverlayContentHorizontalPadding
                compact -> 45.dp
                else -> 50.dp
            }
            val titleStyle = when {
                maxLines == 1 -> MaterialTheme.typography.titleLarge
                screenWidth < 220.dp -> MaterialTheme.typography.titleSmall
                else -> MaterialTheme.typography.titleMedium
            }.copy(fontWeight = if (detail) FontWeight.Medium else FontWeight.SemiBold)
            val name = exercise.name.replace('\n', ' ')
            BoxWithConstraints(Modifier.fillMaxWidth().padding(horizontal = titleInset)) {
                FadingText(
                    text = name,
                    maxLines = maxLines,
                    modifier = Modifier.fillMaxWidth(),
                    style = if (detail) {
                        fittedSetTitleStyle(name, titleStyle, constraints.maxWidth)
                    } else titleStyle,
                    textAlign = TextAlign.Center,
                )
            }
        }
        val exerciseTitleComposable: @Composable () -> Unit = {
            Column(
                modifier = Modifier.fillMaxWidth(),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(2.5.dp),
            ) {
                ExerciseName(maxLines = 2)
                activeExerciseContext?.let { context ->
                    SeparatedText(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 30.dp),
                        text = context,
                        style = MaterialTheme.typography.bodyExtraSmall,
                        color = MaterialTheme.colorScheme.tertiaryContent,
                        textAlign = TextAlign.Center,
                    )
                }
            }
        }

        Box(modifier = Modifier.fillMaxSize()) {
            CustomHorizontalPager(
                modifier = Modifier.fillMaxSize().testTag("exercise-horizontal-pager"),
                pagerState = horizontalPagerState,
                userScrollEnabled = !isEditModeEnabled,
                animatePages = false,
                // Keep one neighbor composed at runtime to reduce page-switch jank on Wear devices.
                beyondViewportPageCount = if (isPreviewInspection && initialPageOverride != null) 0 else 1,
                movingPlaceholder = null,
                pageOverlay = { pageIndex ->
                    if (pageTypes[pageIndex].hostsWorkoutIndicators()) {
                        val overlayModifier = Modifier
                            .fillMaxSize()
                            .clipToBounds()
                        hearthRateChart(overlayModifier)
                        ExerciseIndicator(
                            viewModel = viewModel,
                            modifier = overlayModifier,
                            selectedExerciseId = selectedExercise.id
                        )
                    }
                }
            ) { pageIndex ->
                val basePageModifier = Modifier
                    .fillMaxSize()
                    .padding(WorkoutPagerPageSafeAreaPadding)
                // The circular mask belongs only to the page that hosts the indicator ring.
                // Other pages keep a plain rectangular clip so their content does not fade or
                // round at the screen edge.
                val pageModifier = basePageModifier.clipToBounds()
                when (pageTypes[pageIndex]) {
                    ExerciseHorizontalPage.BUTTONS -> {
                        ControlsPage(
                            updatedState = state,
                            viewModel = viewModel,
                            hapticsViewModel = hapticsViewModel,
                            navController = navController,
                            onBeforeGoHome = onBeforeGoHome,
                            canChangeEquipment = canChangeEquipment,
                            onChangeEquipmentClick = {
                                showEquipmentPicker = true
                            }
                        )
                    }

                    ExerciseHorizontalPage.PLATES -> {
                        if (equipment != null) {
                            Box(
                                modifier = Modifier
                                    .fillMaxSize()
                                    .padding(
                                        top = WorkoutPagerPageSafeAreaPadding.calculateTopPadding(),
                                        bottom = WorkoutPagerLayoutTokens.BottomIndicatorSpacing,
                                    )
                                    .clipToBounds()
                            ) {
                                PlatesPage(state, equipment, hapticsViewModel, viewModel)
                            }
                        }
                    }

                    ExerciseHorizontalPage.EXERCISE_DETAIL -> {
                        Box(modifier = pageModifier) {
                            var verticalIndicatorVisible by remember { mutableStateOf(true) }
                            LaunchedEffect(verticalPagerState.currentPage, verticalPagerState.isScrollInProgress, powerPage != null) {
                                verticalIndicatorVisible = true
                                if (!verticalPagerState.isScrollInProgress) {
                                    kotlinx.coroutines.delay(2_500)
                                    verticalIndicatorVisible = false
                                }
                            }
                            val verticalIndicatorAlpha by animateFloatAsState(
                                targetValue = if (verticalIndicatorVisible) 1f else 0f,
                                animationSpec = tween(250), label = "vertical_page_indicator",
                            )
                            VerticalPager(state = verticalPagerState, beyondViewportPageCount = 1,
                                userScrollEnabled = !isEditModeEnabled, modifier = Modifier.fillMaxSize().testTag("exercise-vertical-pager")) { page ->
                            if (page == 0) {
                            val visibleCue = (timedCue ?: resolveShortCue(exercise, state.set))
                                ?.takeIf { it.isNotBlank() && !isEditModeEnabled &&
                                    (exercise.exerciseType != ExerciseType.RUNNING || runStarted) }
                            SetPageLayout(visibleCue, hrBadgeHeight) {
                                ExerciseDetailContent(
                                    state = state,
                                    viewModel = viewModel,
                                    hapticsViewModel = hapticsViewModel,
                                    exerciseTitleComposable = exerciseTitleComposable,
                                    targetRepRange = buildTargetRepRange(exercise, state)
                                        .takeUnless { state.isWarmupSet },
                                    reserveCueSpace = visibleCue != null,
                                    previewRunTracker = previewRunTracker,
                                    onEditModeEnabled = { isEditModeEnabled = true },
                                    onEditModeDisabled = { isEditModeEnabled = false },
                                )
                            }
                            } else {
                                Box(Modifier.fillMaxSize().circleMask(radiusOffset = 16.dp, fadeWidth = 5.dp)) { powerPage?.invoke() }
                            }
                            }
                            if (powerPage != null) {
                                Column(Modifier.align(Alignment.CenterEnd).padding(end = 25.dp).alpha(verticalIndicatorAlpha),
                                    verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                    repeat(2) { index ->
                                        Box(Modifier.size(4.dp).background(
                                            if (verticalPagerState.currentPage == index) MaterialTheme.colorScheme.onSurface
                                            else MaterialTheme.colorScheme.onSurface.copy(alpha = 0.3f), CircleShape))
                                    }
                                }
                            }
                        }
                    }

                    ExerciseHorizontalPage.RUNNING_MAP -> {
                        // Subscribed here so only this page recomposes as the route grows.
                        val runningTracker by RunningTrackingService.state.collectAsState()
                        Box(modifier = pageModifier) {
                            RunningMapPage(
                                route = previewRunRoute ?: runningTracker.route,
                                modifier = Modifier.fillMaxSize(),
                            )
                        }
                    }

                    ExerciseHorizontalPage.ANIMATION -> {
                        Column(modifier = Modifier.fillMaxSize()) {
                            Box(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(
                                        top = WorkoutPagerPageSafeAreaPadding.calculateTopPadding(),
                                    )
                            ) {
                                ExerciseName(maxLines = 1)
                            }
                            Box(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .weight(1f)
                                    .padding(
                                        top = 5.dp,
                                        bottom = MovementViewportBottomSpacing,
                                    )
                                    .clipToBounds()
                            ) {
                                ExerciseAnimationPage(
                                    exercise = exercise,
                                    isActive = horizontalPagerState.currentPage == pageIndex &&
                                        !horizontalPagerState.isScrollInProgress,
                                    dragRotationHorizontalInset = MovementPagerGestureGutter,
                                    modifier = Modifier.fillMaxSize(),
                                )
                            }
                        }
                    }

                    ExerciseHorizontalPage.INFO -> {
                        val plateauReason = viewModel.plateauReasonByExerciseId[state.exerciseId]
                        val infoSections = remember(
                            exercise,
                            equipment,
                            accessoryEquipmentNames,
                            state,
                            isSuperset,
                            exerciseOrSupersetId,
                            plateauReason,
                            context,
                        ) {
                            buildExerciseInfoSections(
                                context = context,
                                exercise = exercise,
                                state = state,
                                equipmentName = equipment?.name,
                                accessoryEquipmentNames = accessoryEquipmentNames,
                                supersetExercises = if (isSuperset) {
                                    viewModel.exercisesBySupersetId[exerciseOrSupersetId].orEmpty()
                                } else {
                                    emptyList()
                                },
                                setCounter = viewModel.getSetCounterForExercise(state.exerciseId, state),
                                hasWarmupSets = viewModel.hasWarmupSetsForExercise(state.exerciseId),
                                unilateralSideIndex = viewModel.getUnilateralSideIndex(state),
                                plateauReason = plateauReason,
                            )
                        }
                        TitledLinesPage(modifier = Modifier.fillMaxSize(), sections = infoSections)
                    }

                    ExerciseHorizontalPage.MUSCLES -> {
                        Box(modifier = pageModifier) {
                            MusclesPage(exercise = exercise)
                        }
                    }

                    ExerciseHorizontalPage.PROGRESSION_COMPARISON -> {
                        val isProgressionPageVisible = showProgressionComparisonPage &&
                            horizontalPagerState.currentPage == progressionPageIndex &&
                            !horizontalPagerState.isScrollInProgress
                        Box(modifier = pageModifier) {
                            ProgressionComparisonPage(
                                viewModel = viewModel,
                                hapticsViewModel = hapticsViewModel,
                                exercise = exercise,
                                state = state,
                                isPageVisible = isProgressionPageVisible
                            )
                        }
                    }

                    ExerciseHorizontalPage.NOTES -> {
                        Box(modifier = Modifier.fillMaxSize().padding(
                            top = WorkoutPagerHeaderReservedHeight,
                            bottom = 20.dp,
                        ).clipToBounds()) {
                            TitledLinesPage(
                                modifier = Modifier.fillMaxSize(),
                                sections = listOf(TitledLinesSection(
                                    stringResource(R.string.wear_info_notes), listOf(fullNote),
                                    TitledLinesSectionPresentation.NOTE,
                                )),
                            )
                        }
                    }

                    ExerciseHorizontalPage.EXERCISES -> {
                        ExercisesPage(
                            selectedExercise = selectedExercise,
                            selectedRestPageId = selectedRestPageId,
                            workoutState = state,
                            viewModel = viewModel,
                            hapticsViewModel = hapticsViewModel,
                            currentExercise = exercise,
                            onPageSelected = { exerciseSelection, restPageId ->
                                selectedExercise = exerciseSelection
                                selectedRestPageId = restPageId
                            }
                        )
                    }
                }
            }

            PagerPrimaryPageBackHandler(
                pagerState = horizontalPagerState,
                primaryPageIndex = exerciseDetailPageIndex,
            )

            ExerciseEquipmentPickerOverlay(
                show = showEquipmentPicker,
                exerciseName = exercise.name,
                options = equipmentPickerOptions,
                onSelect = { selectedEquipmentId ->
                    pendingEquipmentId = selectedEquipmentId
                    showEquipmentPicker = false
                    showEquipmentConfirmation = true
                },
                onDismiss = {
                    showEquipmentPicker = false
                    pendingEquipmentId = null
                }
            )
        }

        CustomDialogYesOnLongPress(
            show = showEquipmentConfirmation,
            title = stringResource(R.string.wear_update_equipment_title),
            message = stringResource(R.string.wear_update_equipment_message),
            handleYesClick = {
                val selectedEquipmentId = pendingEquipmentId
                showEquipmentConfirmation = false
                pendingEquipmentId = null
                hapticsViewModel.doGentleVibration()
                coroutineScope.launch {
                    val updated = viewModel.updateExerciseEquipmentForCurrentWorkout(
                        exerciseId = state.exerciseId,
                        equipmentId = selectedEquipmentId
                    )
                    if (updated) {
                        shouldReturnToExerciseDetailPage = true
                    }
                }
            },
            handleNoClick = {
                showEquipmentConfirmation = false
                showEquipmentPicker = true
                hapticsViewModel.doGentleVibration()
            },
            onVisibilityChange = { isVisible ->
                if (isVisible) {
                    viewModel.setDimming(false)
                } else if (!showEquipmentPicker && !showNextDialog) {
                    viewModel.reEvaluateDimmingForCurrentState()
                }
            }
        )

        CustomDialogYesOnLongPress(
            show = showNextDialog,
            title = when {
                state.isCalibrationSet -> stringResource(R.string.wear_complete_calibration_set)
                state.isAutoRegulationWorkSet -> stringResource(R.string.wear_complete_set)
                state.intraSetTotal != null && state.intraSetCounter < state.intraSetTotal!! ->
                    stringResource(R.string.wear_switch_side)
                viewModel.getAllExerciseWorkoutStates(state.exerciseId).size == 1 ->
                    stringResource(R.string.wear_complete_exercise)
                else -> stringResource(R.string.wear_complete_set)
            },
            message = when {
                state.isCalibrationSet -> stringResource(R.string.wear_rate_rir_after_set)
                else -> stringResource(R.string.wear_proceed_prompt)
            },
            handleYesClick = {
                shouldResumeTimerAfterDialog = false

                hapticsViewModel.doGentleVibration()
                viewModel.storeConfirmedSet()

                when {
                    state.isAutoRegulationWorkSet -> {
                        viewModel.completeAutoRegulationSet()
                        viewModel.lightScreenUp()
                    }
                    state.isCalibrationSet -> {
                        viewModel.completeCalibrationSet()
                        viewModel.lightScreenUp()
                    }
                    else -> {
                        val isDone = viewModel.isNextStateCompleted()
                        if (isDone) {
                            // Advance to the completion screen immediately; its exit stays
                            // gated on the single session-keyed completion push settling.
                            viewModel.pushAndStoreWorkoutData(isDone = true, context = context)
                            viewModel.goToNextState()
                            viewModel.lightScreenUp()
                        } else {
                            viewModel.pushAndStoreWorkoutData(isDone = false, context = context) {
                                viewModel.goToNextState()
                                viewModel.lightScreenUp()
                            }
                        }
                }
                }

                viewModel.closeCustomDialog()
            },
            handleNoClick = {
                viewModel.closeCustomDialog()
                hapticsViewModel.doGentleVibration()
            },
            closeTimerInMillis = 5000,
            handleOnAutomaticClose = { viewModel.closeCustomDialog() },
            onVisibilityChange = { isVisible ->
                if (isVisible) {
                    if (state.set is TimedDurationSet || state.set is EnduranceSet) {
                        if (viewModel.workoutTimerService.isTimerRegistered(state.set.id)) {
                            viewModel.workoutTimerService.pauseTimer(state.set.id)
                            shouldResumeTimerAfterDialog = true
                        } else {
                            shouldResumeTimerAfterDialog = false
                        }
                    }
                    viewModel.setDimming(false)
                } else {
                    if (
                        shouldResumeTimerAfterDialog &&
                        !isPaused &&
                        (state.set is TimedDurationSet || state.set is EnduranceSet) &&
                        viewModel.workoutTimerService.isTimerRegistered(state.set.id)
                    ) {
                        viewModel.workoutTimerService.resumeTimer(state.set.id)
                    }
                    shouldResumeTimerAfterDialog = false
                    viewModel.reEvaluateDimmingForCurrentState()
                }
            }
        )
    }
}

internal enum class ExercisePreviewSetType {
    WEIGHT,
    BODY_WEIGHT,
    TIMED_DURATION,
    ENDURANCE,
    RUNNING
}

internal enum class ExercisePreviewPage {
    BUTTONS,
    INFO,
    NOTES,
    PLATES,
    DETAIL,
    RUNNING_MAP,
    ANIMATION,
    EXERCISES
}

internal data class ExercisePreviewScenario(
    val name: String,
    val setType: ExercisePreviewSetType,
    val progressionState: ProgressionState? = ProgressionState.PROGRESS,
    val isWarmupSet: Boolean = false,
    val isCalibrationSet: Boolean = false,
    val isAutoRegulationWorkSet: Boolean = false,
    val isUnilateral: Boolean = false,
    val repCountingMode: RepCountingMode = RepCountingMode.TOTAL,
    val intraSetCounter: UInt = 0u,
    val showConfirmationDialog: Boolean = false,
    val includeBarbellPage: Boolean = false,
    val includeTitledLinesPage: Boolean = false,
    val previewNotes: String? = null,
    val previewShortCue: String? = null,
    val includeMovementPage: Boolean = false,
    val includeSupersetMetadata: Boolean = false,
    val includePlateauWarning: Boolean = false,
    val previewSetCount: Int = 1,
    val includeAlternateExercise: Boolean = true,
    val openPage: ExercisePreviewPage? = null,
    val openPowerPage: Boolean = false,
    val openPageIndex: Int? = null,
    /**
     * Preview-only snapshot of a registered countdown timer: elapsed millis inside the
     * configured 60s timed set. Null means the set has not started. Keeping this in millis
     * (instead of a boolean) lets previews and E2E render several distinct, deterministic
     * progress fractions that the production timer service would produce.
     */
    val timedElapsedMillis: Int? = null,
    val enduranceOverLimit: Boolean = false,
    val liveEndurance: Boolean = false,
    val showTargetChip: Boolean = false,
    val calorieGoal: Double? = null,
    val weightedEffort: Boolean = false,
    /** Preview-only route; stands in for the live tracker so the map page can be inspected. */
    val previewRunRoute: List<RunningRoutePoint>? = null,
    val previewRunTracker: com.gabstra.myworkoutassistant.services.RunningTrackingState? = null,
)

internal data class ExercisePreviewFixture(
    val viewModel: AppViewModel,
    val state: WorkoutState.Set,
)

private fun ExercisePreviewScenario.hasPreviewBarbellEquipment(): Boolean =
    includeBarbellPage ||
        setType == ExercisePreviewSetType.BODY_WEIGHT ||
        setType == ExercisePreviewSetType.WEIGHT

private fun ExercisePreviewScenario.resolveOpenPageIndex(): Int? {
    val requestedPage = openPage ?: return openPageIndex
    val pages = mutableListOf(ExercisePreviewPage.BUTTONS)

    pages.add(ExercisePreviewPage.INFO)
    if (includeTitledLinesPage || !previewNotes.isNullOrEmpty()) pages.add(ExercisePreviewPage.NOTES)
    if (hasPreviewBarbellEquipment()) {
        pages.add(ExercisePreviewPage.PLATES)
    }
    pages.add(ExercisePreviewPage.DETAIL)
    if (previewRunRoute != null) {
        pages.add(ExercisePreviewPage.RUNNING_MAP)
    }
    pages.add(ExercisePreviewPage.EXERCISES)
    if (includeMovementPage) {
        pages.add(ExercisePreviewPage.ANIMATION)
    }

    return pages.indexOf(requestedPage)
        .takeIf { it >= 0 }
        ?: pages.indexOf(ExercisePreviewPage.DETAIL).takeIf { it >= 0 }
}

/**
 * Preview-only [AppViewModel] that keeps the custom dialog open from the first composition.
 *
 * ExerciseScreen resets the dialog on its set-keyed [LaunchedEffect]; production opens dialogs in
 * response to a user action after that reset, but a static preview fixture must already be open
 * when the first frame is captured. Overriding only the exposed flow keeps the production
 * composable and its real [WorkoutState.Set] flags intact without fabricating dialog content.
 */
private class ExercisePreviewAppViewModel(
    initialCustomDialogOpen: Boolean,
) : AppViewModel() {
    private val previewCustomDialogOpen = MutableStateFlow(initialCustomDialogOpen)
    override val isCustomDialogOpen = previewCustomDialogOpen
}

internal fun buildExercisePreviewFixture(scenario: ExercisePreviewScenario): ExercisePreviewFixture {
    val viewModel = if (scenario.showConfirmationDialog) {
        ExercisePreviewAppViewModel(initialCustomDialogOpen = true)
    } else {
        AppViewModel()
    }
    val now = PREVIEW_FIXED_NOW
    val mainExerciseId = UUID.fromString("10000000-0000-0000-0000-000000000001")
    val altExerciseId = UUID.fromString("10000000-0000-0000-0000-000000000002")
    val barbellId = UUID.fromString("10000000-0000-0000-0000-000000000101")
    val accessoryId = UUID.fromString("10000000-0000-0000-0000-000000000201")
    val previewBarbell = Barbell(
        id = barbellId,
        name = "Olympic Barbell",
        availablePlates = listOf(Plate(20.0, 40.0), Plate(10.0, 30.0), Plate(5.0, 20.0), Plate(2.5, 15.0)),
        sleeveLength = 200,
        barWeight = 20.0
    )

    val mainSet = when (scenario.setType) {
        ExercisePreviewSetType.WEIGHT -> WeightSet(
            id = UUID.fromString("20000000-0000-0000-0000-000000000001"),
            reps = 8,
            weight = 80.0,
            subCategory = if (scenario.isWarmupSet) SetSubCategory.WarmupSet else SetSubCategory.WorkSet
        )
        ExercisePreviewSetType.BODY_WEIGHT -> BodyWeightSet(
            id = UUID.fromString("20000000-0000-0000-0000-000000000002"),
            reps = 12,
            additionalWeight = 20.0,
            subCategory = if (scenario.isWarmupSet) SetSubCategory.WarmupSet else SetSubCategory.WorkSet
        )
        ExercisePreviewSetType.TIMED_DURATION -> TimedDurationSet(
            id = UUID.fromString("20000000-0000-0000-0000-000000000003"),
            timeInMillis = 60_000,
            autoStart = false,
            autoStop = true
        )
        ExercisePreviewSetType.ENDURANCE -> if (scenario.weightedEffort) WeightedEffortSet(
            id = UUID.fromString("20000000-0000-0000-0000-000000000006"),
            timeInMillis = 45_000,
            targetWeight = 20.0,
            targetDistanceMeters = 50.0,
            autoStart = false,
        ) else EnduranceSet(
            id = UUID.fromString("20000000-0000-0000-0000-000000000004"),
            timeInMillis = if (scenario.liveEndurance) 1_800_000 else 45_000,
            autoStart = false,
            autoStop = !scenario.enduranceOverLimit,
            targetCalories = scenario.calorieGoal,
        )
        ExercisePreviewSetType.RUNNING -> EnduranceSet(
            id = UUID.fromString("20000000-0000-0000-0000-000000000005"),
            timeInMillis = 0,
            autoStart = false,
            autoStop = false,
        )
    }
    val mainSets = buildList {
        add(mainSet)
        repeat((scenario.previewSetCount - 1).coerceAtLeast(0)) { extraIndex ->
            val id = UUID.fromString("20000000-0000-0000-0000-${(100 + extraIndex).toString().padStart(12, '0')}")
            add(
                when (scenario.setType) {
                    ExercisePreviewSetType.WEIGHT -> WeightSet(
                        id = id,
                        reps = 8,
                        weight = 80.0 + extraIndex + 1,
                        subCategory = if (scenario.isWarmupSet) SetSubCategory.WarmupSet else SetSubCategory.WorkSet
                    )
                    ExercisePreviewSetType.BODY_WEIGHT -> BodyWeightSet(
                        id = id,
                        reps = 12,
                        additionalWeight = 20.0 + extraIndex + 1,
                        subCategory = if (scenario.isWarmupSet) SetSubCategory.WarmupSet else SetSubCategory.WorkSet
                    )
                    ExercisePreviewSetType.TIMED_DURATION -> TimedDurationSet(
                        id = id,
                        timeInMillis = 60_000,
                        autoStart = false,
                        autoStop = true
                    )
                    ExercisePreviewSetType.ENDURANCE -> EnduranceSet(
                        id = id,
                        timeInMillis = 45_000,
                        autoStart = false,
                        autoStop = !scenario.enduranceOverLimit
                    )
                    ExercisePreviewSetType.RUNNING -> EnduranceSet(
                        id = id,
                        timeInMillis = 0,
                        autoStart = false,
                        autoStop = false,
                    )
                }
            )
        }
    }

    // Preview-only: build the real production plate plan for the weight fixtures so the
    // in-context Plates page renders instead of its null-result "not available" fallback.
    // The plan starts from an empty sleeve, so the guide shows the actual 80 kg stack
    // (20 kg bar + 20 kg + 10 kg per side) derived from the same equipment inventory.
    val previewPlateChangeResult = if (scenario.setType == ExercisePreviewSetType.WEIGHT) {
        buildPreviewPlateChangeResult(
            barbell = previewBarbell,
            targetWeight = (mainSet as WeightSet).weight,
        )
    } else {
        null
    }

    val mainExercise = Exercise(
        id = mainExerciseId,
        repCountingMode = scenario.repCountingMode,
        enabled = true,
        name = when {
            scenario.liveEndurance -> "Main Set"
            scenario.weightedEffort -> "Farmer’s Carry"
            scenario.setType == ExercisePreviewSetType.RUNNING -> "Easy Run"
            scenario.repCountingMode == RepCountingMode.PER_SIDE && scenario.setType == ExercisePreviewSetType.WEIGHT ->
                "Alternating Dumbbell Hammer Curl"
            scenario.repCountingMode == RepCountingMode.PER_SIDE -> "Alternating Lunge"
            else -> "Preview Exercise LONG EXTREMELY LONG "
        },
        notes = scenario.previewNotes ?: if (scenario.includeTitledLinesPage) "Keep elbows tucked and brace core." else "",
        shortCue = scenario.previewShortCue,
        sets = mainSets,
        exerciseType = when (scenario.setType) {
            ExercisePreviewSetType.WEIGHT, ExercisePreviewSetType.TIMED_DURATION, ExercisePreviewSetType.ENDURANCE -> ExerciseType.WEIGHT
            ExercisePreviewSetType.BODY_WEIGHT -> ExerciseType.BODY_WEIGHT
            ExercisePreviewSetType.RUNNING -> ExerciseType.RUNNING
        },
        minReps = 6,
        maxReps = 12,
        lowerBoundMaxHRPercent = null,
        upperBoundMaxHRPercent = null,
        equipmentId = if (scenario.hasPreviewBarbellEquipment()) {
            barbellId
        } else {
            null
        },
        bodyWeightPercentage = if (scenario.setType == ExercisePreviewSetType.BODY_WEIGHT) 1.0 else null,
        keepScreenOn = false,
        showCountDownTimer = false,
        runningPrescription = if (scenario.setType == ExercisePreviewSetType.RUNNING) {
            RunningPrescription(
                environment = RunningEnvironment.OUTDOOR,
                targetType = RunningTargetType.DISTANCE,
                targetValue = 5_000.0,
            )
        } else {
            null
        },
        requiredAccessoryEquipmentIds = if (scenario.includeTitledLinesPage) listOf(accessoryId) else emptyList(),
        requiresLoadCalibration = false,
        movementRef = if (scenario.includeMovementPage) {
            ExerciseMovementRef(
                movementId = "preview-movement",
                contentHash = "preview",
            )
        } else {
            null
        }
    )
    val altExercise = Exercise(
        id = altExerciseId,
        enabled = true,
        name = "Next Exercise",
        notes = "",
        sets = listOf(WeightSet(UUID.fromString("20000000-0000-0000-0000-000000000009"), reps = 10, weight = 50.0)),
        exerciseType = ExerciseType.WEIGHT,
        minReps = 8,
        maxReps = 12,
        lowerBoundMaxHRPercent = null,
        upperBoundMaxHRPercent = null,
        equipmentId = null,
        bodyWeightPercentage = null
    )
    val supersetPartnerExercise = Exercise(
        id = UUID.fromString("10000000-0000-0000-0000-000000000003"),
        enabled = true,
        name = "Superset Partner",
        notes = "",
        sets = listOf(WeightSet(UUID.fromString("20000000-0000-0000-0000-000000000010"), reps = 10, weight = 50.0)),
        exerciseType = ExerciseType.WEIGHT,
        minReps = 8,
        maxReps = 12,
        lowerBoundMaxHRPercent = null,
        upperBoundMaxHRPercent = null,
        equipmentId = null,
        bodyWeightPercentage = null
    )

    val state = WorkoutState.Set(
        exerciseId = mainExerciseId,
        set = mainSet,
        setIndex = 0u,
        previousSetData = when (scenario.setType) {
            ExercisePreviewSetType.WEIGHT -> WeightSetData(8, 75.0, 600.0)
            ExercisePreviewSetType.BODY_WEIGHT -> BodyWeightSetData(10, 15.0, 75.0, 900.0)
            ExercisePreviewSetType.TIMED_DURATION -> TimedDurationSetData(60_000, 60_000, autoStart = false, autoStop = true)
            ExercisePreviewSetType.ENDURANCE -> EnduranceSetData(45_000, 10_000, autoStart = false, autoStop = !scenario.enduranceOverLimit)
            ExercisePreviewSetType.RUNNING -> EnduranceSetData(45_000, 0, autoStart = false, autoStop = false)
        },
        currentSetDataState = mutableStateOf(
            when (scenario.setType) {
                ExercisePreviewSetType.WEIGHT -> WeightSetData(
                    actualReps = 8,
                    actualWeight = 80.0,
                    volume = 640.0,
                    subCategory = if (scenario.isWarmupSet) SetSubCategory.WarmupSet else SetSubCategory.WorkSet
                )
                ExercisePreviewSetType.BODY_WEIGHT -> BodyWeightSetData(
                    actualReps = 12,
                    additionalWeight = 20.0,
                    relativeBodyWeightInKg = 75.0,
                    volume = 1_140.0,
                    subCategory = if (scenario.isWarmupSet) SetSubCategory.WarmupSet else SetSubCategory.WorkSet
                )
                ExercisePreviewSetType.TIMED_DURATION -> {
                    val remaining = scenario.timedElapsedMillis
                        ?.let { (60_000 - it).coerceIn(0, 60_000) }
                        ?: 60_000
                    TimedDurationSetData(60_000, remaining, autoStart = false, autoStop = true)
                }
                ExercisePreviewSetType.ENDURANCE -> {
                    if (mainSet is WeightedEffortSet) {
                        EnduranceSetData(45_000, 0, autoStart = false, autoStop = false, actualWeight = mainSet.targetWeight)
                    } else if (scenario.liveEndurance) {
                        EnduranceSetData(1_800_000, 782_000, autoStart = false, autoStop = true)
                    } else if (scenario.enduranceOverLimit) {
                        // Count-up timer has reached its 45s target with autoStop off: over limit
                        // but still accruing elapsed time.
                        EnduranceSetData(45_000, 45_000, autoStart = false, autoStop = false)
                    } else {
                        EnduranceSetData(45_000, 12_000, autoStart = false, autoStop = true)
                    }
                }
                ExercisePreviewSetType.RUNNING -> EnduranceSetData(45_000, 0, autoStart = false, autoStop = false)
            }
        ),
        historicalSetData = when (scenario.setType) {
            ExercisePreviewSetType.WEIGHT -> WeightSetData(8, 75.0, 600.0)
            ExercisePreviewSetType.BODY_WEIGHT -> BodyWeightSetData(10, 15.0, 75.0, 900.0)
            ExercisePreviewSetType.TIMED_DURATION -> TimedDurationSetData(60_000, 60_000, autoStart = false, autoStop = true)
            ExercisePreviewSetType.ENDURANCE -> EnduranceSetData(45_000, 10_000, autoStart = false, autoStop = !scenario.enduranceOverLimit)
            ExercisePreviewSetType.RUNNING -> EnduranceSetData(45_000, 0, autoStart = false, autoStop = false)
        },
        hasNoHistory = false,
        startTime = when {
            scenario.timedElapsedMillis != null ->
                now.minusNanos(scenario.timedElapsedMillis.toLong() * 1_000_000L)
            scenario.liveEndurance -> now.minusSeconds(782)
            scenario.enduranceOverLimit -> now.minusSeconds(45)
            else -> null
        },
        skipped = false,
        currentBodyWeight = 75.0,
        streak = 1,
        progressionState = scenario.progressionState,
        isWarmupSet = scenario.isWarmupSet,
        equipmentId = mainExercise.equipmentId,
        isUnilateral = scenario.isUnilateral,
        intraSetTotal = if (scenario.isUnilateral) 2u else null,
        intraSetCounter = if (scenario.isUnilateral) scenario.intraSetCounter else 0u,
        isCalibrationSet = scenario.isCalibrationSet,
        isAutoRegulationWorkSet = scenario.isAutoRegulationWorkSet,
        plateChangeResult = previewPlateChangeResult
    )
    val altState = WorkoutState.Set(
        exerciseId = altExerciseId,
        set = altExercise.sets.first(),
        setIndex = 0u,
        previousSetData = WeightSetData(10, 50.0, 500.0),
        currentSetDataState = mutableStateOf(WeightSetData(10, 50.0, 500.0)),
        historicalSetData = WeightSetData(10, 50.0, 500.0),
        hasNoHistory = false,
        startTime = null,
        skipped = false,
        currentBodyWeight = 75.0,
        streak = 0,
        progressionState = null,
        isWarmupSet = false,
        equipmentId = null
    )
    val extraMainSetStates = mainSets.drop(1).mapIndexed { index, set ->
        state.copy(
            set = set,
            setIndex = (index + 1).toUInt(),
            currentSetDataState = mutableStateOf(state.currentSetData),
            startTime = null,
            intraSetCounter = 0u
        )
    }

    val workoutStates = listOf(state) + extraMainSetStates + listOfNotNull(altState.takeIf { scenario.includeAlternateExercise })
    val stateMachine = createPreviewWorkoutStateMachine(
        states = workoutStates,
        timeProvider = { now },
    )
    val supersetId = UUID.fromString("10000000-0000-0000-0000-000000000301")

    viewModel.exercisesById = buildMap {
        put(mainExercise.id, mainExercise)
        put(altExercise.id, altExercise)
        if (scenario.includeSupersetMetadata) {
            put(supersetPartnerExercise.id, supersetPartnerExercise)
        }
    }
    viewModel.supersetIdByExerciseId = if (scenario.includeSupersetMetadata) {
        mapOf(
            mainExercise.id to supersetId,
            supersetPartnerExercise.id to supersetId
        )
    } else {
        emptyMap()
    }
    viewModel.exercisesBySupersetId = if (scenario.includeSupersetMetadata) {
        mapOf(supersetId to listOf(mainExercise, supersetPartnerExercise))
    } else {
        emptyMap()
    }
    if (scenario.includePlateauWarning) {
        viewModel.plateauReasonByExerciseId[mainExercise.id] = PlateauReason(
            windowSessionCount = 3,
            sessions = listOf(
                PlateauSessionReason(1, 100.0, 8),
                PlateauSessionReason(2, 100.0, 8),
                PlateauSessionReason(3, 100.0, 8)
            )
        )
    }

    val equipments = mutableListOf<com.gabstra.myworkoutassistant.shared.equipments.WeightLoadedEquipment>()
    if (mainExercise.equipmentId == barbellId) {
        equipments += previewBarbell
    }

    viewModel.workoutStore = viewModel.workoutStore.copy(
        equipments = equipments,
        accessoryEquipments = if (scenario.includeTitledLinesPage) {
            listOf(AccessoryEquipment(accessoryId, "Lifting Straps"))
        } else {
            emptyList()
        }
    )

    setFieldValue(viewModel, "stateMachine", stateMachine)
    setCurrentWorkoutState(viewModel, state)

    // Keep previews deterministic and avoid background timer side effects.
    if (
        scenario.setType == ExercisePreviewSetType.TIMED_DURATION ||
        scenario.setType == ExercisePreviewSetType.ENDURANCE ||
        scenario.setType == ExercisePreviewSetType.RUNNING
    ) {
        viewModel.pauseWorkout()
    }

    // A live set always reaches the screens through a registered timer, so seed the same
    // production TimerUiState snapshot instead of relying on screen-local fallback values.
    // This is injected into the preview-only view model; the workout stays paused, so the
    // snapshot is frozen at the requested elapsed fraction and captures stay deterministic.
    installPreviewTimerUiState(viewModel, state, scenario)

    return ExercisePreviewFixture(viewModel = viewModel, state = state)
}

/**
 * Builds the same production [PlateCalculator] result a live weight set would carry. Returns null
 * only when the inventory cannot represent the target, which keeps the preview honest instead of
 * fabricating a plate stack the app could not actually load.
 */
private fun buildPreviewPlateChangeResult(
    barbell: Barbell,
    targetWeight: Double,
): PlateCalculator.Companion.PlateChangeResult? = runCatching {
    PlateCalculator.calculatePlateChanges(
        availablePlates = barbell.availablePlates.map { it.weight },
        sets = listOf(targetWeight),
        barWeight = barbell.barWeight,
    ).single()
}.getOrNull()

/**
 * Seeds the preview-only [AppViewModel]'s timer service with the [WorkoutTimerService.TimerUiState]
 * a live set would publish at the requested elapsed fraction. The workout remains paused, so the
 * snapshot never advances and no production timer lifecycle is started by the fixture.
 */
private fun installPreviewTimerUiState(
    viewModel: AppViewModel,
    state: WorkoutState.Set,
    scenario: ExercisePreviewScenario,
) {
    val uiState = when (val setData = state.currentSetData) {
        is TimedDurationSetData -> scenario.timedElapsedMillis?.let {
            WorkoutTimerService.TimerUiState(
                setId = state.set.id,
                timerType = WorkoutTimerService.TimerType.TIMED_DURATION_SET,
                displaySeconds = setData.endTimer / 1000,
                displayMillis = setData.endTimer,
                startValue = setData.startTimer,
                isRunning = true,
            )
        }
        is EnduranceSetData -> if (scenario.enduranceOverLimit || scenario.liveEndurance) {
            WorkoutTimerService.TimerUiState(
                setId = state.set.id,
                timerType = WorkoutTimerService.TimerType.ENDURANCE_SET,
                displaySeconds = setData.endTimer / 1000,
                displayMillis = setData.endTimer,
                startValue = setData.startTimer,
                isRunning = true,
            )
        } else {
            null
        }
        else -> null
    } ?: return

    val field = findFieldRecursively(
        viewModel.workoutTimerService::class.java,
        "_timerUiStates",
    ) ?: return
    field.isAccessible = true
    @Suppress("UNCHECKED_CAST")
    val timerUiStates = field.get(viewModel.workoutTimerService)
        as? MutableStateFlow<Map<UUID, WorkoutTimerService.TimerUiState>>
        ?: return
    timerUiStates.value = timerUiStates.value + (uiState.setId to uiState)
}

internal fun setCurrentWorkoutState(viewModel: AppViewModel, state: WorkoutState) {
    val field = findFieldRecursively(viewModel::class.java, "_workoutState") ?: return
    field.isAccessible = true
    val flow = field.get(viewModel) as? MutableStateFlow<WorkoutState> ?: return
    flow.value = state
}

internal fun setFieldValue(target: Any, fieldName: String, value: Any?) {
    val field = findFieldRecursively(target::class.java, fieldName) ?: return
    field.isAccessible = true
    field.set(target, value)
}

internal fun findFieldRecursively(clazz: Class<*>, fieldName: String): Field? {
    var current: Class<*>? = clazz
    while (current != null) {
        current.declaredFields.firstOrNull { it.name == fieldName }?.let { return it }
        current = current.superclass
    }
    return null
}

@Composable
internal fun ExerciseScreenPreviewScenario(
    scenario: ExercisePreviewScenario,
    modifier: Modifier = Modifier,
    timedCue: String? = null,
    powerPage: (@Composable () -> Unit)? = null,
    includeWorkoutHeader: Boolean = false,
) {
    MyWorkoutAssistantTheme {
        ExerciseScreenPreviewScenarioContent(
            scenario = scenario,
            modifier = modifier,
            timedCue = timedCue,
            powerPage = powerPage,
            includeWorkoutHeader = includeWorkoutHeader,
        )
    }
}

@Composable
private fun ExerciseScreenPreviewScenarioContent(
    scenario: ExercisePreviewScenario,
    modifier: Modifier = Modifier,
    timedCue: String? = null,
    powerPage: (@Composable () -> Unit)? = null,
    includeWorkoutHeader: Boolean = false,
) {
    val fixture = remember(scenario) { buildExercisePreviewFixture(scenario) }
    var hrBadgeHeight by remember(scenario) { mutableStateOf(0.dp) }
    val badgeDensity = LocalDensity.current
    val context = LocalContext.current
    val navController = remember(context) { NavController(context) }
    val hapticsViewModel = remember(context) { HapticsViewModel(context, HapticsHelper(context)) }
    val topOverlayController = rememberTopOverlayController()

    DisposableEffect(fixture.viewModel) {
        onDispose {
            fixture.viewModel.workoutTimerService.unregisterAll()
        }
    }

    CompositionLocalProvider(
        LocalTopOverlayController provides topOverlayController,
        LocalPreviewCalories provides if (scenario.liveEndurance) 245 else null,
    ) {
        Box(
            modifier = modifier.background(MaterialTheme.colorScheme.background)
        ) {
            ExerciseScreen(
                viewModel = fixture.viewModel,
                hrBadgeHeight = hrBadgeHeight,
                hapticsViewModel = hapticsViewModel,
                state = fixture.state,
                hearthRateChart = { modifier ->
                    HeartRateCircularChart(
                        modifier = modifier,
                        appViewModel = fixture.viewModel,
                        hapticsViewModel = hapticsViewModel,
                        hr = if (scenario.liveEndurance) 152 else 140,
                        age = 30,
                        measuredMaxHeartRate = null,
                        restingHeartRate = null,
                        lowerBoundMaxHRPercent = if (scenario.liveEndurance) 60f else null,
                        upperBoundMaxHRPercent = if (scenario.liveEndurance) 70f else null
                    )
                },
                navController = navController,
                initialPageOverride = scenario.resolveOpenPageIndex(),
                previewPowerPage = scenario.openPowerPage,
                previewRunRoute = scenario.previewRunRoute,
                previewRunTracker = scenario.previewRunTracker,
                timedCue = timedCue,
                powerPage = powerPage,
            )
            if (includeWorkoutHeader || scenario.liveEndurance) {
                WorkoutStateHeader(
                    modifier = Modifier.align(Alignment.TopCenter).height(WorkoutPagerHeaderReservedHeight)
                        .padding(top = WorkoutPagerLayoutTokens.WorkoutHeaderTopPadding + 2.5.dp),
                    workoutState = fixture.state,
                    viewModel = fixture.viewModel,
                    hapticsViewModel = hapticsViewModel,
                )
            }
            if (scenario.showTargetChip) {
                HrStatusBadge(
                    HeartRateStatus.HIGHER_THAN_TARGET,
                    Modifier.onSizeChanged { hrBadgeHeight = with(badgeDensity) { it.height.toDp() } },
                )
            }
        }
    }
}

internal val liveEnduranceScenario = ExercisePreviewScenario(
    name = "live_endurance",
    setType = ExercisePreviewSetType.ENDURANCE,
    liveEndurance = true,
    showTargetChip = true,
    includeAlternateExercise = false,
    openPage = ExercisePreviewPage.DETAIL,
)

internal val noTargetScenario = liveEnduranceScenario.copy(
    name = "no_target_chip",
    showTargetChip = false,
)

@Preview(name = "Live endurance without warning", device = WearPreviewDevices.GALAXY_WATCH4_40MM, locale = "it")
@Composable
private fun NoTargetChipPreview() = ExerciseScreenPreviewScenario(noTargetScenario)

internal val fullEnduranceScenario = liveEnduranceScenario.copy(
    name = "full_endurance",
    previewShortCue = "Keep a steady pace",
    previewNotes = "Maintain a steady cadence. Keep your shoulders relaxed and breathe evenly.",
    calorieGoal = 350.0,
)

@Preview(name = "Live endurance", device = WearPreviewDevices.GALAXY_WATCH4_40MM, locale = "it")
@Composable
private fun LiveEndurancePreview() = ExerciseScreenPreviewScenario(liveEnduranceScenario)

@Preview(name = "Endurance with cue and goal", device = WearPreviewDevices.GALAXY_WATCH4_40MM, locale = "it")
@Preview(name = "Endurance with cue and goal", device = WearPreviewDevices.GALAXY_WATCH7_44MM, locale = "it")
@Composable
private fun FullEndurancePreview() = ExerciseScreenPreviewScenario(fullEnduranceScenario)

@Preview(name = "Endurance notes", device = WearPreviewDevices.GALAXY_WATCH4_40MM, locale = "it")
@Composable
private fun EnduranceNotesPreview() =
    ExerciseScreenPreviewScenario(fullEnduranceScenario.copy(openPage = ExercisePreviewPage.NOTES, showTargetChip = false))

@Preview(
    name = "Weight Work Set Inline Delta [Watch4 40mm]",
    group = "ExerciseScreen/Deltas",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Weight Work Set Inline Delta [Watch7 44mm]",
    group = "ExerciseScreen/Deltas",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExerciseScreenPreviewWeightInlineDelta() {
    ExerciseScreenPreviewScenario(
        ExercisePreviewScenario(
            name = "weight_inline_delta",
            setType = ExercisePreviewSetType.WEIGHT,
        )
    )
}

@Preview(
    name = "Weight Work Set [Watch4 40mm]",
    group = "ExerciseScreen/States",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Weight Work Set [Watch7 44mm]",
    group = "ExerciseScreen/States",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExerciseScreenPreviewWeightWorkSet() {
    ExerciseScreenPreviewScenario(
        ExercisePreviewScenario(
            name = "weight_work",
            setType = ExercisePreviewSetType.WEIGHT
        )
    )
}

@Preview(
    name = "Alternating Detail [Watch4 40mm]",
    group = "ExerciseScreen/States",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Alternating Detail [Watch7 44mm]",
    group = "ExerciseScreen/States",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExerciseScreenPreviewAlternatingDetail() {
    ExerciseScreenPreviewScenario(
        ExercisePreviewScenario(
            name = "alternating_detail",
            repCountingMode = RepCountingMode.PER_SIDE,
            setType = ExercisePreviewSetType.WEIGHT
        )
    )
}

@Preview(
    name = "Alternating Body [Watch4 40mm]",
    group = "ExerciseScreen/States",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Alternating Body [Watch7 44mm]",
    group = "ExerciseScreen/States",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExerciseScreenPreviewAlternatingBody() {
    ExerciseScreenPreviewScenario(
        ExercisePreviewScenario(
            name = "alternating_body",
            repCountingMode = RepCountingMode.PER_SIDE,
            setType = ExercisePreviewSetType.BODY_WEIGHT
        )
    )
}

@Preview(
    name = "Running Set [Watch4 40mm]",
    group = "ExerciseScreen/States",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Running Set [Watch7 44mm]",
    group = "ExerciseScreen/States",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExerciseScreenPreviewRunningSet() {
    ExerciseScreenPreviewScenario(
        ExercisePreviewScenario(
            name = "running_set",
            setType = ExercisePreviewSetType.RUNNING,
            openPage = ExercisePreviewPage.DETAIL,
        )
    )
}

@Preview(
    name = "Running Active [Watch4 40mm]",
    group = "ExerciseScreen/States",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Running Active [Watch7 44mm]",
    group = "ExerciseScreen/States",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExerciseScreenPreviewRunningActive() {
    ExerciseScreenPreviewScenario(
        ExercisePreviewScenario(
            name = "running_active",
            previewRunTracker = com.gabstra.myworkoutassistant.services.RunningTrackingState(
                running = true,
                elapsedTimeMillis = 332_000L,
                distanceMeters = 1_080.0,
                locationAvailable = true,
            ),
            setType = ExercisePreviewSetType.RUNNING,
            openPage = ExercisePreviewPage.DETAIL,
        )
    )
}

@Preview(
    name = "Running Set Map Page [Watch4 40mm]",
    group = "ExerciseScreen/States",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Running Set Map Page [Watch7 44mm]",
    group = "ExerciseScreen/States",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExerciseScreenPreviewRunningMap() {
    ExerciseScreenPreviewScenario(
        ExercisePreviewScenario(
            name = "running_map",
            setType = ExercisePreviewSetType.RUNNING,
            openPage = ExercisePreviewPage.RUNNING_MAP,
            previewRunRoute = PREVIEW_RUN_ROUTE,
        )
    )
}

@Preview(
    name = "Weight Warm-up Set [Watch4 40mm]",
    group = "ExerciseScreen/States",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Weight Warm-up Set [Watch7 44mm]",
    group = "ExerciseScreen/States",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExerciseScreenPreviewWeightWarmup() {
    ExerciseScreenPreviewScenario(
        ExercisePreviewScenario(
            name = "weight_warmup",
            setType = ExercisePreviewSetType.WEIGHT,
            isWarmupSet = true
        )
    )
}

@Preview(
    name = "Weight Retry Set [Watch4 40mm]",
    group = "ExerciseScreen/States",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Weight Retry Set [Watch7 44mm]",
    group = "ExerciseScreen/States",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExerciseScreenPreviewWeightRetry() {
    ExerciseScreenPreviewScenario(
        ExercisePreviewScenario(
            name = "weight_retry",
            setType = ExercisePreviewSetType.WEIGHT,
            progressionState = ProgressionState.RETRY
        )
    )
}

@Preview(
    name = "Weight Deload Set [Watch4 40mm]",
    group = "ExerciseScreen/States",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Weight Deload Set [Watch7 44mm]",
    group = "ExerciseScreen/States",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExerciseScreenPreviewWeightDeload() {
    ExerciseScreenPreviewScenario(
        ExercisePreviewScenario(
            name = "weight_deload",
            setType = ExercisePreviewSetType.WEIGHT,
            progressionState = ProgressionState.DELOAD
        )
    )
}

@Preview(
    name = "Calibration Confirmation Dialog [Watch4 40mm]",
    group = "ExerciseScreen/Dialog",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Calibration Confirmation Dialog [Watch7 44mm]",
    group = "ExerciseScreen/Dialog",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExerciseScreenPreviewCalibrationDialog() {
    ExerciseScreenPreviewScenario(
        ExercisePreviewScenario(
            name = "calibration_dialog",
            setType = ExercisePreviewSetType.WEIGHT,
            isCalibrationSet = true,
            showConfirmationDialog = true
        )
    )
}

@Preview(
    name = "Auto-Regulation Confirmation Dialog [Watch4 40mm]",
    group = "ExerciseScreen/Dialog",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Auto-Regulation Confirmation Dialog [Watch7 44mm]",
    group = "ExerciseScreen/Dialog",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExerciseScreenPreviewAutoRegulationDialog() {
    ExerciseScreenPreviewScenario(
        ExercisePreviewScenario(
            name = "auto_reg_dialog",
            setType = ExercisePreviewSetType.WEIGHT,
            isAutoRegulationWorkSet = true,
            showConfirmationDialog = true
        )
    )
}

@Preview(
    name = "Unilateral Switch Side Dialog [Watch4 40mm]",
    group = "ExerciseScreen/Dialog",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Unilateral Switch Side Dialog [Watch7 44mm]",
    group = "ExerciseScreen/Dialog",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExerciseScreenPreviewUnilateralDialog() {
    ExerciseScreenPreviewScenario(
        ExercisePreviewScenario(
            name = "unilateral_dialog",
            setType = ExercisePreviewSetType.WEIGHT,
            isUnilateral = true,
            intraSetCounter = 0u,
            showConfirmationDialog = true
        )
    )
}

@Preview(
    name = "Body Weight Work Set Inline Delta [Watch4 40mm]",
    group = "ExerciseScreen/Deltas",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Body Weight Work Set Inline Delta [Watch7 44mm]",
    group = "ExerciseScreen/Deltas",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExerciseScreenPreviewBodyWeightInlineDelta() {
    ExerciseScreenPreviewScenario(
        ExercisePreviewScenario(
            name = "body_weight_inline_delta",
            setType = ExercisePreviewSetType.BODY_WEIGHT,
        )
    )
}

@Preview(
    name = "Timed Exercise Page [Watch4 40mm]",
    group = "ExerciseScreen/Timers",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Timed Exercise Page [Watch7 44mm]",
    group = "ExerciseScreen/Timers",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExerciseScreenPreviewTimedExercisesPage() {
    ExerciseScreenPreviewScenario(
        ExercisePreviewScenario(
            name = "timed_exercises_page",
            setType = ExercisePreviewSetType.TIMED_DURATION,
            previewSetCount = 3,
            includeAlternateExercise = false,
            openPage = ExercisePreviewPage.EXERCISES,
        )
    )
}

@Preview(
    name = "Timed Set Not Started [Watch4 40mm]",
    group = "ExerciseScreen/Timers",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Timed Set Not Started [Watch7 44mm]",
    group = "ExerciseScreen/Timers",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExerciseScreenPreviewTimedNotStarted() {
    ExerciseScreenPreviewScenario(
        ExercisePreviewScenario(
            name = "timed_not_started",
            setType = ExercisePreviewSetType.TIMED_DURATION
        )
    )
}

@Preview(
    name = "Timed Set Running [Watch4 40mm]",
    group = "ExerciseScreen/Timers",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Timed Set Running [Watch7 44mm]",
    group = "ExerciseScreen/Timers",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExerciseScreenPreviewTimedRunning() {
    ExerciseScreenPreviewScenario(
        ExercisePreviewScenario(
            name = "timed_running",
            setType = ExercisePreviewSetType.TIMED_DURATION,
            timedElapsedMillis = 35_000
        )
    )
}

@Preview(
    name = "Endurance Set Over Limit [Watch4 40mm]",
    group = "ExerciseScreen/Timers",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Endurance Set Over Limit [Watch7 44mm]",
    group = "ExerciseScreen/Timers",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExerciseScreenPreviewEnduranceOverLimit() {
    ExerciseScreenPreviewScenario(
        ExercisePreviewScenario(
            name = "endurance_over_limit",
            setType = ExercisePreviewSetType.ENDURANCE,
            enduranceOverLimit = true
        )
    )
}

@Preview(
    name = "Weighted Effort [Watch4 40mm]",
    group = "ExerciseScreen/Timers",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Weighted Effort [Watch7 44mm]",
    group = "ExerciseScreen/Timers",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExerciseScreenPreviewWeightedEffort() {
    ExerciseScreenPreviewScenario(
        ExercisePreviewScenario(
            name = "weighted_effort",
            setType = ExercisePreviewSetType.ENDURANCE,
            weightedEffort = true
        )
    )
}

private val weightedEffortNoteScenario = ExercisePreviewScenario(
    name = "weighted_effort_note",
    setType = ExercisePreviewSetType.ENDURANCE,
    weightedEffort = true,
    previewShortCue = "Stand tall and keep your shoulders level",
    previewNotes = "Walk at a steady pace. Keep both weights clear of your legs and turn slowly.",
)

@Preview(name = "Carry cue [Watch4 40mm]", group = "ExerciseScreen/Timers", device = WearPreviewDevices.GALAXY_WATCH4_40MM)
@Preview(name = "Carry cue [Watch7 44mm]", group = "ExerciseScreen/Timers", device = WearPreviewDevices.GALAXY_WATCH7_44MM)
@Composable
private fun ExerciseScreenPreviewWeightedEffortNote() {
    ExerciseScreenPreviewScenario(weightedEffortNoteScenario)
}

@Preview(name = "Carry notes [Watch4 40mm]", group = "ExerciseScreen/Pages", device = WearPreviewDevices.GALAXY_WATCH4_40MM)
@Preview(name = "Carry notes [Watch7 44mm]", group = "ExerciseScreen/Pages", device = WearPreviewDevices.GALAXY_WATCH7_44MM)
@Composable
private fun ExerciseScreenPreviewWeightedEffortNotesPage() {
    ExerciseScreenPreviewScenario(weightedEffortNoteScenario.copy(openPage = ExercisePreviewPage.NOTES))
}

@Preview(
    name = "Buttons Page [Watch4 40mm]",
    group = "ExerciseScreen/Pages",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Buttons Page [Watch7 44mm]",
    group = "ExerciseScreen/Pages",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExerciseScreenPreviewButtonsPage() {
    ExerciseScreenPreviewScenario(
        ExercisePreviewScenario(
            name = "buttons_page",
            setType = ExercisePreviewSetType.WEIGHT,
            openPage = ExercisePreviewPage.BUTTONS
        )
    )
}

@Preview(
    name = "Plates Page [Watch4 40mm]",
    group = "ExerciseScreen/Pages",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Plates Page [Watch7 44mm]",
    group = "ExerciseScreen/Pages",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExerciseScreenPreviewPlatesPage() {
    ExerciseScreenPreviewScenario(
        ExercisePreviewScenario(
            name = "plates_page",
            setType = ExercisePreviewSetType.WEIGHT,
            includeBarbellPage = true,
            openPage = ExercisePreviewPage.PLATES
        )
    )
}

@Preview(
    name = "Titled Lines Page [Watch4 40mm]",
    group = "ExerciseScreen/Pages",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Titled Lines Page [Watch7 44mm]",
    group = "ExerciseScreen/Pages",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExerciseScreenPreviewTitledLinesPage() {
    ExerciseScreenPreviewScenario(
        ExercisePreviewScenario(
            name = "titled_lines_page",
            setType = ExercisePreviewSetType.WEIGHT,
            includeBarbellPage = true,
            includeTitledLinesPage = true,
            openPage = ExercisePreviewPage.INFO
        )
    )
}

@Preview(
    name = "Animation Page [Watch4 40mm]",
    group = "ExerciseScreen/Pages",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Animation Page [Watch7 44mm]",
    group = "ExerciseScreen/Pages",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExerciseScreenPreviewAnimationPage() {
    ExerciseScreenPreviewScenario(
        ExercisePreviewScenario(
            name = "animation_page",
            setType = ExercisePreviewSetType.WEIGHT,
            includeMovementPage = true,
            openPage = ExercisePreviewPage.ANIMATION
        )
    )
}

/** Measure the cue first so it participates in centering without scrolling or fading with the rows. */
@Composable
private fun SetPageLayout(cueText: String?, badgeHeight: Dp, content: @Composable () -> Unit) {
    SubcomposeLayout(Modifier.fillMaxSize()) { constraints ->
        val width = constraints.maxWidth
        val height = constraints.maxHeight
        val inset = WorkoutPagerLayoutTokens.HeartRateReadoutInset
        val top = maxOf(inset, badgeHeight) - WorkoutPagerPageSafeAreaPadding.calculateTopPadding()
        val bottom = inset - WorkoutPagerPageSafeAreaPadding.calculateBottomPadding()
        val cue = cueText?.let { text ->
            // The narrowest usable chord is at the bottom of the cue's travel.
            val halfWidth = width.toDp().value / 2f
            val radius = (halfWidth - 18f).coerceAtLeast(0f)
            val offset = (halfWidth - inset.value).coerceAtLeast(0f)
            val cueWidth = (2f * sqrt((radius * radius - offset * offset).coerceAtLeast(0f)) - 4f)
                .coerceIn(0f, width.toDp().value).dp
            subcompose("cue") { WorkoutTimedCueOverlay(text, cueWidth) }
                .single().measure(constraints.copy(minWidth = 0, minHeight = 0))
        }
        val gap = if (cue == null) 0 else 4.dp.roundToPx()
        val reserved = ((cue?.height ?: 0) + gap).toDp()
        val detail = subcompose("detail") {
            Box(
                Modifier.fillMaxSize()
                    .circleMask(radiusOffset = 16.dp, fadeWidth = 5.dp)
                    .padding(top = top, bottom = bottom + reserved),
            ) { content() }
        }.single().measure(constraints)
        layout(width, height) {
            detail.placeRelative(0, 0)
            if (cue != null) {
                val limit = height - bottom.roundToPx() - cue.height
                val lastRow = detail[SetContentBottom]
                val y = if (lastRow == AlignmentLine.Unspecified) limit else minOf(limit, lastRow + gap)
                cue.placeRelative((width - cue.width) / 2, y)
            }
        }
    }
}

@Composable
private fun ExerciseDetailContent(
    state: WorkoutState.Set,
    viewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
    exerciseTitleComposable: @Composable () -> Unit,
    targetRepRange: String?,
    reserveCueSpace: Boolean,
    previewRunTracker: com.gabstra.myworkoutassistant.services.RunningTrackingState?,
    onEditModeEnabled: () -> Unit,
    onEditModeDisabled: () -> Unit,
) {
    Box(
        modifier = Modifier
            .fillMaxSize()
            .padding(horizontal = WorkoutPagerLayoutTokens.OverlayContentHorizontalPadding)
    ) {
        ExerciseDetail(
            updatedState = state,
            viewModel = viewModel,
            onEditModeDisabled = onEditModeDisabled,
            onEditModeEnabled = onEditModeEnabled,
            onTimerDisabled = { },
            onTimerEnabled = { },
            showPlateauWarning = false,
            extraInfo = null,
            exerciseTitleComposable = exerciseTitleComposable,
            targetRepRange = targetRepRange,
            previewRunTracker = previewRunTracker,
            reserveCueSpace = reserveCueSpace,
            hapticsViewModel = hapticsViewModel,
            customComponentWrapper = { content -> content() }
        )
    }
}

private fun buildLocalizedActiveExerciseContextLabel(
    context: Context,
    setCounter: Pair<Int, Int>?,
    setCounterKind: SetDisplayCounterKind?,
    hasWarmupSets: Boolean,
    unilateralSideIndex: UInt?,
    intraSetTotal: UInt?,
    supersetRound: String? = null,
): String? = listOfNotNull(
    supersetRound?.let { context.getString(R.string.wear_exercise_context_round, it) },
    setCounter
        ?.takeIf { (_, total) -> total > 1 }
        ?.let { (current, total) ->
            context.getString(
                activeSetCounterLabelRes(setCounterKind, hasWarmupSets),
                current,
                total,
            )
        },
    buildUnilateralSideLabel(unilateralSideIndex, intraSetTotal)
        ?.removePrefix("-")
        ?.let { side -> context.getString(R.string.wear_exercise_context_side, side) }
).takeIf { it.isNotEmpty() }?.joinToString(" · ")

private fun activeSetCounterLabelRes(
    setCounterKind: SetDisplayCounterKind?,
    hasWarmupSets: Boolean,
): Int = when (setCounterKind) {
    SetDisplayCounterKind.Warmup -> R.string.wear_exercise_context_warmup_counter
    SetDisplayCounterKind.Work -> if (hasWarmupSets) {
        R.string.wear_exercise_context_work_set_counter
    } else {
        R.string.wear_exercise_context_set_counter
    }
    SetDisplayCounterKind.Calibration -> R.string.wear_exercise_context_calibration_counter
    null -> R.string.wear_exercise_context_set_counter
}

private fun buildExerciseInfoSections(
    context: Context,
    exercise: Exercise,
    state: WorkoutState.Set,
    equipmentName: String?,
    accessoryEquipmentNames: List<String>,
    supersetExercises: List<Exercise>,
    setCounter: Pair<Int, Int>?,
    hasWarmupSets: Boolean,
    unilateralSideIndex: UInt?,
    plateauReason: PlateauReason?,
): List<TitledLinesSection> {
    val setLabel = when (displayCounterKindForSetState(state)) {
        SetDisplayCounterKind.Warmup -> context.getString(R.string.wear_set_warmup)
        SetDisplayCounterKind.Work -> context.getString(
            if (hasWarmupSets) R.string.wear_set_work_set else R.string.wear_set_label
        )
        else -> context.getString(R.string.wear_set_label)
    }
    val sessionLines = buildList {
        setCounter?.let { (current, total) ->
            add(
                if (total > 1) {
                    context.getString(R.string.wear_session_set_progress, setLabel, current, total)
                } else {
                    setLabel
                }
            )
        }
        if (supersetExercises.isNotEmpty()) {
            val position = supersetExercises.indexOf(exercise)
            if (position >= 0) {
                add(
                    context.getString(
                        R.string.wear_session_superset_of,
                        ('A'.code + position).toChar().toString(),
                        supersetExercises.size,
                    )
                )
            }
        }
        val intraSetTotal = state.intraSetTotal
        if (intraSetTotal != null && unilateralSideIndex != null) {
            add(
                context.getString(
                    R.string.wear_session_side_of,
                    unilateralSideIndex.toInt(),
                    intraSetTotal.toInt(),
                )
            )
        }
    }
    val statusLines = buildList {
        if (state.isCalibrationSet) add(context.getString(R.string.wear_status_calibration))
        if (state.isAutoRegulationWorkSet) add(context.getString(R.string.wear_status_auto_regulation))
        when (state.progressionState) {
            ProgressionState.RETRY -> add(context.getString(R.string.wear_status_retry))
            ProgressionState.DELOAD -> add(context.getString(R.string.wear_status_deload))
            else -> Unit
        }
    }
    return buildList {
        add(
            TitledLinesSection(
                context.getString(R.string.wear_info_exercise),
                listOf(exercise.name),
                presentation = TitledLinesSectionPresentation.FADING,
            )
        )
        if (sessionLines.isNotEmpty()) {
            add(TitledLinesSection(context.getString(R.string.wear_info_session), sessionLines))
        }
        if (statusLines.isNotEmpty()) {
            add(TitledLinesSection(context.getString(R.string.wear_info_status), statusLines))
        }
        plateauReason?.let {
            add(
                TitledLinesSection(
                    context.getString(R.string.wear_info_plateau),
                    listOf(PlateauReasonFormatter.format(context, it))
                )
            )
        }
        equipmentName?.let {
            add(TitledLinesSection(context.getString(R.string.wear_info_equipment), listOf(it)))
        }
        if (accessoryEquipmentNames.isNotEmpty()) {
            add(
                TitledLinesSection(
                    context.getString(R.string.wear_info_accessories),
                    accessoryEquipmentNames,
                )
            )
        }
    }
}

private fun buildTargetRepRange(
    exercise: Exercise,
    state: WorkoutState.Set,
): String? {
    if (state.isWarmupSet) {
        val warmupReps = when (val set = state.set) {
            is com.gabstra.myworkoutassistant.shared.sets.WeightSet -> set.reps
            is com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet -> set.reps
            else -> null
        }
        if (warmupReps != null && warmupReps > 0) return warmupReps.toString()
    }

    return if (
        (exercise.exerciseType == ExerciseType.WEIGHT || exercise.exerciseType == ExerciseType.BODY_WEIGHT) &&
        exercise.minReps > 0 &&
        exercise.maxReps >= exercise.minReps
    ) {
        if (exercise.minReps == exercise.maxReps) {
            exercise.minReps.toString()
        } else {
            "${exercise.minReps}-${exercise.maxReps}"
        }
    } else {
        null
    }
}
