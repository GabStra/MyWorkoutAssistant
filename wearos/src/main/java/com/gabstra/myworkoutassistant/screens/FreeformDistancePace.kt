package com.gabstra.myworkoutassistant.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.preview.WearPreviewDevices
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.dp
import androidx.wear.compose.material3.MaterialTheme
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.SetValueSection
import com.gabstra.myworkoutassistant.composables.TightNumericText
import com.gabstra.myworkoutassistant.composables.wearMeasurement
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.presentation.theme.numeralMicro
import com.gabstra.myworkoutassistant.shared.running.DistanceUnit
import com.gabstra.myworkoutassistant.shared.running.defaultDistanceUnit
import kotlin.math.roundToInt

/**
 * Distance + average pace readout for freeform running, shown below the calories block.
 *
 * Formatting, units and typography mirror the running set screen's live-recording cells:
 * `run_label_distance` / `run_label_avg_pace` headers in `bodyExtraSmall`, values as
 * `TightNumericText` in `numeralMicro`, two-decimal unit distances and mm:ss pace, with the
 * same em-dash placeholders for missing data. Invalid or non-positive measurements never
 * invent numbers: they render the running screen's "—" / "—:—" placeholders, and callers who
 * prefer to hide the block decide that themselves before showing this component.
 *
 * Layout: the two metric cells sit side by side when both fit the available width, measured
 * with the current font scale so localized labels and accessibility text sizes are included.
 * When they do not fit they stay side by side in equal columns and may wrap their labels.
 *
 * [distanceUnit] keeps the fixed three-argument call contract callable positionally while
 * letting the caller pass the current preference — pass `viewModel.workoutStore.distanceUnit`
 * like the running set screen does. When null it falls back to [defaultDistanceUnit], which is
 * exactly the `workoutStore.distanceUnit` default, so units only diverge if the caller skips
 * the preference. Distance and pace always use the same unit.
 *
 * [paceDistanceMeters] is the numerator for the pace only. A moving pace is measured over the
 * step-supported movement intervals, while the distance cell keeps reporting the full accepted
 * GPS distance; it defaults to [distanceMeters] for callers without a separate moving distance.
 */
@Composable
internal fun FreeformDistancePace(
    distanceMeters: Double,
    elapsedMillis: Long,
    modifier: Modifier = Modifier,
    distanceUnit: DistanceUnit? = null,
    isMovingPace: Boolean = false,
    paceDistanceMeters: Double = distanceMeters,
    largerValues: Boolean = false,
    stacked: Boolean = false,
) {
    val unit = distanceUnit ?: defaultDistanceUnit()
    val unitLabel = unit.abbreviation()
    val labelStyle = MaterialTheme.typography.bodyExtraSmall
    val valueStyle = if (largerValues && LocalDensity.current.fontScale <= 1.1f) {
        MaterialTheme.typography.numeralExtraSmall
    } else {
        MaterialTheme.typography.numeralMicro
    }

    val distanceLabel = stringResource(R.string.run_label_distance)
    val paceLabel = stringResource(
        if (isMovingPace) R.string.run_label_moving_pace else R.string.run_label_avg_pace,
    )
    // Equal-column layouts have roughly half the width. Keep the moving-pace meaning while
    // avoiding a two-line label that grows the block back over the freeform viewport edge.
    val compactPaceLabel = stringResource(
        if (isMovingPace) R.string.run_label_moving_pace_compact else R.string.run_label_avg_pace,
    )
    val distance = formatFreeformDistanceValue(distanceMeters, unit)
    val distanceValue = wearMeasurement(distance, unitLabel)
    val paceValue = wearMeasurement(formatFreeformAveragePaceValue(elapsedMillis, paceDistanceMeters, unit), "/$unitLabel")
    val distanceDescription = if (distance == DistanceUnavailableValue) {
        stringResource(R.string.run_distance_unavailable)
    } else {
        "$distance $unitLabel"
    }

    val distanceCell: @Composable () -> Unit = {
        MetricCell(
            label = distanceLabel,
            value = distanceValue,
            labelStyle = labelStyle,
            valueStyle = valueStyle,
            valueModifier = Modifier.semantics { contentDescription = distanceDescription },
        )
    }
    val paceCell: @Composable (String) -> Unit = { label ->
        MetricCell(
            label = label,
            value = paceValue,
            labelStyle = labelStyle,
            valueStyle = valueStyle,
        )
    }

    // Measure like LabeledNumericValue: single-line natural widths at the current font scale,
    // so accessibility scaling and longer localized labels drive the fallback decision.
    val measurer = rememberTextMeasurer()
    fun naturalWidth(text: AnnotatedString, style: TextStyle): Int =
        measurer.measure(text, style, maxLines = 1, softWrap = false).size.width

    // Each cell is a centered column, so its required width is its wider part.
    val requiredWidth = maxOf(naturalWidth(AnnotatedString(distanceLabel), labelStyle), naturalWidth(distanceValue, valueStyle)) +
        maxOf(naturalWidth(AnnotatedString(paceLabel), labelStyle), naturalWidth(paceValue, valueStyle)) +
        with(LocalDensity.current) { FreeformMetricCellGap.toPx() }.toInt()

    if (stacked) {
        Column(modifier = modifier.fillMaxWidth(),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(12.dp)) {
            distanceCell()
            paceCell(paceLabel)
        }
        return
    }

    BoxWithConstraints(modifier = modifier, contentAlignment = Alignment.Center) {
        // A round screen narrows toward the lower edge, where these metrics appear.
        val fitsSideBySide = constraints.maxWidth == Constraints.Infinity ||
            constraints.maxWidth * 0.75f >= requiredWidth
        if (fitsSideBySide) {
            Row(horizontalArrangement = Arrangement.spacedBy(FreeformMetricCellGap, Alignment.CenterHorizontally)) {
                distanceCell()
                paceCell(paceLabel)
            }
        } else {
            // Values never wrap, so a long one must step down to stay inside its half column.
            val columnWidth = (constraints.maxWidth -
                with(LocalDensity.current) { FreeformMetricCellCompactGap.roundToPx() }) / 2
            val fittedValueStyle = if (
                maxOf(naturalWidth(distanceValue, valueStyle), naturalWidth(paceValue, valueStyle)) <= columnWidth
            ) valueStyle else MaterialTheme.typography.numeralMicro
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(FreeformMetricCellCompactGap),
                verticalAlignment = Alignment.Top,
            ) {
                Box(modifier = Modifier.weight(1f), contentAlignment = Alignment.Center) {
                    MetricCell(
                        label = distanceLabel,
                        value = distanceValue,
                        labelStyle = labelStyle,
                        valueStyle = fittedValueStyle,
                        valueModifier = Modifier.semantics { contentDescription = distanceDescription },
                    )
                }
                Box(modifier = Modifier.weight(1f), contentAlignment = Alignment.Center) {
                    MetricCell(
                        label = compactPaceLabel,
                        value = paceValue,
                        labelStyle = labelStyle,
                        valueStyle = fittedValueStyle,
                    )
                }
            }
        }
    }
}

