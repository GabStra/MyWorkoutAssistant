package com.gabstra.myworkoutassistant.workout

import com.gabstra.myworkoutassistant.shared.cycling.ftpAssessment
import android.content.Context
import android.widget.Toast
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.core.content.edit
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.HapticsViewModel
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.ScreenData
import com.gabstra.myworkoutassistant.composables.AppPrimaryButton
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.running.DistanceUnit
import com.gabstra.myworkoutassistant.shared.setdata.RunningSetData
import com.gabstra.myworkoutassistant.shared.viewmodels.WorkoutViewModel
import com.gabstra.myworkoutassistant.shared.workout.completion.CompletionPushState
import com.gabstra.myworkoutassistant.shared.workout.completion.matchesSession
import com.gabstra.myworkoutassistant.shared.workout.recap.StructuredWorkoutRecap
import com.gabstra.myworkoutassistant.shared.workout.recap.WorkoutCompletionPrimaryAction
import com.gabstra.myworkoutassistant.shared.workout.recap.buildStructuredWorkoutRecap
import com.gabstra.myworkoutassistant.shared.workout.recap.formatRecapDistanceValue
import com.gabstra.myworkoutassistant.shared.workout.recap.formatRecapElapsedSeconds
import com.gabstra.myworkoutassistant.shared.workout.recap.recapAbbreviation
import com.gabstra.myworkoutassistant.shared.workout.recap.resolveWorkoutCompletionPrimaryAction
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import java.util.Calendar
import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.withContext

private const val COMPARISON_FALLBACK_DELAY_MS = 4_000L

