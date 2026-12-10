package com.gabstra.myworkoutassistant.screens

import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.selection.selectable
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.Alignment
import androidx.compose.ui.res.stringResource
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerDisplayMode

/** Profile-backed name, saved and synced with the other external-device settings. */
@Composable
internal fun CyclingPowerSettings(deviceName: String, onDeviceNameChange: (String) -> Unit,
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
    Text(stringResource(R.string.cycling_power_display_setting))
    Text(stringResource(R.string.cycling_power_display_hint))
    CyclingPowerDisplayMode.entries.forEach { mode ->
        Row(modifier = Modifier.fillMaxWidth().selectable(selected = mode == displayMode, onClick = { onDisplayModeChange(mode) }), verticalAlignment = Alignment.CenterVertically) {
            RadioButton(selected = mode == displayMode, onClick = null)
            Text(stringResource(mode.labelRes()))
        }
    }
    }
}

internal fun CyclingPowerDisplayMode.labelRes(): Int = when (this) {
    CyclingPowerDisplayMode.THREE_SECOND -> R.string.cycling_power_display_three_second
    CyclingPowerDisplayMode.INSTANTANEOUS -> R.string.cycling_power_display_instant
    CyclingPowerDisplayMode.EXERCISE_AVERAGE -> R.string.cycling_power_display_exercise
}