/** One stacked label/value cell, identical in style to the running set screen's cells. */
@Composable
private fun MetricCell(
    label: String,
    value: AnnotatedString,
    labelStyle: TextStyle,
    valueStyle: TextStyle,
    modifier: Modifier = Modifier,
    valueModifier: Modifier = Modifier,
) {
    SetValueSection(
        label = label,
        headerStyle = labelStyle,
        modifier = modifier,
    ) {
        TightNumericText(
            text = value,
            style = valueStyle,
            modifier = valueModifier,
            textAlign = TextAlign.Center,
            color = MaterialTheme.colorScheme.onBackground,
        )
    }
}

// Same side-by-side gap the running set screen's live distance/pace row uses.
private val FreeformMetricCellGap = 10.dp

private val FreeformMetricCellCompactGap = 6.dp

private const val DistanceUnavailableValue = "—"
private const val PaceUnavailableValue = "—:—"

/**
 * Distance value in the user's unit with two decimals, formatted exactly like the running set
 * screen. Missing or unusable measurements (zero, negatives, NaN/Infinity) render the em-dash
 * placeholder instead of an invented number.
 */
internal fun formatFreeformDistanceValue(meters: Double, distanceUnit: DistanceUnit): String =
    meters.takeIf { it > 0.0 && it.isFinite() }
        ?.let { "%.2f".format(it / distanceUnit.metersPerUnit()) }
        ?: DistanceUnavailableValue

/**
 * Pace as mm:ss per distance unit, matching the running set screen: a meaningful pace needs a
 * positive measured time and at least half a unit's 1/200 guard (5 m per km, ~8 m per mi).
 * Zero, negative or non-finite time renders "—:—" because movement was not measured; returning
 * "00:00" would invent an infinitely fast pace. Invalid distance renders the same placeholder.
 */
internal fun formatFreeformAveragePaceValue(
    elapsedMillis: Long,
    distanceMeters: Double,
    distanceUnit: DistanceUnit,
): String {
    if (elapsedMillis <= 0L) return PaceUnavailableValue
    val validMeters = distanceMeters.takeIf { it > 0.0 && it.isFinite() } ?: return PaceUnavailableValue
    val metersPerUnit = distanceUnit.metersPerUnit()
    if (validMeters < metersPerUnit / 200.0) return PaceUnavailableValue
    val secondsPerUnit =
        (elapsedMillis / 1000.0 / (validMeters / metersPerUnit)).roundToInt()
    return "%02d:%02d".format(secondsPerUnit / 60, secondsPerUnit % 60)
}

private fun DistanceUnit.abbreviation(): String = when (this) {
    DistanceUnit.KILOMETERS -> "km"
    DistanceUnit.MILES -> "mi"
}

private fun DistanceUnit.metersPerUnit(): Double = when (this) {
    DistanceUnit.KILOMETERS -> 1_000.0
    DistanceUnit.MILES -> 1_609.344
}

@Preview(
    name = "Freeform distance and pace [Watch4 40mm]",
    group = "FreeformDistancePace",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Freeform distance and pace [Watch7 44mm]",
    group = "FreeformDistancePace",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun FreeformDistancePacePreview() {
    MyWorkoutAssistantTheme {
        Box(
            modifier = Modifier.fillMaxSize(),
            contentAlignment = Alignment.Center,
        ) {
            FreeformDistancePace(
                distanceMeters = 1_080.0,
                elapsedMillis = 600_000L,
                distanceUnit = DistanceUnit.KILOMETERS,
            )
        }
    }
}
