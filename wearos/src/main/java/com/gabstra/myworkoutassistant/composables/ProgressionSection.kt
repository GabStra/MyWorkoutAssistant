package com.gabstra.myworkoutassistant.composables

import android.annotation.SuppressLint
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.basicMarquee
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.TrendingDown
import androidx.compose.material.icons.automirrored.filled.TrendingUp
import androidx.compose.material.icons.filled.DragHandle
import androidx.compose.material.icons.filled.SwapVert
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalInspectionMode
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.wear.compose.material3.CircularProgressIndicator
import androidx.wear.compose.material3.Icon
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.verticalColumnScrollbar
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.Green
import com.gabstra.myworkoutassistant.shared.ProgressionMode
import com.gabstra.myworkoutassistant.shared.Red
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.Yellow
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.utils.DoubleProgressionHelper
import com.gabstra.myworkoutassistant.shared.utils.ProgressionLifecycleComparisonConfig
import com.gabstra.myworkoutassistant.shared.utils.SimpleSet
import com.gabstra.myworkoutassistant.shared.utils.Ternary
import com.gabstra.myworkoutassistant.shared.utils.compareSetListsForProgressionLifecycle
import com.gabstra.myworkoutassistant.shared.utils.compareSetListsUnordered
import com.gabstra.myworkoutassistant.shared.viewmodels.ProgressionState
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.withContext

data class ProgressionInfo(
    val exerciseName: String,
    val vsLast: Ternary?
)

internal fun progressionExercisesForWorkout(
    workout: Workout,
    executedExerciseIds: Set<java.util.UUID>
): List<Exercise> {
    return workout.workoutComponents
        .flatMap { component ->
            when (component) {
                is Exercise -> listOf(component)
                is Superset -> component.exercises
                else -> emptyList()
            }
        }
        .filter { it.id in executedExerciseIds }
}

private fun SetHistory.isExcludedFromProgressionComparison(): Boolean {
    return when (val setData = setData) {
        is BodyWeightSetData ->
            setData.subCategory == SetSubCategory.RestPauseSet ||
                setData.subCategory == SetSubCategory.CalibrationSet
        is WeightSetData ->
            setData.subCategory == SetSubCategory.RestPauseSet ||
                setData.subCategory == SetSubCategory.CalibrationSet
        is RestSetData ->
            setData.subCategory == SetSubCategory.RestPauseSet ||
                setData.subCategory == SetSubCategory.CalibrationSet
        else -> false
    }
}

private fun SetHistory.toSimpleSetOrNull(): SimpleSet? {
    return when (val setData = setData) {
        is WeightSetData -> SimpleSet(setData.getWeight(), setData.actualReps)
        is BodyWeightSetData -> SimpleSet(setData.getWeight(), setData.actualReps)
        else -> null
    }
}

private fun compareProgressionAwareSetLists(
    current: List<SimpleSet>,
    baseline: List<SimpleSet>,
    exercise: Exercise,
    viewModel: AppViewModel,
    progressionState: ProgressionState?,
): Ternary {
    val config = progressionLifecycleComparisonConfig(
        exercise = exercise,
        viewModel = viewModel,
        progressionState = progressionState,
    ) ?: return compareSetListsUnordered(current, baseline)

    return compareSetListsForProgressionLifecycle(
        current = current,
        baseline = baseline,
        config = config,
    )
}

