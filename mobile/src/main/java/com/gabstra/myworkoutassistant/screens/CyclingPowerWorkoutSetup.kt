package com.gabstra.myworkoutassistant.screens

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.AppCircularLoadingIndicator
import com.gabstra.myworkoutassistant.composables.StandardDialog
import com.gabstra.myworkoutassistant.shared.cycling.BleCyclingPowerSource
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerDevice
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerStatus
import kotlinx.coroutines.delay

internal fun CyclingPowerStatus.statusRes(): Int = when (this) {
    CyclingPowerStatus.IDLE -> R.string.cycling_power_select
    CyclingPowerStatus.SCANNING -> R.string.cycling_power_searching
    CyclingPowerStatus.CONNECTING -> R.string.cycling_power_connecting
    CyclingPowerStatus.SUBSCRIBED, CyclingPowerStatus.STREAMING -> R.string.cycling_power_waiting
    CyclingPowerStatus.RETRYING -> R.string.cycling_power_retrying
    CyclingPowerStatus.PERMISSION_REQUIRED -> R.string.cycling_power_permission
    CyclingPowerStatus.BLUETOOTH_UNAVAILABLE -> R.string.cycling_power_bluetooth
    CyclingPowerStatus.UNSUPPORTED -> R.string.cycling_power_unsupported
    CyclingPowerStatus.AMBIGUOUS -> R.string.cycling_power_ambiguous
    CyclingPowerStatus.FAILED -> R.string.cycling_power_unavailable
}

/** Session-start picker: the workout owns the selected device and its connection. */
@Composable
internal fun CyclingPowerPickerDialog(
    source: BleCyclingPowerSource,
    onSelect: (CyclingPowerDevice) -> Unit,
    onDismiss: () -> Unit,
) {
    val context = LocalContext.current
    val devices by source.devices.collectAsState()
    val status by source.status.collectAsState()
    var permissionDenied by remember { mutableStateOf(false) }
    val permissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) {
        permissionDenied = BleCyclingPowerSource.missingPermissions(context).isNotEmpty()
        if (!permissionDenied) source.scan()
    }
    fun scan() {
        val missing = BleCyclingPowerSource.missingPermissions(context)
        if (missing.isEmpty()) {
            permissionDenied = false
            source.scan()
        } else permissionLauncher.launch(missing.toTypedArray())
    }
    LaunchedEffect(source) { scan() }
    val shownStatus = if (permissionDenied) CyclingPowerStatus.PERMISSION_REQUIRED else status
    StandardDialog(
        onDismissRequest = onDismiss,
        title = stringResource(R.string.cycling_power_title),
        body = {
            Column(
                modifier = Modifier.fillMaxWidth().heightIn(max = 360.dp).verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(stringResource(R.string.cycling_power_setup), style = MaterialTheme.typography.bodyMedium)
                Text(
                    stringResource(shownStatus.statusRes()),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                devices.forEach { device ->
                    Button(modifier = Modifier.fillMaxWidth(), onClick = { onSelect(device) }) {
                        Text("${device.name} · ${device.address.takeLast(5)}")
                    }
                }
            }
        },
        confirmText = stringResource(R.string.cycling_power_find),
        onConfirm = ::scan,
        confirmEnabled = shownStatus != CyclingPowerStatus.SCANNING,
        dismissText = stringResource(R.string.workout_skip),
        onDismissButton = onDismiss,
    )
}

/** Shown before the workout starts; skippable after 30 s or on an error that retrying won't fix. */
@Composable
internal fun CyclingPowerConnecting(status: CyclingPowerStatus, onSkip: () -> Unit) {
    var canSkip by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { delay(30_000); canSkip = true }
    val blockingError = status in setOf(
        CyclingPowerStatus.PERMISSION_REQUIRED, CyclingPowerStatus.BLUETOOTH_UNAVAILABLE,
        CyclingPowerStatus.UNSUPPORTED, CyclingPowerStatus.AMBIGUOUS, CyclingPowerStatus.FAILED,
    )
    Column(
        modifier = Modifier.padding(horizontal = 24.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        AppCircularLoadingIndicator()
        Text(
            stringResource(R.string.cycling_power_connecting),
            style = MaterialTheme.typography.titleLarge,
            textAlign = TextAlign.Center,
        )
        Text(
            stringResource(if (blockingError) status.statusRes() else R.string.cycling_power_no_signal),
            style = MaterialTheme.typography.bodyLarge,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            textAlign = TextAlign.Center,
        )
        if (canSkip || blockingError) {
            Button(onClick = onSkip) { Text(stringResource(R.string.workout_skip)) }
        }
    }
}
