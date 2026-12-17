package com.gabstra.myworkoutassistant.composables

import android.annotation.SuppressLint
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AccessTimeFilled
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.wear.compose.material3.Icon
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.presentation.theme.numeralMicro
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.shared.workoutcomponents.SupersetCadenceMode
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.map
import java.time.Duration
import java.time.LocalDateTime
import java.time.temporal.ChronoUnit

@Composable
private fun rememberHeaderClockTime(enabled: Boolean): LocalDateTime {
    var currentTime by remember { mutableStateOf(LocalDateTime.now()) }

    LaunchedEffect(enabled) {
        if (!enabled) return@LaunchedEffect

        while (true) {
            val now = LocalDateTime.now()
            currentTime = now
            val nextSecond = now.truncatedTo(ChronoUnit.SECONDS).plusSeconds(1)
            val delayMillis = Duration.between(now, nextSecond).toMillis().coerceAtLeast(1L)
            delay(delayMillis)
        }
    }

    return currentTime
}

@SuppressLint("DefaultLocale")
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun WorkoutStateHeader(
    modifier: Modifier = Modifier,
    workoutState: WorkoutState,
    viewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel
){
    val screenState by viewModel.screenState.collectAsState()
    val displayMode = screenState.headerDisplayMode
    val restState = workoutState as? WorkoutState.Rest
    val setState = workoutState as? WorkoutState.Set
    val showRestTimerInHeader = restState != null && !screenState.isRestTimerPageVisible
    val isTimedOrEnduranceSet by remember(setState) {
        derivedStateOf {
            val data = setState?.currentSetData
            data is TimedDurationSetData || data is EnduranceSetData
        }
    }
    val exerciseTimerPageVisible by viewModel.isExerciseTimerPageVisible
    val shouldShowSetTimer = isTimedOrEnduranceSet &&
        (!screenState.isExerciseDetailPageVisible || !exerciseTimerPageVisible)
    val activeSupersetTimer by viewModel.activeSupersetTimer.collectAsState()
    // Only the visible slot needs a collector. Superset timers publish milliseconds,
    // but no header ever displays a fraction of a second.
    val timerId = when {
        showRestTimerInHeader -> restState.set.id
        shouldShowSetTimer -> setState?.set?.id
        else -> activeSupersetTimer?.supersetId
    }
    val service = viewModel.workoutTimerService
    val headerSeconds = timerId?.let { id ->
        key(service, id) {
            val flow = remember { service.timerUiState(id).map { it?.displaySeconds } }
            flow.collectAsState(initial = service.timerUiStates.value[id]?.displaySeconds).value
        }
    }
    val interactionSource = remember { MutableInteractionSource() }
    val showSupersetTimerInHeader = !showRestTimerInHeader && !shouldShowSetTimer && headerSeconds != null
    val showWorkoutElapsedTime =
        !showRestTimerInHeader && !shouldShowSetTimer && !showSupersetTimerInHeader && displayMode != 0
    val headerClockTime = rememberHeaderClockTime(enabled = showWorkoutElapsedTime)

    Row(
        modifier = modifier
            .fillMaxSize()
            .clickable(
                interactionSource = interactionSource,
                indication = null
            ) {
                if (
                    workoutState is WorkoutState.Preparing ||
                    showRestTimerInHeader ||
                    shouldShowSetTimer ||
                    showSupersetTimerInHeader
                ) return@clickable
                viewModel.switchHeaderDisplayMode()
                hapticsViewModel.doGentleVibration()
            },
        horizontalArrangement = Arrangement.Center
    ) {
        if (showRestTimerInHeader) {
            val restTimerSeconds = headerSeconds ?: (restState.currentSetData as? RestSetData)?.endTimer ?: 0
            Row(
                modifier = Modifier.padding(top = 5.dp),
                horizontalArrangement = Arrangement.spacedBy(5.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Icon(
                    modifier = Modifier.size(15.dp),
                    imageVector = Icons.Filled.AccessTimeFilled,
                    contentDescription = stringResource(R.string.page_header_cd_rest_timer),
                )
                TimeViewer(
                    seconds = restTimerSeconds.coerceAtLeast(0),
                    color = MaterialTheme.colorScheme.onBackground,
                    style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium)
                )
            }
        } else if (shouldShowSetTimer) {
            val setTimerSeconds = headerSeconds ?: when (val data = setState?.currentSetData) {
                is TimedDurationSetData -> data.endTimer / 1000
                is EnduranceSetData -> data.endTimer / 1000
                else -> 0
            }
            Row(
                modifier = Modifier.padding(top = 5.dp),
                horizontalArrangement = Arrangement.spacedBy(5.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Icon(
                    modifier = Modifier.size(15.dp),
                    imageVector = Icons.Filled.AccessTimeFilled,
                    contentDescription = stringResource(R.string.page_header_cd_set_timer),
                )
                TimeViewer(
                    seconds = setTimerSeconds.coerceAtLeast(0),
                    color = MaterialTheme.colorScheme.onBackground,
                    style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium)
                )
            }
        } else if (showSupersetTimerInHeader) {
            Row(
                modifier = Modifier.padding(top = 5.dp),
                horizontalArrangement = Arrangement.spacedBy(5.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                if (activeSupersetTimer?.isCadence == true) {
                    val cadenceLabel =
                        if (activeSupersetTimer?.cadenceMode == SupersetCadenceMode.MEMBER) {
                            stringResource(R.string.page_header_emom)
                        } else {
                            stringResource(R.string.page_header_round)
                        }
                    Text(
                        text = cadenceLabel,
                        color = MaterialTheme.colorScheme.onBackground,
                        style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium)
                    )
                }
                Icon(
                    modifier = Modifier.size(15.dp),
                    imageVector = Icons.Filled.AccessTimeFilled,
                    contentDescription = stringResource(R.string.page_header_cd_superset_timer),
                )
                TimeViewer(
                    seconds = (headerSeconds ?: 0).coerceAtLeast(0),
                    color = MaterialTheme.colorScheme.onBackground,
                    style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium)
                )
            }
        } else if (displayMode == 0) {
            Row(
                modifier = Modifier.padding(top = 5.dp),
                verticalAlignment = Alignment.CenterVertically
            ){
                CurrentBattery()
                Spacer(modifier = Modifier.width(5.dp))
                CurrentTime()
            }
        }else{
            val captionStyle = MaterialTheme.typography.bodyMedium.copy(
                fontWeight = FontWeight.Medium
            )

            val durationSeconds = screenState.startWorkoutTime?.let { startTime ->
                Duration.between(startTime, headerClockTime)
                    .seconds
                    .coerceAtLeast(0L)
            } ?: 0L
            val hours = remember(durationSeconds) { durationSeconds / 3600L }
            val minutes = remember(durationSeconds) { (durationSeconds % 3600L) / 60L }
            val seconds = remember(durationSeconds) { durationSeconds % 60L }

            val clockText = remember(hours, minutes, seconds) {
                buildAnnotatedString {
                    append(String.format("%02d", hours))
                    append(":")
                    append(String.format("%02d", minutes))
                    append(":")
                    append(String.format("%02d", seconds))
                }
            }

            Row(
                modifier = Modifier.padding(top = 5.dp),
                horizontalArrangement = Arrangement.spacedBy(5.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Icon(
                    modifier = Modifier.size(15.dp),
                    imageVector = Icons.Filled.AccessTimeFilled,
                    contentDescription = stringResource(R.string.page_header_cd_clock),
                )
                TightNumericText(
                    text = clockText,
                    style = MaterialTheme.typography.numeralMicro,
                    textAlign = TextAlign.Center
                )
            }
        }
    }
}
