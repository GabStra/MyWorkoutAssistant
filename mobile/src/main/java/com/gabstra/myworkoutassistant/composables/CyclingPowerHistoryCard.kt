package com.gabstra.myworkoutassistant.composables

import com.gabstra.myworkoutassistant.ui.theme.tertiaryContent

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.cycling.cyclingPowerChartSegments
import com.gabstra.myworkoutassistant.formatTime
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerHistorySample
import com.patrykandpatrick.vico.compose.cartesian.data.CartesianChartModel
import com.patrykandpatrick.vico.compose.cartesian.data.CartesianValueFormatter
import com.patrykandpatrick.vico.compose.cartesian.data.LineCartesianLayerModel

@Composable
internal fun CyclingPowerHistoryCard(
    samples: List<CyclingPowerHistorySample>,
    onInteractionChange: (Boolean) -> Unit,
) {
    if (samples.isEmpty()) return
    if (samples.size == 1) {
        StyledCard(modifier = Modifier.fillMaxWidth()) {
            Column(modifier = Modifier.padding(vertical = 8.dp)) {
                Text(
                    text = stringResource(R.string.cycling_power_chart_title),
                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 4.dp),
                    style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold),
                )
                CyclingPowerSummary(samples, showTimeOrigin = false)
            }
        }
        return
    }
    val segments = remember(samples) { cyclingPowerChartSegments(samples) }
    val model = remember(segments) {
        CartesianChartModel(LineCartesianLayerModel.build {
            segments.forEach { segment ->
                series(x = segment.map { it.elapsedSeconds }, y = segment.map { it.watts })
            }
        })
    }
    Column(modifier = Modifier.fillMaxWidth()) {
        StandardChart(
            cartesianChartModel = model,
            title = stringResource(R.string.cycling_power_chart_title),
            minValue = minOf(0.0, samples.minOf { it.watts }.toDouble() - 1.0),
            maxValue = maxOf(1.0, samples.maxOf { it.watts }.toDouble() + 1.0),
            markerTextFormatter = { "${it.toInt()} W" },
            startAxisValueFormatter = CartesianValueFormatter { _, value, _ -> value.toInt().toString() },
            bottomAxisValueFormatter = CartesianValueFormatter { _, value, _ -> formatTime(value.toInt()) },
            onInteractionChange = onInteractionChange,
            sharpLines = true,
            showPoints = true,
            footer = {
                CyclingPowerSummary(samples, showTimeOrigin = true)
            },
        )
    }
}

@Composable
private fun CyclingPowerSummary(samples: List<CyclingPowerHistorySample>, showTimeOrigin: Boolean) {
    Column(modifier = Modifier.padding(bottom = 8.dp)) {
        if (showTimeOrigin) {
            Text(
                text = stringResource(R.string.cycling_power_chart_time_origin),
                modifier = Modifier.padding(horizontal = 12.dp, vertical = 4.dp),
                style = MaterialTheme.typography.bodySmall,
            )
        }
        Text(
            text = styledMetricSuffixes(
                pluralStringResource(R.plurals.cycling_power_history_summary, samples.size,
                    samples.map { it.watts }.average().toInt(), samples.maxOf { it.watts }, samples.size),
                MaterialTheme.colorScheme.tertiaryContent, "W"
            ),
            modifier = Modifier.padding(horizontal = 12.dp, vertical = 4.dp),
            style = MaterialTheme.typography.bodyMedium,
        )
        if (samples.none { it.exerciseId != null && it.segmentId != null && it.elapsedRealtimeNanos != null }) {
            Text(
                text = stringResource(R.string.cycling_power_legacy_attribution),
                modifier = Modifier.padding(horizontal = 12.dp, vertical = 4.dp),
                style = MaterialTheme.typography.bodySmall,
            )
        }
    }
}
