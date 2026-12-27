package com.gabstra.myworkoutassistant.composables

import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.R

internal const val SENSORS_CONNECTED_DISPLAY_MS = 2_500L

data class ConnectedSensor(private val advertisedName: String, val batteryPercent: Int?) {
    /** Polar appends its serial to the advertised name, which is too long for a title. */
    val name: String = advertisedName.replace(Regex("\\s+[0-9A-F]{8}$"), "")
}

/** Confirmation shown before the workout starts, styled like the sync complete page. */
@Composable
internal fun SensorsConnectedScreen(sensors: List<ConnectedSensor>) {
    val single = sensors.singleOrNull()
    FullScreenLoadingIndicator(
        completed = true,
        text = if (single != null) stringResource(R.string.wear_sensor_connected_one, single.name)
        else stringResource(R.string.wear_sensor_connected_many),
        detailText = single?.batteryPercent?.let { stringResource(R.string.wear_sensor_battery, it) },
    ) {
        if (single == null) {
            sensors.forEach { sensor ->
                Text(
                    text = sensor.batteryPercent?.let {
                        stringResource(R.string.wear_sensor_name_battery, sensor.name, it)
                    } ?: sensor.name,
                    style = MaterialTheme.typography.bodySmall,
                    textAlign = TextAlign.Center,
                    maxLines = 1,
                )
            }
        }
    }
}
