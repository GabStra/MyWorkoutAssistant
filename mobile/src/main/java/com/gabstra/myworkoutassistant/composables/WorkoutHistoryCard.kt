package com.gabstra.myworkoutassistant.composables

import androidx.annotation.StringRes
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Info
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.formatTime
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.Spacing
import com.gabstra.myworkoutassistant.ScreenData
import com.gabstra.myworkoutassistant.ui.theme.inactiveItemContent
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.workout.presentation.sessionDisplayName
import com.gabstra.myworkoutassistant.shared.workout.presentation.prescriptionDisplayLabel
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryOrigin
import com.gabstra.myworkoutassistant.shared.workout.history.knownDurationSecondsOrNull
import com.gabstra.myworkoutassistant.shared.workout.history.knownStartTimeOrNull
import com.gabstra.myworkoutassistant.shared.workout.model.WorkoutSessionDisplayLabel
import com.gabstra.myworkoutassistant.shared.workout.model.WorkoutSessionStatus
import com.gabstra.myworkoutassistant.shared.workout.model.completedWorkoutEndDisplayLabel
import com.gabstra.myworkoutassistant.shared.workout.model.workoutSessionDisplayLabel
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle

@StringRes
fun WorkoutSessionDisplayLabel.labelRes(): Int = when (this) {
    WorkoutSessionDisplayLabel.FINISHED_EARLY -> R.string.loc_status_finished_early
    WorkoutSessionDisplayLabel.IN_PROGRESS -> R.string.loc_status_in_progress
    WorkoutSessionDisplayLabel.STOPPED_ON_WATCH -> R.string.loc_status_stopped_on_watch
    WorkoutSessionDisplayLabel.STALE_ON_WATCH -> R.string.loc_status_stale_on_watch
    WorkoutSessionDisplayLabel.INTERRUPTED -> R.string.loc_status_interrupted
}

@Composable
fun WorkoutHistoryCard(
    workoutHistory: WorkoutHistory,
    workout: Workout,
    appViewModel: AppViewModel,
    timeFormatter: DateTimeFormatter,
    sessionStatus: WorkoutSessionStatus? = null,
    statusBadgeText: String? = null,
) {
    Row(
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm)
    ) {
        IconButton(
            modifier = Modifier.clip(CircleShape).size(40.dp),
            onClick = {
                appViewModel.setScreenData(
                    ScreenData.WorkoutHistory(
                        workout.id,
                        workoutHistory.id
                    )
                )
            }
        ) {
            Icon(
                imageVector = Icons.Filled.Info,
                contentDescription = stringResource(R.string.loc_view_details_cd),
                modifier = Modifier.size(20.dp),
                tint = MaterialTheme.colorScheme.onBackground
            )
        }

        Column(
            modifier = Modifier.weight(1f),
            verticalArrangement = Arrangement.spacedBy(4.dp)
        ) {
            SeparatedText(
                modifier = Modifier.fillMaxWidth(),
                text = listOfNotNull(
                    workoutHistory.recordedWorkoutName ?: workout.sessionDisplayName(),
                    workoutHistory.prescriptionDisplayLabel(workout, stringResource(R.string.prescription)),
                ).joinToString(" · "),
                color = if (workout.enabled) MaterialTheme.colorScheme.onBackground else MaterialTheme.colorScheme.inactiveItemContent,
                style = MaterialTheme.typography.bodyLarge,
            )

            val startTime = workoutHistory.knownStartTimeOrNull()
            val durationSeconds = workoutHistory.knownDurationSecondsOrNull()
            val dateFormatter = DateTimeFormatter.ofLocalizedDate(FormatStyle.MEDIUM)
                .withLocale(timeFormatter.locale)
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                SeparatedText(
                    text = buildString {
                        append(workoutHistory.date.format(dateFormatter))
                        startTime?.let { start ->
                            append(" · ")
                            append(start.toLocalTime().format(timeFormatter))
                            if (workoutHistory.isDone && durationSeconds != null) {
                                append("–")
                                append(start.plusSeconds(durationSeconds.toLong()).toLocalTime().format(timeFormatter))
                            }
                        }
                    },
                    modifier = Modifier.weight(1f),
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    style = MaterialTheme.typography.bodyMedium,
                )
                durationSeconds?.takeIf { startTime == null }?.let { duration ->
                    SessionInfoPill(
                        text = stringResource(R.string.loc_duration_value, formatTime(duration)),
                        backgroundColor = MaterialTheme.colorScheme.surfaceVariant,
                        contentColor = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                workoutSessionDisplayLabel(sessionStatus)?.let { label ->
                    SessionInfoPill(
                        text = stringResource(label.labelRes()),
                        backgroundColor = MaterialTheme.colorScheme.surfaceVariant,
                        contentColor = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                completedWorkoutEndDisplayLabel(workoutHistory)?.let { label ->
                    SessionInfoPill(
                        text = stringResource(label.labelRes()),
                        backgroundColor = MaterialTheme.colorScheme.surfaceVariant,
                        contentColor = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                if (statusBadgeText != null) {
                    SessionInfoPill(
                        text = statusBadgeText,
                        backgroundColor = MaterialTheme.colorScheme.surfaceVariant,
                        contentColor = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
            WorkoutHistoryOriginDetails(workoutHistory)
        }
    }
}

fun workoutHistoryDateTimeLabel(
    workoutHistory: WorkoutHistory,
    dateFormatter: DateTimeFormatter,
    timeFormatter: DateTimeFormatter,
): String = buildString {
    append(workoutHistory.date.format(dateFormatter))
    workoutHistory.knownStartTimeOrNull()?.let { startTime ->
        append(" ")
        append(startTime.toLocalTime().format(timeFormatter))
    }
}

@Composable
fun WorkoutHistoryOriginDetails(
    workoutHistory: WorkoutHistory,
) {
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        SessionInfoPill(
            text = when (workoutHistory.origin) {
                WorkoutHistoryOrigin.RECORDED -> stringResource(R.string.loc_recorded)
                WorkoutHistoryOrigin.USER_IMPORTED -> stringResource(R.string.loc_user_imported)
            },
            backgroundColor = MaterialTheme.colorScheme.surfaceVariant,
            contentColor = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}

@Composable
fun SessionInfoPill(
    text: String,
    backgroundColor: androidx.compose.ui.graphics.Color,
    contentColor: androidx.compose.ui.graphics.Color,
) {
    Text(
        modifier = Modifier
            .background(
                color = backgroundColor,
                shape = RoundedCornerShape(999.dp)
            )
            .padding(horizontal = 8.dp, vertical = 2.dp),
        text = text,
        color = contentColor,
        style = MaterialTheme.typography.labelSmall,
    )
}
