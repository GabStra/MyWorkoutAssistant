package com.gabstra.myworkoutassistant.composables

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.rememberScrollState
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.core.content.ContextCompat
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.ScreenScaffold
import androidx.wear.compose.material3.ScrollIndicator
import androidx.wear.compose.material3.ScrollIndicatorDefaults
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.presentation.theme.baseline
import com.gabstra.myworkoutassistant.presentation.theme.darkScheme
import com.gabstra.myworkoutassistant.preview.WearDevicePreviews
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.shared.MediumDarkGray
import com.gabstra.myworkoutassistant.shared.HeartRateSource

@Composable
internal fun PermissionRequestDialog(
    title: String,
    message: String,
    continueLabel: String? = null,
    onContinue: () -> Unit,
    onDismiss: () -> Unit,
) {
    val resolvedContinueLabel = continueLabel ?: stringResource(R.string.page_recovery_continue)
    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(
            dismissOnBackPress = true,
            dismissOnClickOutside = false,
            usePlatformDefaultWidth = false,
        ),
    ) {
        Box(
            modifier = Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background),
            contentAlignment = Alignment.Center,
        ) {
            val scrollState = rememberScrollState()
            ScreenScaffold(
                modifier = Modifier.fillMaxSize(),
                scrollState = scrollState,
                overscrollEffect = null,
                scrollIndicator = {
                    ScrollIndicator(
                        state = scrollState,
                        colors = ScrollIndicatorDefaults.colors(
                            indicatorColor = MaterialTheme.colorScheme.onBackground,
                            trackColor = MediumDarkGray,
                        ),
                    )
                },
            ) { contentPadding ->
                RoundSafeScrollableDialogBody(
                    scrollState = scrollState,
                    contentPadding = contentPadding,
                    verticalSpacing = 8.dp,
                ) {
                    Text(
                        text = title,
                        modifier = Modifier.semantics { heading() },
                        style = MaterialTheme.typography.titleMedium,
                        textAlign = TextAlign.Center,
                    )
                    Text(
                        modifier = Modifier.fillMaxWidth(),
                        text = message,
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        textAlign = TextAlign.Center,
                    )
                    // Natural button size (like other dialogs) — fillMaxWidth clips
                    // at the round bezel edges.
                    WearPrimaryButton(
                        text = resolvedContinueLabel,
                        onClick = onContinue,
                    )
                    ButtonWithText(
                        text = stringResource(R.string.components_action_not_now),
                        onClick = onDismiss,
                    )
                }
            }
        }
    }
}

internal fun missingWorkoutPermissions(
    context: Context,
    heartRateSource: HeartRateSource,
    useSamsungHeartRate: Boolean = false,
): List<String> = buildList {
    when {
        // Samsung Health raw trackers need only BODY_SENSORS + ACTIVITY_RECOGNITION
        // on every supported API level (developer-mode HealthPlatform).
        useSamsungHeartRate && heartRateSource == HeartRateSource.WATCH_SENSOR -> {
            if (Build.VERSION.SDK_INT >= 36) {
                // The service switches to its granular permission map when the device runs
                // API 36+: raw PPG/ECG/BIA/EDA then need Samsung's (dangerous-level)
                // READ_ADDITIONAL_HEALTH_DATA and HR need Health Connect grants. Harmless
                // to declare below 36; we only request it where the map actually applies.
                add("com.samsung.android.hardware.sensormanager.permission.READ_ADDITIONAL_HEALTH_DATA")
                add("android.permission.health.READ_HEART_RATE")
                add(Manifest.permission.ACTIVITY_RECOGNITION)
            } else {
                add(Manifest.permission.BODY_SENSORS)
                add(Manifest.permission.ACTIVITY_RECOGNITION)
            }
        }
        heartRateSource == HeartRateSource.WATCH_SENSOR -> add(
            if (Build.VERSION.SDK_INT >= 36) "android.permission.health.READ_HEART_RATE"
            else Manifest.permission.BODY_SENSORS,
        )
        else -> {
            add(Manifest.permission.BLUETOOTH_SCAN)
            add(Manifest.permission.BLUETOOTH_CONNECT)
        }
    }
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
        add(Manifest.permission.POST_NOTIFICATIONS)
    }
}.filter { permission ->
    ContextCompat.checkSelfPermission(context, permission) != PackageManager.PERMISSION_GRANTED
}

@Composable
internal fun workoutPermissionMessage(permissions: List<String>): String {
    val heartRateMessage = stringResource(R.string.components_permission_heart_rate)
    val bluetoothMessage = stringResource(R.string.components_permission_bluetooth)
    val locationMessage = stringResource(R.string.components_permission_location)
    val notificationMessage = stringResource(R.string.components_permission_notifications)
    val movementMessage = stringResource(R.string.components_permission_movement)
    val optionalFooter = stringResource(R.string.components_permission_optional_footer)
    val heartRateRequested = permissions.any {
        it == Manifest.permission.BODY_SENSORS ||
            it == "android.permission.health.READ_HEART_RATE" ||
            it == "com.samsung.android.hardware.sensormanager.permission.READ_ADDITIONAL_HEALTH_DATA"
    }
    return buildList {
        if (heartRateRequested) add(heartRateMessage)
        if (permissions.any {
                it == Manifest.permission.BLUETOOTH_SCAN ||
                    it == Manifest.permission.BLUETOOTH_CONNECT
            }
        ) add(bluetoothMessage)
        if (Manifest.permission.ACCESS_FINE_LOCATION in permissions) {
            add(locationMessage)
        }
        if (Manifest.permission.POST_NOTIFICATIONS in permissions) {
            add(notificationMessage)
        }
        // Movement is the reason for ACTIVITY_RECOGNITION when GPS is part of this request, or
        // when it is the standalone optional step permission (a mid-recording grant recovery).
        // A Samsung Health request already explains it as part of the heart-rate access.
        if (Manifest.permission.ACTIVITY_RECOGNITION in permissions &&
            (Manifest.permission.ACCESS_FINE_LOCATION in permissions || !heartRateRequested)
        ) {
            add(movementMessage)
        }
        add(optionalFooter)
    }.joinToString(" ")
}

@WearDevicePreviews
@Composable
private fun PermissionRequestDialogShortPreview() {
    MaterialTheme(
        colorScheme = darkScheme,
        typography = baseline,
    ) {
        PermissionRequestDialog(
            title = "Permissions needed",
            message = "This workout needs heart rate access.",
            onContinue = {},
            onDismiss = {},
        )
    }
}

@WearDevicePreviews
@Composable
private fun PermissionRequestDialogLongPreview() {
    MaterialTheme(
        colorScheme = darkScheme,
        typography = baseline,
    ) {
        PermissionRequestDialog(
            title = "Heart rate and movement permissions",
            message = "To record heart rate and count movement during this workout, allow body " +
                "sensor and activity recognition access. You can change these permissions later " +
                "in the watch settings.",
            continueLabel = "Continue",
            onContinue = {},
            onDismiss = {},
        )
    }
}
