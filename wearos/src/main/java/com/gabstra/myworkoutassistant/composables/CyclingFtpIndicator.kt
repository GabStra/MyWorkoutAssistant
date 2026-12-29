package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.layout.padding
import androidx.wear.compose.material3.CircularProgressIndicator
import androidx.wear.compose.material3.ProgressIndicatorDefaults
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.text.BasicText
import androidx.compose.foundation.text.TextAutoSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.ProgressBarRangeInfo
import androidx.compose.ui.semantics.progressBarRangeInfo
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.wear.compose.material3.MaterialTheme
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.shared.Green
import com.gabstra.myworkoutassistant.presentation.theme.numeralMicro
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerTarget
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerTargetStatus
import com.gabstra.myworkoutassistant.shared.cycling.ftpPercent
import kotlinx.coroutines.delay

internal data class WorkoutTargetAlert(val status: HeartRateStatus?, val message: String? = null)

@Composable
internal fun workoutTargetAlert(
    hrStatus: HeartRateStatus?,
    showPower: Boolean,
    watts: Int?,
    target: CyclingPowerTarget?,
): WorkoutTargetAlert {
    val warning = powerWarning(if (showPower) watts else null, target)
    if (!showPower || hrStatus == HeartRateStatus.OUT_OF_MAX) return WorkoutTargetAlert(hrStatus)
    return when (warning) {
        CyclingPowerTargetStatus.ABOVE -> WorkoutTargetAlert(
            HeartRateStatus.HIGHER_THAN_TARGET, stringResource(R.string.wear_power_above))
        CyclingPowerTargetStatus.BELOW -> WorkoutTargetAlert(
            HeartRateStatus.LOWER_THAN_TARGET, stringResource(R.string.wear_power_below))
        else -> WorkoutTargetAlert(null)
    }
}

/** Ignore the ramp to target and short excursions. A change of watts in one band keeps its timer. */
@Composable
private fun powerWarning(watts: Int?, target: CyclingPowerTarget?): CyclingPowerTargetStatus? {
    val band = watts?.let { target?.classify(it) }
    var reached by remember(target, watts != null) { mutableStateOf(false) }
    var warning by remember(target, band) { mutableStateOf<CyclingPowerTargetStatus?>(null) }
    LaunchedEffect(target, band) {
        if (band == null || (band == CyclingPowerTargetStatus.BELOW && !reached)) return@LaunchedEffect
        delay(5000)
        if (band == CyclingPowerTargetStatus.IN_RANGE) reached = true else warning = band
    }
    return warning
}

@Composable
internal fun CyclingFtpIndicator(
    modifier: Modifier,
    watts: Int?,
    ftpWatts: Int?,
    target: CyclingPowerTarget?,
    showPercent: Boolean,
    onToggleUnits: () -> Unit,
    onShowHeartRate: () -> Unit,
) {
    val percent = watts?.let { ftpPercent(it, ftpWatts) }
    val hasFtp = ftpWatts != null && ftpWatts > 0
    val inRange = watts != null && target?.classify(watts) == CyclingPowerTargetStatus.IN_RANGE
    val accent = Green
    val track = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.23f)
    val color = if (inRange) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onBackground
    val readout = when {
        watts == null -> AnnotatedString("—")
        showPercent && percent != null -> wearMeasurement("$percent%", "FTP")
        else -> wearMeasurement(watts.toString(), "W")
    }
    Box(modifier, contentAlignment = Alignment.BottomCenter) {
        // The arc saturates at FTP. The readout and classification retain above-threshold power.
        if (hasFtp && percent != null) {
            val progress = percent.coerceIn(0, 100).toFloat()
            CircularProgressIndicator(
                progress = { progress / 100f },
                modifier = Modifier.fillMaxSize().padding(10.dp).testTag("ftp-arc").semantics {
                    progressBarRangeInfo = ProgressBarRangeInfo(progress, 0f..100f)
                },
                colors = ProgressIndicatorDefaults.colors(indicatorColor = accent, trackColor = track),
                strokeWidth = WorkoutTrackWidth,
                startAngle = 130f,
                endAngle = 230f,
            )
            if (target != null && ftpWatts != null) {
                val low = (target.minimumWatts * 100f / ftpWatts).coerceIn(0f, 100f)
                val high = (target.maximumWatts * 100f / ftpWatts).coerceIn(0f, 100f)
                WorkoutTargetArc(130f + low, 130f + high, inRange, Modifier.testTag("ftp-target"))
            }
        }
        val height = WorkoutPagerLayoutTokens.HeartRateReadoutHeight
        Box(
            modifier = Modifier.width(minOf(132.dp, LocalConfiguration.current.screenWidthDp.dp * 0.56f))
                .height(height).offset(y = -(WorkoutPagerLayoutTokens.HeartRateReadoutCenter - height / 2))
                .testTag("ftp-readout")
                .combinedClickable(
                    onClick = { if (hasFtp) onToggleUnits() },
                    onLongClick = onShowHeartRate,
                    onLongClickLabel = stringResource(R.string.chart_cd_change_hr_source),
                ),
            contentAlignment = Alignment.Center,
        ) {
            val style = MaterialTheme.typography.numeralMicro
            BasicText(readout, maxLines = 1, style = style.copy(color = color, textAlign = TextAlign.Center),
                autoSize = TextAutoSize.StepBased(minFontSize = 10.sp, maxFontSize = style.fontSize))
        }
    }
}
