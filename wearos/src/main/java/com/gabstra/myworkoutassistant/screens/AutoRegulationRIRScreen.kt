package com.gabstra.myworkoutassistant.screens

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.navigation.NavController
import androidx.wear.compose.foundation.pager.rememberPagerState
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.CustomHorizontalPager
import com.gabstra.myworkoutassistant.composables.ExerciseIndicator
import com.gabstra.myworkoutassistant.composables.ExerciseNameText
import com.gabstra.myworkoutassistant.composables.PagerPrimaryPageBackHandler
import com.gabstra.myworkoutassistant.composables.workout.pages.ControlsPage
import com.gabstra.myworkoutassistant.composables.workout.pages.CalibrationRirPage
import com.gabstra.myworkoutassistant.composables.workout.pages.ExercisesPage
import com.gabstra.myworkoutassistant.composables.WorkoutPagerLayoutTokens
import com.gabstra.myworkoutassistant.composables.rememberWearCoroutineScope
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.preview.AutoRegulationRirPreviewContent
import com.gabstra.myworkoutassistant.preview.WearPreviewDevices
import com.gabstra.myworkoutassistant.shared.workout.rir.applyAutoRegulationRIR
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private const val AUTO_REGULATION_RIR_PAGER_AUTO_RETURN_DELAY_MS = 15000L