private fun progressionLifecycleComparisonConfig(
    exercise: Exercise,
    viewModel: AppViewModel,
    progressionState: ProgressionState?,
): ProgressionLifecycleComparisonConfig? {
    if (progressionState == ProgressionState.RETRY || progressionState == ProgressionState.DELOAD) return null
    if (exercise.progressionMode == ProgressionMode.OFF) return null

    val availableWeights = when (exercise.exerciseType) {
        ExerciseType.WEIGHT -> {
            exercise.equipmentId
                ?.let { viewModel.getEquipmentById(it) }
                ?.let { viewModel.getWeightByEquipment(it) }
                .orEmpty()
        }
        ExerciseType.BODY_WEIGHT -> {
            val relativeBodyWeight = viewModel.bodyWeight.value * ((exercise.bodyWeightPercentage ?: 0.0) / 100)
            val addedWeights = exercise.equipmentId
                ?.let { viewModel.getEquipmentById(it) }
                ?.let { viewModel.getWeightByEquipment(it) }
                .orEmpty()
            addedWeights.map { relativeBodyWeight + it }.toSet() + setOf(relativeBodyWeight)
        }
        else -> emptySet()
    }

    if (availableWeights.isEmpty()) return null

    return ProgressionLifecycleComparisonConfig(
        repsRange = IntRange(exercise.minReps, exercise.maxReps),
        availableWeights = availableWeights,
        jumpPolicy = DoubleProgressionHelper.LoadJumpPolicy(
            defaultPct = exercise.loadJumpDefaultPct ?: 0.025,
            maxPct = exercise.loadJumpMaxPct ?: 0.5,
            overcapUntil = exercise.loadJumpOvercapUntil ?: 2,
        ),
    )
}

@Composable
private fun StatusIcon(label: String, status: Ternary, modifier: Modifier = Modifier) {
    val (icon, tint) = when (status) {
        Ternary.ABOVE -> Icons.AutoMirrored.Filled.TrendingUp to Green
        Ternary.EQUAL -> Icons.Filled.DragHandle to Yellow
        Ternary.BELOW -> Icons.AutoMirrored.Filled.TrendingDown to Red
        Ternary.MIXED -> Icons.Filled.SwapVert to MaterialTheme.colorScheme.tertiary
    }
    val statusDescription = when (status) {
        Ternary.ABOVE -> stringResource(R.string.components_trend_above)
        Ternary.EQUAL -> stringResource(R.string.components_trend_equal)
        Ternary.BELOW -> stringResource(R.string.components_trend_below)
        Ternary.MIXED -> stringResource(R.string.components_trend_mixed)
    }
    Icon(
        modifier = modifier,
        imageVector = icon,
        contentDescription = "$label:$statusDescription",
        tint = tint
    )
}

@Composable
private fun StatusIndicator(label: String, status: Ternary?, modifier: Modifier = Modifier) {
    if (status == null) {
        Text(
            modifier = modifier,
            text = "-",
            style = MaterialTheme.typography.bodyMedium,
            textAlign = TextAlign.Center
        )
    } else {
        StatusIcon(label = label, status = status, modifier = modifier)
    }
}

