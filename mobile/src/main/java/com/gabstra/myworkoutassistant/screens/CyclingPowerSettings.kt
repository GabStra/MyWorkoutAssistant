package com.gabstra.myworkoutassistant.screens

import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.Alignment
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import androidx.compose.ui.res.stringResource
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.Spacing
import com.gabstra.myworkoutassistant.composables.ContentSubtitle
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerDisplayMode

/** Profile-backed name, saved and synced with the other external-device settings. */
@Composable
internal fun CyclingPowerSettings(deviceName: String, onDeviceNameChange: (String) -> Unit,
    ftpWatts: String, onFtpChange: (String) -> Unit,
    displayMode: CyclingPowerDisplayMode, onDisplayModeChange: (CyclingPowerDisplayMode) -> Unit) {
    Column {
    OutlinedTextField(
        value = deviceName,
        onValueChange = onDeviceNameChange,
        modifier = Modifier.fillMaxWidth(),
        singleLine = true,
        label = { Text(stringResource(R.string.cycling_power_name)) },
        supportingText = { Text(stringResource(R.string.cycling_power_name_hint)) },
    )
    OutlinedTextField(
        value = ftpWatts,
        onValueChange = { if (it.all(Char::isDigit)) onFtpChange(it) },
        modifier = Modifier.fillMaxWidth(),
        singleLine = true,
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
        label = { Text(stringResource(R.string.cycling_ftp_watts)) },
        supportingText = { Text(stringResource(R.string.cycling_ftp_hint)) },
    )
    Text(
        text = stringResource(R.string.cycling_power_display_setting),
        style = MaterialTheme.typography.titleSmall,
        modifier = Modifier.padding(top = Spacing.sm),
    )
    ContentSubtitle(
        text = stringResource(R.string.cycling_power_display_hint),
        modifier = Modifier.padding(vertical = Spacing.xs),
    )
    CyclingPowerDisplayMode.entries.forEach { mode ->
        Row(
            modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                .selectable(selected = mode == displayMode, role = Role.RadioButton, onClick = { onDisplayModeChange(mode) }),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            RadioButton(selected = mode == displayMode, onClick = null)
            Text(stringResource(mode.labelRes()), modifier = Modifier.padding(start = 8.dp))
        }
    }
    }
}

internal fun CyclingPowerDisplayMode.labelRes(): Int = when (this) {
    CyclingPowerDisplayMode.THREE_SECOND -> R.string.cycling_power_display_three_second
    CyclingPowerDisplayMode.INSTANTANEOUS -> R.string.cycling_power_display_instant
    CyclingPowerDisplayMode.EXERCISE_AVERAGE -> R.string.cycling_power_display_exercise
}
