package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.platform.LocalLocale
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.formatTime
import com.gabstra.myworkoutassistant.screens.recurringPrescriptionDisplayLabel
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.workout.history.knownDurationSecondsOrNull
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle

@Composable
internal fun HistoryImportSummary(
    profileName: String,
    histories: List<WorkoutHistory>,
    setCount: Int,
    workouts: List<Workout>,
) {
    val locale = LocalLocale.current.platformLocale
    val formatter = remember(locale) { DateTimeFormatter.ofLocalizedDate(FormatStyle.MEDIUM).withLocale(locale) }
    val prescriptionLabel = stringResource(R.string.prescription)
    val fallbackWorkout = stringResource(R.string.main_workout_fallback)
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text(profileName, style = MaterialTheme.typography.titleMedium)
        HistoryImportCounts(sessionCount = histories.size, setCount = setCount)
        histories.forEach { history ->
            val workout = workouts.firstOrNull { it.id == history.workoutId && it.globalId == history.globalId }
            val name = workout?.let {
                if (it.recurringSessionId != null) {
                    "${recurringPrescriptionDisplayLabel(it, prescriptionLabel)} · ${it.name}"
                } else it.name
            } ?: fallbackWorkout
            val duration = history.knownDurationSecondsOrNull()?.takeIf { it > 0 }
            Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                SeparatedText(name, style = MaterialTheme.typography.bodyLarge)
                val durationText = duration?.let { stringResource(R.string.main_import_history_duration, formatTime(it)) }.orEmpty()
                SeparatedText(
                    text = history.date.format(formatter) + durationText,
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
    }
}
