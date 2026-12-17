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
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.setValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.Spacing
import com.gabstra.myworkoutassistant.screens.SetFormCapabilities
import com.gabstra.myworkoutassistant.shared.SetType
import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.shared.sets.Set
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.sets.coerceTimedDurationSecondsForEdit
import java.util.UUID

@Composable
internal fun TimedSetForm(
    onSetUpsert: (Set) -> Unit,
    onCancel: () -> Unit,
    original: Set?,
    capabilities: SetFormCapabilities,
) {
    val countdown = original as? TimedDurationSet
    val endurance = original as? EnduranceSet
    val id = remember(original?.id) { original?.id ?: UUID.randomUUID() }
    val initialMillis = countdown?.timeInMillis ?: endurance?.timeInMillis ?: 0
    var millis by remember(id) { mutableIntStateOf(initialMillis) }
    var autoStart by remember(id) { mutableStateOf(countdown?.autoStart ?: endurance?.autoStart ?: false) }
    var autoStop by remember(id) { mutableStateOf(endurance?.autoStop ?: false) }
    var history by remember(id) { mutableStateOf(original?.shouldReapplyHistoryToSet ?: true) }
    var targetWeight by remember(id) { mutableStateOf(countdown?.targetWeight ?: endurance?.targetWeight) }
    val (hours, minutes, seconds) = TimeConverter.secondsToHms(millis / 1000)
    val load = capabilities.loadEquipment
    val countdownDraft = if (capabilities.type == SetType.COUNTDOWN_SET) {
        val base = countdown ?: TimedDurationSet(id, millis, autoStart, autoStop = true)
        base.copy(
            timeInMillis = millis,
            autoStart = autoStart,
            targetWeight = targetWeight,
            durationProgressionSnapshot = base.durationProgressionSnapshot?.takeIf {
                millis == initialMillis && targetWeight == base.targetWeight
            },
        )
    } else null
    val canAutoStop = capabilities.canAutoStop(millis)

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
                    millis = coerceTimedDurationSecondsForEdit(totalSeconds) * 1000
                }
            )
        }

        TimerOption(stringResource(R.string.form_auto_start), autoStart) { autoStart = it }
        if (capabilities.autoStop) {
            TimerOption(stringResource(R.string.form_auto_stop), autoStop && canAutoStop, enabled = canAutoStop) { autoStop = it }
            if (!canAutoStop) {
                Text(
                    stringResource(R.string.set_form_auto_stop_duration),
                    style = MaterialTheme.typography.bodySmall,
                    modifier = Modifier.padding(horizontal = Spacing.sm),
                )
            }
        }

        if (load != null) {
            TimedSetLoadField(
                equipment = load,
                selectedWeight = targetWeight,
                onWeightSelected = { targetWeight = it },
            )
        }
        if (capabilities.showHistory(countdownDraft)) {
            SetHistoryReapplySetting(
                checked = history,
                onCheckedChange = { history = it },
                subtitle = stringResource(R.string.form_reapply_history_subtitle)
            )
        }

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
                    val reapply = capabilities.historyForSave(history, countdownDraft)
                    val edited = countdownDraft?.copy(shouldReapplyHistoryToSet = reapply)
                        ?: (endurance ?: EnduranceSet(id, millis, autoStart, autoStop)).copy(
                            timeInMillis = millis,
                            autoStart = autoStart,
                            autoStop = autoStop && canAutoStop,
                            shouldReapplyHistoryToSet = reapply,
                            targetWeight = targetWeight,
                        )
                    onSetUpsert(edited)
                },
                modifier = Modifier.weight(1f)
            )
        }
    }
}

@Composable
private fun TimerOption(label: String, checked: Boolean, enabled: Boolean = true, onChange: (Boolean) -> Unit) {
    Row(
        verticalAlignment = Alignment.CenterVertically,
        modifier = Modifier.fillMaxWidth().padding(Spacing.sm)
    ) {
        Checkbox(
            checked = checked,
            enabled = enabled,
            onCheckedChange = onChange,
            colors = CheckboxDefaults.colors().copy(
                checkedCheckmarkColor = MaterialTheme.colorScheme.onPrimary,
                uncheckedBorderColor = MaterialTheme.colorScheme.primary
            )
        )
        Text(label)
    }
}
