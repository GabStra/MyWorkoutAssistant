package com.gabstra.myworkoutassistant.workout

import android.Manifest
import android.content.pm.PackageManager
import android.os.SystemClock
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import com.gabstra.myworkoutassistant.HapticsViewModel
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.AppPrimaryButton
import com.gabstra.myworkoutassistant.running.PhoneRunState
import com.gabstra.myworkoutassistant.running.PhoneRunTracker
import com.gabstra.myworkoutassistant.shared.running.DistanceUnit
import com.gabstra.myworkoutassistant.shared.running.RunningEnvironment
import com.gabstra.myworkoutassistant.shared.running.RunningPrescription
import com.gabstra.myworkoutassistant.shared.running.RunningResult
import com.gabstra.myworkoutassistant.shared.running.RunningTargetType
import com.gabstra.myworkoutassistant.shared.running.formatRunningPace
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.RunningSetData
import com.gabstra.myworkoutassistant.shared.viewmodels.WorkoutViewModel
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import kotlin.math.roundToInt
import kotlinx.coroutines.delay

private const val MIN_DISTANCE_FOR_PACE_METERS = 10.0

/** Phone counterpart of the watch run screen: GPS outdoors, entered distance on a treadmill. */
@Composable
internal fun RunningSetScreen(
    viewModel: WorkoutViewModel,
    hapticsViewModel: HapticsViewModel,
    modifier: Modifier,
    state: WorkoutState.Set,
    prescription: RunningPrescription,
    onComplete: () -> Unit,
    exerciseTitle: @Composable () -> Unit,
) {
    val context = LocalContext.current
    val tracked by PhoneRunTracker.state.collectAsState()
    val run = tracked.takeIf { it.setId == state.set.id } ?: PhoneRunState()
    val unit = viewModel.workoutStore.distanceUnit
    val outdoor = prescription.environment == RunningEnvironment.OUTDOOR
    var now by remember { mutableLongStateOf(SystemClock.elapsedRealtime()) }
    LaunchedEffect(run.running, run.paused) {
        do {
            now = SystemClock.elapsedRealtime()
            delay(500)
        } while (run.running && !run.paused)
    }
    val elapsed = run.elapsedMillis(maxOf(now, run.startedAtRealtime))
    val finished = run.setId != null && !run.running
    var treadmillMeters by rememberSaveable(state.set.id.toString()) { mutableDoubleStateOf(0.0) }
    var showFinishDialog by remember { mutableStateOf(false) }
    var saved by remember(state.set.id) { mutableStateOf(false) }
    val distance = if (outdoor) run.distanceMeters else treadmillMeters

    val goalReached = when (prescription.targetType) {
        RunningTargetType.TIME -> elapsed >= (prescription.targetValue * 1000).toLong()
        RunningTargetType.DISTANCE -> distance >= prescription.targetValue
    }
    var goalAlerted by rememberSaveable(state.set.id.toString()) { mutableStateOf(false) }
    LaunchedEffect(goalReached) {
        if (goalReached && run.running && !goalAlerted) {
            goalAlerted = true
            hapticsViewModel.doHardVibrationTwice()
        }
    }

    fun locationGranted() = ContextCompat.checkSelfPermission(
        context, Manifest.permission.ACCESS_FINE_LOCATION,
    ) == PackageManager.PERMISSION_GRANTED

    val permissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) {
        // Without permission the run is still timed; only distance and route are missing.
        PhoneRunTracker.start(context, state.set.id, useGps = locationGranted())
    }

    fun startRun() {
        treadmillMeters = 0.0
        hapticsViewModel.doGentleVibration()
        if (outdoor && !locationGranted()) {
            permissionLauncher.launch(
                arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION)
            )
        } else {
            PhoneRunTracker.start(context, state.set.id, useGps = outdoor)
        }
    }

    fun save() {
        if (saved) return
        saved = true
        val elapsedTime = run.elapsedMillis()
        val validDistance = distance.takeIf { it > 0.0 }
        state.hasBeenExecuted = true
        when (val data = state.currentSetData) {
            is RunningSetData -> state.currentSetData = data.copy(hasBeenExecuted = true)
            is EnduranceSetData -> state.currentSetData =
                data.copy(endTimer = elapsedTime.toInt(), hasBeenExecuted = true)
            else -> Unit
        }
        val isFinalSet = viewModel.isNextStateCompleted()
        viewModel.recordRunningResult(
            RunningResult(
                exerciseId = state.exerciseId.toString(),
                elapsedTimeMillis = elapsedTime,
                distanceMeters = validDistance,
                averagePaceSecondsPerKilometer = validDistance
                    ?.takeIf { it >= MIN_DISTANCE_FOR_PACE_METERS }
                    ?.let { elapsedTime / 1000.0 / (it / 1000.0) },
                averageHeartRateBpm = run.heartRates.takeIf { it.isNotEmpty() }?.average()?.roundToInt(),
                minHeartRateBpm = run.heartRates.minOrNull(),
                maxHeartRateBpm = run.heartRates.maxOrNull(),
                route = if (outdoor) run.route else emptyList(),
            )
        )
        viewModel.storeSetData()
        if (isFinalSet) onComplete()
        else viewModel.pushAndStoreWorkoutData(false, context) { onComplete() }
    }

    WorkoutFillColumn(modifier = modifier.fillMaxSize().padding(horizontal = 12.dp, vertical = 8.dp)) {
        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
        exerciseTitle()
        Text(stringResource(if (outdoor) R.string.running_outdoor else R.string.running_treadmill))
        prescription.targetPaceSecondsPerKilometer?.let { pace ->
            Text(
                text = stringResource(R.string.running_target_pace, formatRunningPace(pace, unit), unit.label()),
                style = MaterialTheme.typography.titleMedium,
            )
        }
        val goal = when (prescription.targetType) {
            RunningTargetType.TIME -> formatRunTime((prescription.targetValue * 1000).toLong())
            RunningTargetType.DISTANCE -> formatRunDistance(prescription.targetValue, unit)
        }
        Text(
            text = stringResource(R.string.running_goal, goal) + if (goalReached) " ✓" else "",
            color = if (goalReached) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onBackground,
            style = MaterialTheme.typography.titleMedium,
        )
        }

        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
        if (run.setId != null) {
            RunMetric(stringResource(R.string.running_elapsed), formatRunTime(elapsed), workoutValueStyle())
            Row(modifier = Modifier.fillMaxWidth()) {
                RunMetric(
                    label = stringResource(R.string.running_distance_label, unit.label()),
                    value = "%.2f".format(distance / unit.meters()),
                    style = MaterialTheme.typography.displaySmall,
                    modifier = Modifier.weight(1f),
                )
                RunMetric(
                    label = stringResource(R.string.running_pace_label, unit.label()),
                    value = formatPace(elapsed, distance, unit).substringBefore(' '),
                    style = MaterialTheme.typography.displaySmall,
                    modifier = Modifier.weight(1f),
                )
            }
            if (outdoor && run.running && !run.paused &&
                (run.lastFixRealtime == 0L || now - run.lastFixRealtime > 5_000L)
            ) {
                Text(
                    stringResource(if (run.route.isEmpty()) R.string.running_no_gps else R.string.running_gps_lost),
                    color = MaterialTheme.colorScheme.error,
                    textAlign = TextAlign.Center,
                )
            }
        }

        }

        val actionModifier = Modifier.fillMaxWidth().heightIn(min = WorkoutActionHeight)
        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
        when {
            run.setId == null -> AppPrimaryButton(
                modifier = actionModifier,
                text = stringResource(R.string.running_start),
                minHeight = WorkoutActionHeight,
                textAlign = TextAlign.Center,
                onClick = ::startRun,
            )
            run.running -> Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                OutlinedButton(modifier = Modifier.weight(1f).heightIn(min = WorkoutActionHeight), onClick = {
                    hapticsViewModel.doGentleVibration()
                    if (run.paused) PhoneRunTracker.resume() else PhoneRunTracker.pause()
                }) {
                    Text(stringResource(if (run.paused) R.string.running_resume else R.string.running_pause))
                }
                OutlinedButton(
                    modifier = Modifier.weight(1f).heightIn(min = WorkoutActionHeight),
                    onClick = { showFinishDialog = true },
                ) {
                    Text(stringResource(R.string.running_finish))
                }
            }
            finished -> {
                if (!outdoor) {
                    Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                        OutlinedButton(onClick = { treadmillMeters = (treadmillMeters - 100).coerceAtLeast(0.0) }) {
                            Text("−100 m")
                        }
                        OutlinedButton(onClick = { treadmillMeters += 100.0 }) { Text("+100 m") }
                    }
                }
                AppPrimaryButton(
                    modifier = actionModifier,
                    text = stringResource(R.string.running_save),
                    minHeight = WorkoutActionHeight,
                    textAlign = TextAlign.Center,
                    onClick = ::save,
                )
            }
        }
        }
    }

    CustomDialogYesOnLongPress(
        show = showFinishDialog,
        title = stringResource(R.string.running_finish),
        message = stringResource(R.string.running_finish_message),
        handleYesClick = {
            showFinishDialog = false
            hapticsViewModel.doGentleVibration()
            PhoneRunTracker.stop(context)
        },
        handleNoClick = { showFinishDialog = false },
        closeTimerInMillis = 5000,
        handleOnAutomaticClose = { showFinishDialog = false },
        holdTimeInMillis = 1000,
    )
}

@Composable
private fun RunMetric(label: String, value: String, style: TextStyle, modifier: Modifier = Modifier) {
    Column(modifier = modifier, horizontalAlignment = Alignment.CenterHorizontally) {
        Text(label.uppercase(), style = MaterialTheme.typography.titleMedium)
        Text(value, style = style)
    }
}

private fun formatRunTime(millis: Long): String {
    val seconds = millis / 1000
    return "%02d:%02d".format(seconds / 60, seconds % 60)
}

private fun DistanceUnit.meters(): Double = if (this == DistanceUnit.MILES) 1_609.344 else 1_000.0

private fun DistanceUnit.label(): String = if (this == DistanceUnit.MILES) "mi" else "km"

private fun formatRunDistance(meters: Double, unit: DistanceUnit): String =
    "%.2f %s".format(meters / unit.meters(), unit.label())

private fun formatPace(elapsedMillis: Long, meters: Double, unit: DistanceUnit): String {
    if (meters < unit.meters() / 200.0) return "—:—"
    val secondsPerUnit = (elapsedMillis / 1000.0 / (meters / unit.meters())).roundToInt()
    return "%02d:%02d /%s".format(secondsPerUnit / 60, secondsPerUnit % 60, unit.label())
}
