package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CheckboxDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.Spacing
import com.gabstra.myworkoutassistant.shared.sets.Set
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.sets.coerceTimedDurationSecondsForEdit
import com.gabstra.myworkoutassistant.shared.equipments.WeightLoadedEquipment
import java.util.UUID

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TimedDurationSetForm(
    onSetUpsert: (Set) -> Unit,
    onCancel: () -> Unit,
    timedDurationSet: TimedDurationSet? = null,
    equipment: WeightLoadedEquipment? = null,
) {
    val autoStartState = remember { mutableStateOf(timedDurationSet?.autoStart ?: false) }
    val autoStopState = remember { mutableStateOf(timedDurationSet?.autoStop ?: false) }
    val shouldReapplyHistoryState = remember {
        mutableStateOf(timedDurationSet?.shouldReapplyHistoryToSet ?: true)
    }
    val targetWeightState = remember { mutableStateOf(timedDurationSet?.targetWeight) }

    val hms = remember { mutableStateOf(TimeConverter.secondsToHms(timedDurationSet?.timeInMillis?.div(1000) ?: 0)) }
    val (hours, minutes, seconds) = hms.value

    Column(
        modifier = Modifier
            .fillMaxWidth()
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(8.dp),
        ) {
            Text(stringResource(R.string.form_duration))
            Spacer(modifier = Modifier.height(15.dp))
            CustomTimePicker(
                initialHour = hours,
                initialMinute = minutes,
                initialSecond = seconds,
                onTimeChange = { hour, minute, second ->
                    val totalSeconds = TimeConverter.hmsToTotalSeconds(hour, minute, second)
                    val cappedSeconds = coerceTimedDurationSecondsForEdit(totalSeconds)
                    hms.value = if (cappedSeconds != totalSeconds) {
                        TimeConverter.secondsToHms(cappedSeconds)
                    } else {
                        Triple(hour, minute, second)
                    }
                }
            )
        }

        Row(
            verticalAlignment = Alignment.CenterVertically,
            modifier = Modifier
                .fillMaxWidth()
                .padding(8.dp)
        ) {
            Checkbox(
                checked = autoStartState.value,
                onCheckedChange = { autoStartState.value = it },
                colors = CheckboxDefaults.colors().copy(
                    checkedCheckmarkColor = MaterialTheme.colorScheme.onPrimary,
                    uncheckedBorderColor = MaterialTheme.colorScheme.primary
                )
            )
            Text(text = stringResource(R.string.form_auto_start))
        }

        Row(
            verticalAlignment = Alignment.CenterVertically,
            modifier = Modifier
                .fillMaxWidth()
                .padding(8.dp)
        ) {
            Checkbox(
                checked = autoStopState.value,
                onCheckedChange = { autoStopState.value = it },
                colors = CheckboxDefaults.colors().copy(
                    checkedCheckmarkColor = MaterialTheme.colorScheme.onPrimary,
                    uncheckedBorderColor = MaterialTheme.colorScheme.primary
                )
            )
            Text(text = stringResource(R.string.form_auto_stop))
        }

        TimedSetLoadField(
            equipment = equipment,
            selectedWeight = targetWeightState.value,
            onWeightSelected = { targetWeightState.value = it },
        )

        SetHistoryReapplySetting(
            checked = shouldReapplyHistoryState.value,
            onCheckedChange = { shouldReapplyHistoryState.value = it },
            subtitle = stringResource(R.string.form_reapply_history_subtitle)
        )

        // Submit button
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(8.dp),
            horizontalArrangement = Arrangement.spacedBy(Spacing.md),
            verticalAlignment = Alignment.CenterVertically
        ) {
            AppSecondaryButton(
                text = stringResource(R.string.common_cancel),
                onClick = onCancel,
                modifier = Modifier.weight(1f)
            )

            AppPrimaryButton(
                text = stringResource(R.string.common_save),
                onClick = {
                    val newTimedDurationSet = TimedDurationSet(
                        id = timedDurationSet?.id ?: UUID.randomUUID(),
                        timeInMillis = TimeConverter.hmsToTotalSeconds(hours, minutes, seconds) * 1000,
                        autoStart = autoStartState.value,
                        autoStop = autoStopState.value,
                        shouldReapplyHistoryToSet = shouldReapplyHistoryState.value,
                        targetWeight = targetWeightState.value,
                    )

                    onSetUpsert(newTimedDurationSet)
                },
                modifier = Modifier.weight(1f)
            )
        }
    }
}