@SuppressLint("DefaultLocale")
@Composable
private fun ProgressionRow(
    info: ProgressionInfo
) {
    val shape = RoundedCornerShape(25)
    // An infinite marquee animation keeps Robolectric's main looper busy forever, so a
    // screenshot capture never becomes idle. Previews render the static head instead.
    val marqueeModifier =
        if (LocalInspectionMode.current) Modifier else Modifier.basicMarquee(iterations = Int.MAX_VALUE)

    Row(
        modifier = Modifier
            .fillMaxWidth()
            .height(30.dp)
            .padding(horizontal = 10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Row(
            modifier = Modifier
                .height(27.5.dp)
                .padding(bottom = 2.5.dp)
                .border(BorderStroke(1.dp,  MaterialTheme.colorScheme.onBackground), shape)
                .clip(shape), // keep if you want content clipped to the rounded shape
            verticalAlignment = Alignment.CenterVertically
        ) {
            Row(
                modifier = Modifier.fillMaxSize().padding(2.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                ScalableText(
                    modifier = Modifier.weight(2f).then(marqueeModifier),
                    text = info.exerciseName,
                    style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium),
                )
                StatusIndicator(label = stringResource(R.string.page_progression_last), status = info.vsLast, modifier = Modifier.weight(1f))
            }
        }
    }
}


@Composable
fun ProgressionSection(
    modifier: Modifier = Modifier,
    viewModel: AppViewModel,
    waitForCompletionPush: Boolean = false,
    onProgressionDataCalculated: ((isEmpty: Boolean) -> Unit)? = null
) {
    var progressionData by remember { mutableStateOf<List<ProgressionInfo>?>(null) }

    LaunchedEffect(viewModel, waitForCompletionPush) {
        if (waitForCompletionPush) {
            viewModel.completionPushCompleted.first { it }
        }
        progressionData = withContext(Dispatchers.IO) {
            val executedExerciseIds = viewModel.executedSetsHistory
                .mapNotNull { it.exerciseId }
                .toSet()
            val executedExercises = progressionExercisesForWorkout(
                workout = viewModel.selectedWorkout.value,
                executedExerciseIds = executedExerciseIds
            )

            executedExercises.mapNotNull { exercise ->
                val exerciseId = exercise.id
                if (exercise.exerciseType != ExerciseType.WEIGHT && exercise.exerciseType != ExerciseType.BODY_WEIGHT) return@mapNotNull null

                val executedSets = viewModel.executedSetsHistory
                    .filter { it.exerciseId == exerciseId }
                    .filterNot { it.isExcludedFromProgressionComparison() }
                    .mapNotNull { it.toSimpleSetOrNull() }

                val progressionData =
                    if (viewModel.exerciseProgressionByExerciseId.containsKey(exerciseId)) viewModel.exerciseProgressionByExerciseId[exerciseId] else null

                if(progressionData == null) return@mapNotNull null

                val progressionState = progressionData.second

                if(progressionState == ProgressionState.DELOAD || progressionState == ProgressionState.FAILED) return@mapNotNull null

                val lastSessionSets = viewModel.getProgressionComparisonBaselineSets(exerciseId)

                val vsLast = if (lastSessionSets != null) {
                    compareProgressionAwareSetLists(
                        current = executedSets,
                        baseline = lastSessionSets,
                        exercise = exercise,
                        viewModel = viewModel,
                        progressionState = progressionState
                    )
                } else {
                    null
                }

                ProgressionInfo(exercise.name, vsLast)
            }
        }
        
        // Notify callback when calculation completes
        onProgressionDataCalculated?.invoke(progressionData.isNullOrEmpty())
    }

    ProgressionSectionContent(
        modifier = modifier,
        progressionData = progressionData,
        showLoading = progressionData == null && waitForCompletionPush,
    )
}

@Composable
internal fun ProgressionSectionContent(
    modifier: Modifier = Modifier,
    progressionData: List<ProgressionInfo>?,
    showLoading: Boolean = false,
) {
    val headerStyle = MaterialTheme.typography.bodyExtraSmall

    val scrollState = rememberScrollState()

    if (showLoading) {
        Box(
            modifier = modifier.fillMaxSize(),
            contentAlignment = Alignment.Center
        ) {
            Column(
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                CircularProgressIndicator(modifier = Modifier.size(32.dp))
                LoadingText(baseText = stringResource(R.string.page_loading), style = MaterialTheme.typography.bodyMedium)
            }
        }
    } else if (!progressionData.isNullOrEmpty()) {
        Column(
            modifier = modifier.fillMaxWidth(),
            verticalArrangement = Arrangement.spacedBy(2.5.dp),
        ) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 10.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(modifier = Modifier.weight(2f), text = stringResource(R.string.page_progression_exercise), style = headerStyle, textAlign = TextAlign.Center)
                Text(modifier =Modifier.weight(1f), text = stringResource(R.string.page_progression_vs_last), style = headerStyle, textAlign = TextAlign.Center)

            }

            // Use the full remaining viewport for the scrollable rows instead of rounding
            // the height down to a multiple of one row (DynamicHeightColumn). On a 198dp
            // round screen that rounding left ~29dp of unreachable blank space below a
            // single 30dp row; filling the viewport lets the next row peek in, which both
            // uses the space and signals that the list scrolls.
            Box(
                modifier = Modifier
                    .weight(1f) // Fills remaining vertical space
                    .fillMaxWidth()
                    .padding(bottom = 4.dp),
            ) {
                Column(
                    modifier = Modifier
                        .fillMaxSize()
                        .verticalColumnScrollbar(scrollState = scrollState)
                        .verticalScroll(scrollState)
                        // Keep the last row clear of the pinned primary action when fully
                        // scrolled instead of letting the border touch the button edge.
                        .padding(bottom = 4.dp),
                ) {
                    progressionData.forEach { info ->
                        ProgressionRow(info = info)
                    }
                }
            }
        }
    }
}
