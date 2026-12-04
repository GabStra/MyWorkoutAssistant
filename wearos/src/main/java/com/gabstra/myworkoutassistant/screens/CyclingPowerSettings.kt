package com.gabstra.myworkoutassistant.screens

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.wear.compose.material3.SwitchButton
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.ButtonWithText
import com.gabstra.myworkoutassistant.data.CyclingPowerPreferences
import com.gabstra.myworkoutassistant.shared.cycling.BleCyclingPowerSource
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerStatus

@Composable
internal fun CyclingPowerSettings() {
    val context = LocalContext.current
    val source = remember(context) { BleCyclingPowerSource(context) }
    DisposableEffect(source) { onDispose { source.close() } }
    val devices by source.devices.collectAsState()
    val status by source.status.collectAsState()
    var selected by remember { mutableStateOf(CyclingPowerPreferences.device(context)) }
    var enabled by remember { mutableStateOf(CyclingPowerPreferences.enabled(context)) }
    val permissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { if (BleCyclingPowerSource.missingPermissions(context).isEmpty()) source.scan() }
    Column(Modifier.fillMaxWidth()) {
        SwitchButton(
            checked = enabled,
            enabled = selected != null,
            onCheckedChange = {
                enabled = it
                CyclingPowerPreferences.setEnabled(context, it)
            },
            label = { Text(stringResource(R.string.wear_cycling_power)) },
        )
        Text(stringResource(R.string.wear_cycling_power_setup_note))
        selected?.let { device ->
            Text(device.name)
            ButtonWithText(text = stringResource(R.string.wear_cycling_power_forget)) {
                source.close()
                CyclingPowerPreferences.forget(context)
                selected = null
                enabled = false
            }
        }
        ButtonWithText(text = stringResource(R.string.wear_cycling_power_scan),
            enabled = status != CyclingPowerStatus.SCANNING) {
            val missing = BleCyclingPowerSource.missingPermissions(context)
            if (missing.isEmpty()) source.scan()
            else permissionLauncher.launch(missing.toTypedArray())
        }
        Text(stringResource(status.labelRes()))
        devices.forEach { device ->
            ButtonWithText(text = device.name, supportingText = device.address.takeLast(5)) {
                source.close()
                CyclingPowerPreferences.select(context, device)
                selected = device
                enabled = true
            }
        }
    }
}

internal fun CyclingPowerStatus.labelRes(): Int = when (this) {
    CyclingPowerStatus.IDLE -> R.string.wear_power_idle
    CyclingPowerStatus.SCANNING -> R.string.wear_power_scanning
    CyclingPowerStatus.CONNECTING -> R.string.wear_power_connecting
    CyclingPowerStatus.SUBSCRIBED -> R.string.wear_power_waiting
    CyclingPowerStatus.STREAMING -> R.string.wear_power_streaming
    CyclingPowerStatus.RETRYING -> R.string.wear_power_retrying
    CyclingPowerStatus.PERMISSION_REQUIRED -> R.string.wear_power_permission
    CyclingPowerStatus.BLUETOOTH_UNAVAILABLE -> R.string.wear_power_bluetooth
    CyclingPowerStatus.UNSUPPORTED -> R.string.wear_power_unsupported
    CyclingPowerStatus.FAILED -> R.string.wear_power_failed
}
