package com.gabstra.myworkoutassistant.workout

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.height
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerTarget
import com.gabstra.myworkoutassistant.shared.cycling.ftpPercent
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.R

/** Phone counterpart of the watch's power page. */
@OptIn(ExperimentalFoundationApi::class)
@Composable
internal fun CyclingPowerPage(
    watts: Int?,
    ftpWatts: Int?,
    target: CyclingPowerTarget?,
    hasReading: Boolean,
    displayLabel: String,
    statusText: String,
    targetText: String?,
    cadence: String,
    leftBalance: Int?,
    onChangeDisplayMode: () -> Unit,
    onRetry: () -> Unit,
) {
    val secondary = MaterialTheme.colorScheme.onSurfaceVariant
    val baseline = ftpWatts?.takeIf { it > 0 }
    var showPercent by remember(baseline) { mutableStateOf(baseline != null) }
    val percent = watts?.let { ftpPercent(it, baseline) }
    Column(
        modifier = Modifier
            .fillMaxSize()
            .clickable(enabled = !hasReading, onClick = onRetry)
            .padding(horizontal = 16.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(16.dp, Alignment.CenterVertically),
    ) {
        val unit = if (showPercent) "% FTP" else "W"
        Text("$displayLabel ($unit)", style = MaterialTheme.typography.titleMedium, color = secondary)
        if (hasReading) {
            Text(
                text = (if (showPercent) percent else watts)?.toString() ?: "—",
                style = MaterialTheme.typography.displayLarge.copy(
                    fontSize = MaterialTheme.typography.displayLarge.fontSize * 2,
                    lineHeight = MaterialTheme.typography.displayLarge.lineHeight * 2,
                ),
                modifier = Modifier.combinedClickable(
                    onClick = { if (baseline != null) showPercent = !showPercent },
                    onLongClick = onChangeDisplayMode,
                ),
            )
            if (baseline != null && watts != null) {
                val track = MaterialTheme.colorScheme.surfaceVariant
                val fill = MaterialTheme.colorScheme.primary
                val goal = MaterialTheme.colorScheme.tertiary
                Canvas(Modifier.fillMaxWidth().height(12.dp)) {
                    fun x(value: Int) = size.width * (value.toFloat() / baseline).coerceIn(0f, 1f)
                    drawRect(track)
                    drawRect(fill, size = Size(x(watts), size.height))
                    target?.let {
                        val left = x(it.minimumWatts)
                        val right = x(it.maximumWatts)
                        drawRect(goal, Offset(left, 0f), Size((right - left).coerceAtLeast(1f), size.height / 3))
                    }
                }
            }
        } else {
            Text(statusText, style = MaterialTheme.typography.titleLarge, textAlign = TextAlign.Center)
        }
        targetText?.let {
            Text(it, style = MaterialTheme.typography.titleMedium, color = secondary, textAlign = TextAlign.Center)
        }
        if (hasReading) {
            Row(Modifier.fillMaxWidth()) {
                SetValueSection(stringResource(R.string.cycling_power_page_cadence), Modifier.weight(1f)) {
                    Text(cadence, style = MaterialTheme.typography.displaySmall)
                }
                SetValueSection(stringResource(R.string.cycling_power_page_balance), Modifier.weight(1f)) {
                    Text(
                        text = leftBalance?.let { "$it/${100 - it}" } ?: "—/—",
                        style = MaterialTheme.typography.displaySmall,
                    )
                }
            }
        }
    }
}
