package com.gabstra.myworkoutassistant.workout

import android.widget.Toast
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.formatWeight
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetData
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.viewmodels.WorkoutViewModel
import com.gabstra.myworkoutassistant.shared.workout.history.CompletedSetCorrection
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.launch
import java.util.UUID

/** Lets the athlete fix an already recorded set of the listed exercises during the session. */
@Composable
fun RecordedSetCorrections(viewModel: WorkoutViewModel, exerciseIds: Set<UUID>) {
    val history by viewModel.executedSetsHistoryFlow.collectAsState()
    val liveState by viewModel.workoutState.collectAsState()
    val rows = remember(history, liveState, exerciseIds) {
        viewModel.allWorkoutStates.filterIsInstance<WorkoutState.Set>()
            .filter { it.exerciseId in exerciseIds }
            .mapNotNull(viewModel::recordedSetForEdit)
            .filter(CompletedSetCorrection::canEdit)
            .distinctBy { it.id }
    }
    var showList by remember { mutableStateOf(false) }
    var editing by remember { mutableStateOf<SetHistory?>(null) }
    if (rows.isEmpty()) return

    TextButton(onClick = { showList = true }) {
        Text(stringResource(R.string.workout_edit_recorded_set))
    }

    if (showList) {
        AlertDialog(
            onDismissRequest = { showList = false },
            title = { Text(stringResource(R.string.workout_edit_recorded_set)) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    rows.forEachIndexed { index, row ->
                        OutlinedButton(
                            modifier = Modifier.fillMaxWidth(),
                            onClick = {
                                showList = false
                                editing = row
                            },
                        ) {
                            val name = viewModel.exercisesById[row.exerciseId]?.name.orEmpty()
                            Text("${index + 1}. $name · ${describe(row.setData)}", textAlign = TextAlign.Center)
                        }
                    }
                }
            },
            confirmButton = {},
        )
    }

    val context = LocalContext.current
    editing?.let { row ->
        RecordedSetDialog(
            row = row,
            onSave = { viewModel.correctActiveWorkoutSet(row, it, context) },
            onDismiss = { editing = null },
        )
    }
}

/** Read-only look at what was recorded last time for the listed exercises. */
@Composable
fun PreviousSessionSets(viewModel: WorkoutViewModel, exerciseIds: List<UUID>) {
    val recorded = remember(exerciseIds, viewModel.allWorkoutStates.size) {
        exerciseIds.map { id ->
            id to viewModel.getAllSetHistoriesByExerciseId(id)
                .filter { !it.skipped && describe(it.setData).isNotEmpty() }
                .sortedBy { it.order }
        }.filter { it.second.isNotEmpty() }
    }
    var show by remember { mutableStateOf(false) }
    if (recorded.isEmpty()) return

    TextButton(onClick = { show = true }) {
        Text(stringResource(R.string.workout_previous_session))
    }
    if (show) {
        AlertDialog(
            onDismissRequest = { show = false },
            title = { Text(stringResource(R.string.workout_previous_session)) },
            text = {
                Column(
                    modifier = Modifier.verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    recorded.forEach { (exerciseId, rows) ->
                        Text(
                            viewModel.exercisesById[exerciseId]?.name.orEmpty(),
                            style = MaterialTheme.typography.titleMedium,
                        )
                        rows.forEachIndexed { index, row ->
                            Text("${index + 1}. ${describe(row.setData)}")
                        }
                    }
                }
            },
            confirmButton = {
                TextButton(onClick = { show = false }) {
                    Text(stringResource(R.string.workout_edit_cancel))
                }
            },
        )
    }
}

internal fun describe(data: SetData): String = when (data) {
    is WeightSetData -> "${data.actualReps} × ${formatWeight(data.actualWeight)}"
    is BodyWeightSetData -> "${data.actualReps} × ${formatWeight(data.additionalWeight)}"
    is EnduranceSetData -> formatSeconds(data.endTimer / 1000)
    is TimedDurationSetData -> formatSeconds((data.startTimer - data.endTimer) / 1000)
    else -> ""
}

internal fun formatSeconds(seconds: Int) = "%d:%02d".format(seconds / 60, seconds % 60)

@Composable
internal fun RecordedSetDialog(
    row: SetHistory,
    onSave: suspend (SetData) -> Unit,
    onDismiss: () -> Unit,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val original = row.setData
    val body = original as? BodyWeightSetData
    val weight = original as? WeightSetData
    val initialSeconds = when (original) {
        is EnduranceSetData -> original.endTimer / 1000
        is TimedDurationSetData -> (original.startTimer - original.endTimer) / 1000
        else -> null
    }
    val initialReps = body?.actualReps ?: weight?.actualReps ?: 0
    val initialLoad = body?.additionalWeight ?: weight?.actualWeight ?: 0.0
    var seconds by remember(row.id) { mutableIntStateOf(initialSeconds ?: 0) }
    var reps by remember(row.id) { mutableIntStateOf(initialReps) }
    var load by remember(row.id) { mutableDoubleStateOf(initialLoad) }
    var saving by remember(row.id) { mutableStateOf(false) }
    val minimumLoad = -(body?.relativeBodyWeightInKg ?: 0.0)
    val changed = if (initialSeconds != null) seconds != initialSeconds
        else reps != initialReps || load != initialLoad

    AlertDialog(
        onDismissRequest = { if (!saving) onDismiss() },
        title = { Text(stringResource(R.string.workout_edit_recorded_set)) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                if (initialSeconds != null) {
                    ValueStepper(
                        stringResource(R.string.loc_timer), formatSeconds(seconds),
                        { if (seconds > 1) seconds-- }, { seconds++ },
                    )
                } else {
                    ValueStepper(
                        stringResource(R.string.workout_edit_reps), reps.toString(),
                        { if (reps > 1) reps-- }, { reps++ },
                    )
                    ValueStepper(
                        stringResource(R.string.loc_col_weight_kg), formatWeight(load),
                        { if (load - 0.5 >= minimumLoad) load -= 0.5 }, { load += 0.5 },
                    )
                }
            }
        },
        confirmButton = {
            TextButton(
                enabled = changed && !saving,
                onClick = {
                    saving = true
                    scope.launch {
                        try {
                            val corrected =
                                if (initialSeconds != null) CompletedSetCorrection.timedData(original, seconds)
                                else CompletedSetCorrection.strengthData(original, reps, load)
                            onSave(corrected)
                            onDismiss()
                        } catch (cancelled: CancellationException) {
                            throw cancelled
                        } catch (error: Exception) {
                            android.util.Log.e("RecordedSetEditor", "Cannot save set", error)
                            saving = false
                            Toast.makeText(context, R.string.workout_edit_failed, Toast.LENGTH_SHORT).show()
                        }
                    }
                },
            ) { Text(stringResource(R.string.workout_edit_save)) }
        },
        dismissButton = {
            TextButton(enabled = !saving, onClick = onDismiss) {
                Text(stringResource(R.string.workout_edit_cancel))
            }
        },
    )
}

@Composable
private fun ValueStepper(label: String, value: String, onMinus: () -> Unit, onPlus: () -> Unit) {
    Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
        Text(label, style = MaterialTheme.typography.labelLarge)
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            OutlinedButton(onClick = onMinus) { Text("−") }
            Text(value, style = MaterialTheme.typography.headlineSmall)
            OutlinedButton(onClick = onPlus) { Text("+") }
        }
    }
}
