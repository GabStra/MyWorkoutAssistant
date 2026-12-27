package com.gabstra.myworkoutassistant.workout

import androidx.compose.foundation.ExperimentalFoundationApi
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
    Column(
        modifier = Modifier
            .fillMaxSize()
            .clickable(enabled = !hasReading, onClick = onRetry)
            .padding(horizontal = 16.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(16.dp, Alignment.CenterVertically),
    ) {
        Text("$displayLabel (W)", style = MaterialTheme.typography.titleMedium, color = secondary)
        if (hasReading) {
            Text(
                text = watts?.toString() ?: "—",
                style = MaterialTheme.typography.displayLarge.copy(
                    fontSize = MaterialTheme.typography.displayLarge.fontSize * 2,
                    lineHeight = MaterialTheme.typography.displayLarge.lineHeight * 2,
                ),
                modifier = Modifier.combinedClickable(onClick = {}, onLongClick = onChangeDisplayMode),
            )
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
