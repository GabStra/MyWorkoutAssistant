package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.R

internal const val SENSORS_CONNECTED_DISPLAY_MS = 2_500L

internal data class ConnectedSensor(private val advertisedName: String, val batteryPercent: Int?) {
    /** Polar appends its serial to the advertised name, which is too long for a title. */
    val name: String = advertisedName.replace(Regex("\\s+[0-9A-F]{8}$"), "")
}

/** Confirmation shown before the workout starts, styled like the sync complete page. */
@Composable
internal fun SensorsConnectedScreen(sensors: List<ConnectedSensor>) {
    val single = sensors.singleOrNull()
    Column(
        modifier = Modifier.padding(horizontal = 24.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Icon(
            imageVector = Icons.Filled.CheckCircle,
            contentDescription = null,
            tint = MaterialTheme.colorScheme.primary,
            modifier = Modifier.size(96.dp),
        )
        Text(
            text = if (single != null) stringResource(R.string.sensor_connected_one, single.name)
            else stringResource(R.string.sensor_connected_many),
            style = MaterialTheme.typography.titleLarge,
            textAlign = TextAlign.Center,
        )
        val details = if (single != null) {
            listOfNotNull(single.batteryPercent?.let { stringResource(R.string.sensor_battery, it) })
        } else {
            sensors.map { sensor ->
                sensor.batteryPercent?.let { stringResource(R.string.sensor_name_battery, sensor.name, it) }
                    ?: sensor.name
            }
        }
        details.forEach {
            Text(
                text = it,
                style = MaterialTheme.typography.bodyLarge,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                textAlign = TextAlign.Center,
            )
        }
    }
}
