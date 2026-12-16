package com.gabstra.myworkoutassistant.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.text.BasicText
import androidx.compose.foundation.text.TextAutoSize
import androidx.compose.runtime.Composable
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.SensorsOff
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.em
import androidx.compose.ui.unit.sp
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.Dp
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.LocalTextStyle
import androidx.wear.compose.material3.Text
import androidx.wear.compose.material3.Icon
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.presentation.theme.tertiaryContent
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.SetValueSection
import com.gabstra.myworkoutassistant.composables.TightNumericText
import com.gabstra.myworkoutassistant.presentation.theme.numeralMicro
import com.gabstra.myworkoutassistant.composables.FadingText
import com.gabstra.myworkoutassistant.preview.WearPreviewDevices
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerStatus
import com.gabstra.myworkoutassistant.shared.MediumDarkGray

internal fun CyclingPowerStatus.compactLabelRes(): Int = when (this) {
    CyclingPowerStatus.IDLE -> R.string.wear_power_compact_select
    CyclingPowerStatus.SCANNING -> R.string.wear_power_compact_searching
    CyclingPowerStatus.CONNECTING -> R.string.wear_power_compact_connecting
    CyclingPowerStatus.SUBSCRIBED, CyclingPowerStatus.STREAMING -> R.string.wear_power_compact_waiting
    CyclingPowerStatus.RETRYING -> R.string.wear_power_compact_retrying
    CyclingPowerStatus.PERMISSION_REQUIRED -> R.string.wear_power_compact_permission
    CyclingPowerStatus.BLUETOOTH_UNAVAILABLE -> R.string.wear_power_compact_bluetooth
    CyclingPowerStatus.UNSUPPORTED -> R.string.wear_power_compact_unsupported
    CyclingPowerStatus.AMBIGUOUS -> R.string.wear_power_ambiguous
    CyclingPowerStatus.FAILED -> R.string.wear_power_compact_failed
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
internal fun WorkoutCyclingPowerPage(
    watts: Int?,
    cadence: String,
    left: String,
    right: String,
    statusText: String,
    targetText: String?,
    sensorDisconnected: Boolean = false,
    hasReading: Boolean = watts != null,
    displayLabel: String? = null,
    onChangeDisplayMode: () -> Unit = {},
    retryEnabled: Boolean = false,
    onRetry: () -> Unit = {},
) {
    BoxWithConstraints(
        modifier = Modifier.fillMaxSize().testTag("cycling-power-overlay")
            .clickable(enabled = retryEnabled, onClick = onRetry),
    ) {
        val secondary = MaterialTheme.colorScheme.tertiaryContent
        // Scale the supporting metrics, not the primary number. The pager has
        // already removed the timer and heart-rate rows from these constraints.
        val scale = (maxWidth / 198.dp).coerceIn(0.9f, 1.2f)
        val groupGap = (maxHeight * 0.2f - 18.dp).coerceIn(5.dp, 16.dp)
        val metricHeader = MaterialTheme.typography.bodyExtraSmall.let {
            it.copy(fontSize = it.fontSize * scale, lineHeight = it.lineHeight * scale)
        }
        val metricValue = MaterialTheme.typography.numeralMicro.let {
            it.copy(fontSize = it.fontSize * scale, lineHeight = it.lineHeight * scale)
        }
        val labelStyle = MaterialTheme.typography.bodySmall.copy(
            fontSize = MaterialTheme.typography.bodySmall.fontSize * scale,
            color = MaterialTheme.colorScheme.onSurface, textAlign = TextAlign.Center, lineHeight = 1.2.em,
        )
        val labelSizing = TextAutoSize.StepBased(minFontSize = 9.sp, maxFontSize = labelStyle.fontSize)
        // The pager already reserves the timer and heart-rate rows. The round mask
        // leaves less width for the first and last lines than at the centre.
        Column(
            modifier = Modifier.fillMaxSize().padding(top = 5.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(5.dp, Alignment.Top),
        ) {
            val powerLabel = displayLabel ?: stringResource(R.string.wear_power_page_label)
            BasicText("$powerLabel (W)",
                modifier = Modifier.fillMaxWidth(0.58f), style = labelStyle.copy(color = secondary),
                maxLines = 1, autoSize = labelSizing)
            if (watts == null && sensorDisconnected) {
                Icon(Icons.Filled.SensorsOff, contentDescription = stringResource(R.string.chart_cd_disconnected),
                    modifier = Modifier.size(24.dp).testTag("cycling-power-disconnected"), tint = MediumDarkGray)
            } else if (!hasReading) {
                Text(statusText, textAlign = TextAlign.Center, style = MaterialTheme.typography.labelSmall)
            } else {
                TightNumericText(
                    text = watts?.toString() ?: "—",
                    style = MaterialTheme.typography.numeralSmall,
                    modifier = Modifier.fillMaxWidth(0.69f)
                        .combinedClickable(onClick = {}, onLongClick = onChangeDisplayMode),
                )
            }
            targetText?.let {
                BasicText(it, modifier = Modifier.fillMaxWidth(0.69f), style = labelStyle.copy(color = secondary),
                    maxLines = 1, autoSize = labelSizing)
            }
            if (hasReading) {
                Row(
                    modifier = Modifier.padding(top = groupGap - 5.dp).fillMaxWidth(0.76f),
                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    SetValueSection(
                        label = stringResource(R.string.wear_power_page_cadence),
                        headerStyle = metricHeader,
                        modifier = Modifier.weight(1.15f),
                    ) {
                        TightNumericText(text = cadence, style = metricValue)
                    }
                    SetValueSection(
                        label = stringResource(R.string.wear_power_page_balance),
                        headerStyle = metricHeader,
                        modifier = Modifier.weight(1f),
                    ) {
                        TightNumericText(text = "$left/$right", style = metricValue)
                    }
                }
            }
        }
    }
}

@Composable
internal fun WorkoutTimedCueOverlay(text: String, maxWidth: Dp, modifier: Modifier = Modifier) {
    Box(
        modifier = modifier.testTag("timed-cue-overlay").widthIn(max = maxWidth).padding(horizontal = 4.dp),
    ) {
        Box {
            val style = LocalTextStyle.current.merge(
                MaterialTheme.typography.bodySmall.copy(fontSize = 10.sp, lineHeight = 10.sp)
            )
            // Leave a little room for differences between measured advance and painted glyphs.
            val width = with(LocalDensity.current) { (maxWidth - 4.dp).roundToPx().coerceAtLeast(1) }
            val words = text.trim().split(Regex("\\s+")).filter { it.isNotEmpty() }
            val measurer = rememberTextMeasurer()
            fun fits(line: String): Boolean = measurer.measure(
                line, style = style, softWrap = false, maxLines = 1,
            ).size.width <= width
            var nextWord = 0
            fun nextLine(): String {
                if (nextWord >= words.size) return ""
                var line = words[nextWord++]
                while (nextWord < words.size && fits("$line ${words[nextWord]}")) {
                    line += " ${words[nextWord++]}"
                }
                return line
            }
            val first = nextLine()
            val rest = words.drop(nextWord).joinToString(" ")
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                listOf(first, rest).filter { it.isNotEmpty() }.forEach { line ->
                    if (fits(line)) Text(line, textAlign = TextAlign.Center,
                        modifier = Modifier.testTag("cue-line"), color = MaterialTheme.colorScheme.onSurface,
                        style = style, maxLines = 1, softWrap = false)
                    else FadingText(line, modifier = Modifier.testTag("cue-line"), style = style, color = MaterialTheme.colorScheme.onSurface,
                        textAlign = TextAlign.Center)
                }
            }
        }
    }
}

@Composable
internal fun WorkoutPowerCueVisualScenario(showCue: Boolean, italian: Boolean = false,
    openPowerPage: Boolean = false,
    cadence: String = "90",
    cueText: String = "Hold steady and keep your cadence smooth. Make tiny knob turns as the pad warms up.") {
    MyWorkoutAssistantTheme {
        Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)) {
            ExerciseScreenPreviewScenario(
                ExercisePreviewScenario("power_cue", ExercisePreviewSetType.TIMED_DURATION,
                    timedElapsedMillis = 35_000, openPowerPage = openPowerPage),
                Modifier.fillMaxSize(),
                timedCue = if (showCue) cueText else null,
                includeWorkoutHeader = true,
                powerPage = {
                    WorkoutCyclingPowerPage(
                        watts = 185,
                        displayLabel = stringResource(R.string.wear_power_display_three_second),
                        cadence = cadence, left = "49", right = "51", statusText = "",
                        targetText = if (italian) "OBIETTIVO: 160–200 W" else
                            stringResource(R.string.wear_power_target_range, 160, 200),
                    )
                },
            )
        }
    }
}

@Preview(name = "Power [Watch4]", device = WearPreviewDevices.GALAXY_WATCH4_40MM, showBackground = true)
@Preview(name = "Power [Watch7]", device = WearPreviewDevices.GALAXY_WATCH7_44MM, showBackground = true)
@Composable
private fun WorkoutPowerPreview() = WorkoutPowerCueVisualScenario(showCue = false, openPowerPage = true)

@Preview(name = "No cadence [Watch4]", device = WearPreviewDevices.GALAXY_WATCH4_40MM, showBackground = true)
@Preview(name = "No cadence [Watch7]", device = WearPreviewDevices.GALAXY_WATCH7_44MM, showBackground = true)
@Composable
private fun WorkoutPowerPreviewNoCadence() =
    WorkoutPowerCueVisualScenario(showCue = false, openPowerPage = true, cadence = "—")

@Preview(name = "Timed cue [Watch4]", device = WearPreviewDevices.GALAXY_WATCH4_40MM, showBackground = true)
@Preview(name = "Timed cue [Watch7]", device = WearPreviewDevices.GALAXY_WATCH7_44MM, showBackground = true)
@Composable
private fun WorkoutCuePreview() = WorkoutPowerCueVisualScenario(true)
