package com.gabstra.myworkoutassistant.composables.workout.pages

import com.gabstra.myworkoutassistant.composables.workoutPagerTitleTextStyle
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.wrapContentHeight
import androidx.compose.foundation.pager.VerticalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.wear.compose.material3.MaterialTheme
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.FadingText
import com.gabstra.myworkoutassistant.composables.MovementPreparationQueue
import com.gabstra.myworkoutassistant.composables.WorkoutPagerLayoutTokens
import com.gabstra.myworkoutassistant.composables.WorkoutPagerPageSafeAreaPadding
import com.gabstra.myworkoutassistant.composables.WorkoutStepIndicatorText
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise

private val FooterHeight = 18.dp
private val FooterBottomMargin = WorkoutPagerLayoutTokens.StepCounterBandHeight - FooterHeight
// Only a drag starting in the central 40% turns the figure; the sides page the horizontal pager.
private const val RotationSideInsetFraction = 0.3f

/** The movements of every exercise in the workout, one per vertical page. */
@Composable
fun ExerciseMovementsPage(
    viewModel: AppViewModel,
    currentExercise: Exercise,
    isActive: Boolean,
    modifier: Modifier = Modifier,
) {
    val exercises = remember(
        viewModel.allWorkoutStates.size,
        viewModel.supersetIdByExerciseId,
        viewModel.exercisesBySupersetId,
    ) {
        buildExercisesPageItems(viewModel).flatMap { item ->
            when (item) {
                is ExercisesPageItem.ExercisePage -> listOf(item.exercise)
                is ExercisesPageItem.SupersetPage -> item.exercises
                is ExercisesPageItem.RestPage -> emptyList()
            }
        }.distinctBy { it.id }
    }.ifEmpty { listOf(currentExercise) }
    PrepareMovements(exercises)
    val currentIndex = exercises.indexOfFirst { it.id == currentExercise.id }.coerceAtLeast(0)
    val pager = rememberPagerState(initialPage = currentIndex) { exercises.size }
    LaunchedEffect(currentExercise.id, exercises.size) { pager.scrollToPage(currentIndex) }

    BoxWithConstraints(modifier.fillMaxSize().padding(top = WorkoutPagerPageSafeAreaPadding.calculateTopPadding())) {
        val dragRotationHorizontalInset = maxWidth * RotationSideInsetFraction
        VerticalPager(
            state = pager,
            key = { exercises[it].id },
            modifier = Modifier.fillMaxSize().padding(bottom = FooterHeight + FooterBottomMargin).testTag("movement-vertical-pager"),
        ) { index ->
            val exercise = exercises[index]
            Column(Modifier.fillMaxSize()) {
                MovementTitle(exercise.name.replace('\n', ' '))
                Box(Modifier.fillMaxWidth().weight(1f).clipToBounds()) {
                    // A 3D view is costly, so only the page at rest has one.
                    if (index == pager.settledPage) {
                        ExerciseAnimationPage(
                            exercise = exercise,
                            isActive = isActive && !pager.isScrollInProgress,
                            dragRotationHorizontalInset = dragRotationHorizontalInset,
                            modifier = Modifier.fillMaxSize(),
                        )
                    }
                }
            }
        }
        WorkoutStepIndicatorText(
            stepLabel = stringResource(
                R.string.page_exercises_step_indicator, pager.settledPage + 1, pager.pageCount,
            ),
            modifier = Modifier
                .align(Alignment.BottomCenter)
                .fillMaxWidth()
                .padding(bottom = FooterBottomMargin)
                .height(FooterHeight)
                .background(MaterialTheme.colorScheme.background)
                .wrapContentHeight(Alignment.Top),
        )
        if (exercises.size > 1) {
            ExercisePageDots(
                pager = pager,
                count = exercises.size,
                modifier = Modifier.align(Alignment.CenterEnd).padding(end = 7.dp),
            )
        }
    }
}

@Composable
private fun PrepareMovements(exercises: List<Exercise>) {
    val context = LocalContext.current
    LaunchedEffect(exercises) {
        exercises.forEach { exercise ->
            exercise.movementRef?.let { MovementPreparationQueue.prepare(context, it) }
        }
    }
}

@Composable
private fun MovementTitle(name: String) {
    // Under the header the screen is already wide.
    Box(Modifier.fillMaxWidth().padding(horizontal = WorkoutPagerLayoutTokens.ExercisePageTitleInset)) {
        FadingText(
            text = name,
            maxLines = 2,
            modifier = Modifier.fillMaxWidth(),
            style = workoutPagerTitleTextStyle(),
            textAlign = TextAlign.Center,
        )
    }
}
