package com.gabstra.myworkoutassistant.screens

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.preview.WearPreviewDevices
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.ScrollIndicator
import androidx.wear.compose.material3.ScreenScaffold
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.FullScreenLoadingIndicator
import com.gabstra.myworkoutassistant.composables.ButtonWithText
import com.gabstra.myworkoutassistant.shared.cycling.BleCyclingPowerSource
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerDevice
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerStatus
import kotlinx.coroutines.delay

/** Session-start picker: the workout owns the selected device and its connection. */
@Composable
internal fun CyclingPowerPicker(source: BleCyclingPowerSource, onSelect: (CyclingPowerDevice) -> Unit, onDismiss: () -> Unit) {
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
    Dialog(onDismissRequest = onDismiss, properties = DialogProperties(
        dismissOnClickOutside = false, usePlatformDefaultWidth = false,
    )) {
        CyclingPowerPickerContent(devices,
            if (permissionDenied) CyclingPowerStatus.PERMISSION_REQUIRED else status, onScan = ::scan, onSelect = { device ->
            onSelect(device)
        }, onDismiss = onDismiss)
    }
}

@Composable
internal fun CyclingPowerPickerContent(
    devices: List<CyclingPowerDevice>, status: CyclingPowerStatus,
    onScan: () -> Unit, onSelect: (CyclingPowerDevice) -> Unit, onDismiss: () -> Unit,
) {
    if (status == CyclingPowerStatus.SCANNING && devices.isEmpty()) {
        FullScreenLoadingIndicator(
            text = stringResource(R.string.wear_power_animation_search),
            detailText = stringResource(R.string.wear_power_animation_wake),
            modifier = Modifier.background(MaterialTheme.colorScheme.background),
        ) {
            ButtonWithText(text = stringResource(R.string.wear_power_pick_skip), onClick = onDismiss)
        }
        return
    }
    val scroll = rememberScrollState()
    ScreenScaffold(
        scrollState = scroll,
        modifier = Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background),
        scrollIndicator = { ScrollIndicator(scroll) },
    ) { _ ->
        Column(
            modifier = Modifier.fillMaxSize().verticalScroll(scroll).testTag("cyclingPowerPicker")
                .padding(start = 25.dp, end = 25.dp, top = 32.dp, bottom = 40.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Text(stringResource(R.string.wear_power_pick_title),
                style = MaterialTheme.typography.titleSmall, textAlign = TextAlign.Center)
            Text(stringResource(R.string.wear_power_pick_hint),
                style = MaterialTheme.typography.bodySmall, textAlign = TextAlign.Center,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
            Text(stringResource(status.labelRes()), style = MaterialTheme.typography.bodyExtraSmall,
                textAlign = TextAlign.Center, color = MaterialTheme.colorScheme.onSurfaceVariant)
            devices.forEach { device ->
                ButtonWithText(modifier = Modifier.fillMaxWidth(), text = device.name,
                    supportingText = device.address.takeLast(5), onClick = { onSelect(device) })
            }
            ButtonWithText(modifier = Modifier.fillMaxWidth(),
                text = stringResource(R.string.wear_cycling_power_scan),
                enabled = status != CyclingPowerStatus.SCANNING, onClick = onScan)
            ButtonWithText(modifier = Modifier.fillMaxWidth(),
                text = stringResource(R.string.wear_power_pick_skip), onClick = onDismiss)
        }
    }
}

@Composable
internal fun CyclingPowerConnectingDialog(
    status: CyclingPowerStatus,
    onDismiss: () -> Unit,
    onBack: () -> Unit,
) {
    Dialog(onDismissRequest = onDismiss, properties = DialogProperties(
        dismissOnClickOutside = false, usePlatformDefaultWidth = false,
    )) {
        CyclingPowerConnectingContent(status, onDismiss, onBack)
    }
}

@Composable
internal fun CyclingPowerConnectingContent(status: CyclingPowerStatus, onDismiss: () -> Unit, onBack: () -> Unit = onDismiss) {
    var canSkip by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { delay(30_000); canSkip = true }
    val blockingError = status in setOf(CyclingPowerStatus.PERMISSION_REQUIRED, CyclingPowerStatus.BLUETOOTH_UNAVAILABLE,
        CyclingPowerStatus.UNSUPPORTED, CyclingPowerStatus.AMBIGUOUS, CyclingPowerStatus.FAILED)
    val message = if (blockingError) stringResource(status.labelRes()) else stringResource(R.string.wear_power_no_signal_help)
    PreparingHeartRateContent(
        canSkip = canSkip || blockingError,
        loadingText = stringResource(R.string.wear_connecting_to_device, stringResource(R.string.wear_power_device_name)),
        fallbackMessage = message,
        onSkip = onDismiss,
        onBack = onBack,
    )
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
    CyclingPowerStatus.AMBIGUOUS -> R.string.wear_power_ambiguous
    CyclingPowerStatus.FAILED -> R.string.wear_power_failed
}

@Preview(name = "Power meter picker [Watch4]", device = WearPreviewDevices.GALAXY_WATCH4_40MM, showBackground = true)
@Preview(name = "Power meter picker [Watch7]", device = WearPreviewDevices.GALAXY_WATCH7_44MM, showBackground = true)
@Composable
private fun CyclingPowerPickerPreview() {
    MyWorkoutAssistantTheme {
        CyclingPowerPickerContent(
            devices = listOf(CyclingPowerDevice("00:11:22:33:44:55", "Assioma DUO")),
            status = CyclingPowerStatus.SCANNING, onScan = {}, onSelect = {}, onDismiss = {},
        )
    }
}

@Preview(name = "Power search [Watch4]", device = WearPreviewDevices.GALAXY_WATCH4_40MM, showBackground = true)
@Composable
private fun CyclingPowerSearchingPreview() {
    MyWorkoutAssistantTheme {
        CyclingPowerPickerContent(emptyList(), CyclingPowerStatus.SCANNING, onScan = {}, onSelect = {}, onDismiss = {})
    }
}

@Preview(name = "Power connecting [Watch4]", device = WearPreviewDevices.GALAXY_WATCH4_40MM, showBackground = true)
@Composable
private fun CyclingPowerConnectingPreview() {
    MyWorkoutAssistantTheme {
        CyclingPowerConnectingContent(CyclingPowerStatus.CONNECTING, onDismiss = {})
    }
}