@OptIn(ExperimentalFoundationApi::class, ExperimentalLayoutApi::class)
@Composable
fun AutoRegulationRIRScreen(
    viewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
    state: WorkoutState.AutoRegulationRIRSelection,
    navController: NavController,
    onBeforeGoHome: (() -> Unit)? = null,
    hearthRateChart: @Composable (Modifier) -> Unit,
) {
    var allowHorizontalScrolling by remember { mutableStateOf(true) }

    val exercise = remember(state.exerciseId) {
        viewModel.exercisesById[state.exerciseId]!!
    }

    var selectedExercise by remember(exercise.id) { mutableStateOf(exercise) }

    val pageTypes = remember {
        mutableListOf<CalibrationPageType>().apply {
            add(CalibrationPageType.BUTTONS)
            add(CalibrationPageType.INFO)
            add(CalibrationPageType.CALIBRATION_RIR)
            add(CalibrationPageType.EXERCISES)
            if (exercise.movementRef != null) add(CalibrationPageType.MOVEMENT)
        }
    }

    val calibrationPageIndex = remember(pageTypes) {
        pageTypes.indexOf(CalibrationPageType.CALIBRATION_RIR)
    }

    val pagerState = rememberPagerState(
        initialPage = calibrationPageIndex,
        pageCount = { pageTypes.size }
    )

    LaunchedEffect(state.workSet.id) {
        if (pagerState.currentPage != calibrationPageIndex) {
            pagerState.scrollToPage(calibrationPageIndex)
        }
        allowHorizontalScrolling = true
    }

    val scope = rememberWearCoroutineScope()
    var goBackJob by remember { mutableStateOf<Job?>(null) }

    fun restartGoBack() {
        goBackJob?.cancel()
        goBackJob = scope.launch {
            delay(AUTO_REGULATION_RIR_PAGER_AUTO_RETURN_DELAY_MS)
            if (pagerState.currentPage != calibrationPageIndex && !pagerState.isScrollInProgress) {
                pagerState.scrollToPage(calibrationPageIndex)
            }
        }
    }

    LaunchedEffect(pagerState.currentPage) {
        if (pagerState.currentPage == calibrationPageIndex) {
            goBackJob?.cancel()
        } else {
            restartGoBack()
        }
    }

    LaunchedEffect(pagerState.currentPage) {
        val isOnExercisesPage = pagerState.currentPage == pageTypes.indexOf(CalibrationPageType.EXERCISES)
        if (!isOnExercisesPage) {
            selectedExercise = exercise
        }
    }

    val exerciseTitleComposable: @Composable () -> Unit = {
        ExerciseNameText(
            text = exercise.name,
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = WorkoutPagerLayoutTokens.ExerciseTitleHorizontalPadding + 15.dp),
            style = androidx.wear.compose.material3.MaterialTheme.typography.titleLarge.copy(
                fontWeight = FontWeight.SemiBold
            ),
            textAlign = TextAlign.Center
        )
    }

    Box(modifier = Modifier.fillMaxSize()) {
        CustomHorizontalPager(
            modifier = Modifier.fillMaxSize(),
            pagerState = pagerState,
            userScrollEnabled = allowHorizontalScrolling,
            animatePages = false,
            pageOverlay = { pageIndex ->
                if (pageTypes[pageIndex] == CalibrationPageType.CALIBRATION_RIR) {
                    hearthRateChart(Modifier.fillMaxSize())
                    ExerciseIndicator(
                        viewModel = viewModel,
                        modifier = Modifier
                            .fillMaxSize(),
                        selectedExerciseId = selectedExercise.id
                    )
                }
            }
        ) { pageIndex ->
            val pageType = pageTypes[pageIndex]
            Box(
                modifier = Modifier.calibrationPageContent(pageType)
            ) {
                when (pageType) {
                    CalibrationPageType.BUTTONS -> {
                        key(pageType, pageIndex) {
                            val mockSetState = remember(state) {
                                WorkoutState.Set(
                                    exerciseId = state.exerciseId,
                                    set = state.workSet,
                                    setIndex = state.setIndex,
                                    previousSetData = null,
                                    currentSetDataState = state.currentSetDataState,
                                    hasNoHistory = true,
                                    startTime = null,
                                    skipped = false,
                                    lowerBoundMaxHRPercent = state.lowerBoundMaxHRPercent,
                                    upperBoundMaxHRPercent = state.upperBoundMaxHRPercent,
                                    currentBodyWeight = state.currentBodyWeight,
                                    plateChangeResult = null,
                                    streak = 0,
                                    progressionState = null,
                                    isWarmupSet = false,
                                    equipmentId = state.equipmentId,
                                    isUnilateral = false,
                                    intraSetTotal = null,
                                    intraSetCounter = 0u,
                                    isCalibrationSet = false,
                                    isAutoRegulationWorkSet = true
                                )
                            }
                            Box(modifier = Modifier.fillMaxSize()) {
                                ControlsPage(
                                    updatedState = mockSetState,
                                    viewModel = viewModel,
                                    hapticsViewModel = hapticsViewModel,
                                    navController = navController,
                                    onBeforeGoHome = onBeforeGoHome
                                )
                            }
                        }
                    }
                    CalibrationPageType.EXERCISES -> {
                        key(pageType, pageIndex) {
                            Box(modifier = Modifier.fillMaxSize()) {
                                ExercisesPage(
                                    selectedExercise = selectedExercise,
                                    selectedRestPageId = null,
                                    workoutState = state,
                                    viewModel = viewModel,
                                    hapticsViewModel = hapticsViewModel,
                                    currentExercise = exercise,
                                    onPageSelected = { exerciseSelection, _ -> selectedExercise = exerciseSelection }
                                )
                            }
                        }
                    }
                    CalibrationPageType.INFO -> {
                        CalibrationExerciseInfoPage(
                            sections = buildCalibrationExerciseInfoSections(
                                viewModel = viewModel,
                                exercise = exercise,
                                equipmentId = state.equipmentId,
                                status = stringResource(R.string.wear_status_auto_regulation),
                            ),
                        )
                    }
                    CalibrationPageType.MOVEMENT -> {
                        CalibrationExerciseMovementPage(
                            viewModel = viewModel,
                            exercise = exercise,
                            isActive = pagerState.currentPage == pageIndex &&
                                !pagerState.isScrollInProgress,
                        )
                    }
                    CalibrationPageType.CALIBRATION_RIR -> {
                        key(pageType, pageIndex) {
                            Box(modifier = Modifier.fillMaxSize()) {
                                Box(
                                    modifier = Modifier
                                        .fillMaxSize()
                                ) {
                                    CalibrationRirPage(
                                        modifier = Modifier.fillMaxSize(),
                                        viewModel = viewModel,
                                        hapticsViewModel = hapticsViewModel,
                                        state = state,
                                        onRIRConfirmed = { rir, formBreaks ->
                                            viewModel.applyAutoRegulationRIR(rir, formBreaks)
                                        },
                                        exerciseTitleComposable = exerciseTitleComposable,
                                        backHandlerEnabled = pagerState.currentPage == calibrationPageIndex,
                                    )
                                }
                            }
                        }
                    }
                    CalibrationPageType.CALIBRATION_LOAD -> { }
                }
            }
        }

        PagerPrimaryPageBackHandler(
            pagerState = pagerState,
            primaryPageIndex = calibrationPageIndex,
        )
    }

    DisposableEffect(Unit) {
        onDispose { goBackJob?.cancel() }
    }
}

@Preview(
    name = "Auto-Regulation RIR [Watch4 40mm]",
    group = "AutoRegulationRIRScreen",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Auto-Regulation RIR [Watch7 44mm]",
    group = "AutoRegulationRIRScreen",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun AutoRegulationRIRScreenPreview() {
    AutoRegulationRirPreviewContent()
}