/** Phone version of the watch recap: stats first, then the comparison, with a set review page. */
@Composable
fun WorkoutCompleteScreen(
    appViewModel: AppViewModel,
    viewModel: WorkoutViewModel,
    state: WorkoutState.Completed,
    hapticsViewModel: HapticsViewModel,
) {
    val showNextDialog by viewModel.isCustomDialogOpen.collectAsState()
    val workout by viewModel.selectedWorkout
    val context = LocalContext.current
    val hasWorkoutRecord by viewModel.hasWorkoutRecord.collectAsState()

    val completionPushState by viewModel.completionPushState.collectAsState()
    val pushState = completionPushState.takeIf { it.matchesSession(state.startWorkoutTime) }
    val historyId = (pushState as? CompletionPushState.Succeeded)?.historyId

    // Set only after the stored row is read back, so leaving never loses the session.
    var history by remember { mutableStateOf<WorkoutHistory?>(null) }
    var sets by remember { mutableStateOf(emptyList<SetHistory>()) }
    var progression by remember { mutableStateOf<List<MobileProgressionInfo>?>(null) }
    var comparisonTimedOut by remember { mutableStateOf(false) }
    var recapAcknowledged by remember { mutableStateOf(false) }
    var editing by remember { mutableStateOf<SetHistory?>(null) }

    LaunchedEffect(Unit) {
        delay(500)
        context.getSharedPreferences("workout_state", Context.MODE_PRIVATE)
            .edit { putBoolean("isWorkoutInProgress", false) }
        viewModel.setDimming(false)
        hapticsViewModel.doShortImpulseWithBeep()
        // The final-set caller already started the single session-keyed completion push.
        // This defensive request attaches to it instead of running a second finalization.
        viewModel.pushAndStoreWorkoutData(
            isDone = true,
            context = context,
            endReason = viewModel.resolveCompletionEndReasonForPersistence()
        )
    }

    LaunchedEffect(historyId) {
        val id = historyId ?: return@LaunchedEffect
        try {
            withContext(Dispatchers.IO) {
                val database = AppDatabase.getDatabase(context)
                val stored = database.workoutHistoryDao().getWorkoutHistoryById(id)?.takeIf { it.isDone }
                sets = database.setHistoryDao().getSetHistoriesByWorkoutHistoryIdOrdered(id)
                    .filter { it.isReviewable(viewModel) }
                history = stored
            }
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (error: Exception) {
            android.util.Log.e("WorkoutRecap", "Cannot read the completed session", error)
        }
        if (history != null && hasWorkoutRecord) viewModel.deleteWorkoutRecord()
    }

    // Recalculated after a correction, always from committed rows.
    LaunchedEffect(sets) {
        viewModel.completionPushCompleted.first { it }
        progression = calculateMobileProgression(viewModel)
    }

    val saved = history != null
    LaunchedEffect(saved) {
        if (saved) {
            delay(COMPARISON_FALLBACK_DELAY_MS)
            comparisonTimedOut = true
        }
    }

    val recap = remember(history) {
        history?.let {
            val store = viewModel.workoutStore
            buildStructuredWorkoutRecap(
                history = it,
                startWorkoutTime = state.startWorkoutTime,
                weightKg = store.weightKg,
                ageYears = Calendar.getInstance().get(Calendar.YEAR) - store.birthDateYear,
                female = store.sex,
                vo2MaxMlKgMin = store.estimatedVo2MaxMlKgMin,
                measuredMaxHeartRate = store.measuredMaxHeartRate,
                restingHeartRate = store.restingHeartRate,
                now = state.endWorkoutTime,
            ).copy(totalSessionKcal = viewModel.structuredSessionCaloriesOrNull(), ftpAssessment = workout.ftpAssessment(it))
        }
    }
    val rows = progression
    val showingRecap = rows.isNullOrEmpty() || !recapAcknowledged
    val primary = resolveWorkoutCompletionPrimaryAction(
        persistenceSettledAndVerified = saved,
        retrySaveAvailable = pushState is CompletionPushState.Failed,
        recapAvailable = recap != null,
        progressionDataCalculated = rows != null,
        progressionIsEmpty = rows?.isEmpty() == true,
        showingRecap = showingRecap,
        progressionFallbackAvailable = comparisonTimedOut,
    )
    fun leave() {
        hapticsViewModel.doGentleVibration()
        viewModel.closeCustomDialog()
        appViewModel.initScreenData(ScreenData.Workouts(0))
    }

    val pagerState = rememberPagerState(pageCount = { if (sets.isEmpty()) 1 else 2 })
    HorizontalPager(state = pagerState, modifier = Modifier.fillMaxSize()) { page ->
        WorkoutFillColumn(
            modifier = Modifier.fillMaxSize().padding(horizontal = 16.dp, vertical = 12.dp)
        ) {
            if (page == 0) {
                Column(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    if (showingRecap) {
                        Text(
                            stringResource(R.string.loc_completed).uppercase(),
                            style = MaterialTheme.typography.titleMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                        Text(
                            workout.name,
                            style = MaterialTheme.typography.headlineLarge,
                            textAlign = TextAlign.Center,
                        )
                    }
                }
                Column(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(16.dp),
                ) {
                    if (recap == null) {
                        Text(
                            stringResource(
                                if (pushState is CompletionPushState.Failed) R.string.recap_save_pending
                                else R.string.loc_saving_workout
                            ),
                            style = MaterialTheme.typography.titleLarge,
                            textAlign = TextAlign.Center,
                        )
                    } else if (showingRecap) {
                        RecapStats(recap, viewModel.workoutStore.distanceUnit)
                    } else {
                        WorkoutProgressionSummary(rows.orEmpty(), Modifier.fillMaxWidth())
                    }
                }
                Column(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    if (sets.isNotEmpty()) {
                        Text(
                            stringResource(R.string.recap_review_hint),
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            textAlign = TextAlign.Center,
                        )
                    }
                    AppPrimaryButton(
                        modifier = Modifier.fillMaxWidth(),
                        minHeight = WorkoutActionHeight,
                        textAlign = TextAlign.Center,
                        enabled = primary.enabled,
                        text = stringResource(
                            when (primary.action) {
                                WorkoutCompletionPrimaryAction.Saving -> R.string.loc_saving_workout
                                WorkoutCompletionPrimaryAction.RetrySave -> R.string.recap_retry_save
                                WorkoutCompletionPrimaryAction.LoadingComparison -> R.string.recap_loading_comparison
                                WorkoutCompletionPrimaryAction.SkipComparison -> R.string.recap_skip_comparison
                                WorkoutCompletionPrimaryAction.Next -> R.string.recap_next
                                WorkoutCompletionPrimaryAction.Done -> R.string.loc_done
                            }
                        ),
                        onClick = {
                            when (primary.action) {
                                WorkoutCompletionPrimaryAction.Next -> recapAcknowledged = true
                                WorkoutCompletionPrimaryAction.RetrySave -> viewModel.pushAndStoreWorkoutData(
                                    isDone = true,
                                    context = context,
                                    endReason = viewModel.resolveCompletionEndReasonForPersistence(),
                                )
                                WorkoutCompletionPrimaryAction.SkipComparison,
                                WorkoutCompletionPrimaryAction.Done -> leave()
                                WorkoutCompletionPrimaryAction.Saving,
                                WorkoutCompletionPrimaryAction.LoadingComparison -> Unit
                            }
                        },
                    )
                }
            } else {
                RecapSetReview(viewModel, sets) { editing = it }
            }
        }
    }

    editing?.let { row ->
        RecordedSetDialog(
            row = row,
            onSave = { data ->
                sets = viewModel.correctFinishedSet(context, row, data)
                    .filter { it.isReviewable(viewModel) }
            },
            onDismiss = { editing = null },
        )
    }

    CustomDialogYesOnLongPress(
        show = showNextDialog && saved && editing == null,
        title = stringResource(R.string.loc_workout_completed_title),
        message = stringResource(R.string.loc_return_to_main_menu),
        handleYesClick = ::leave,
        handleNoClick = {
            viewModel.closeCustomDialog()
            hapticsViewModel.doGentleVibration()
        },
        closeTimerInMillis = 5000,
        handleOnAutomaticClose = {
            viewModel.closeCustomDialog()
        },
        holdTimeInMillis = 1000,
        onVisibilityChange = { isVisible ->
            if (isVisible) {
                viewModel.setDimming(false)
            } else {
                viewModel.reEvaluateDimmingForCurrentState()
            }
        }
    )
}

/** A run records no per-set values; its distance is already part of the recap. */
private fun SetHistory.isReviewable(viewModel: WorkoutViewModel) =
    !skipped && exerciseId in viewModel.exercisesById && setData !is RunningSetData

@Composable
private fun RecapStats(recap: StructuredWorkoutRecap, unit: DistanceUnit) {
    Text(
        stringResource(R.string.recap_time),
        style = MaterialTheme.typography.titleMedium,
        color = MaterialTheme.colorScheme.onSurfaceVariant,
    )
    Text(formatRecapElapsedSeconds(recap.elapsedSeconds), style = workoutValueStyle())
    recap.ftpAssessment?.let { assessment ->
        Text(
            assessment.ftpWatts?.let { stringResource(R.string.ftp_estimate, it) }
                ?: stringResource(R.string.ftp_incomplete),
            style = MaterialTheme.typography.titleLarge,
            textAlign = TextAlign.Center,
        )
        assessment.averageWatts?.let { Text(stringResource(R.string.ftp_power_average, it)) }
    }
    recap.estimatedKcal?.let {
        RecapStatRow(stringResource(R.string.recap_active_calories), stringResource(R.string.recap_calories_value, it))
    }
    recap.totalSessionKcal?.let {
        RecapStatRow(stringResource(R.string.recap_total_calories), stringResource(R.string.recap_calories_value, it))
    }
    recap.totalDistanceMeters?.let {
        RecapStatRow(
            stringResource(R.string.running_distance_label, unit.recapAbbreviation()).uppercase(),
            formatRecapDistanceValue(it, unit),
        )
    }
    recap.averageHeartRateBpm?.let {
        RecapStatRow(stringResource(R.string.recap_average_heart_rate), "$it bpm")
    }
}

@Composable
private fun RecapStatRow(label: String, value: String) {
    Row(
        modifier = Modifier.fillMaxWidth().padding(horizontal = 24.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        Text(
            label,
            style = MaterialTheme.typography.titleMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.weight(1f),
        )
        Text(value, style = MaterialTheme.typography.headlineSmall)
    }
}
