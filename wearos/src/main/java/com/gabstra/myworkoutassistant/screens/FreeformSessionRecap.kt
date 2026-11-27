package com.gabstra.myworkoutassistant.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.preview.WearPreviewDevices
import androidx.compose.ui.unit.dp
import androidx.wear.compose.material3.MaterialTheme
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.SetValueSection
import com.gabstra.myworkoutassistant.composables.TightNumericText
import com.gabstra.myworkoutassistant.composables.TimeViewer
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.presentation.theme.numeralMicro
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureRunSummary
import com.gabstra.myworkoutassistant.shared.running.DistanceUnit

/**
 * End-of-freeform-session recap block: duration, optional distance + pace, optional calories.
 *
 * Pure presentation for data the caller has already resolved (the same omission
 * contract as `StructuredWorkoutRecap`): a null `distanceMeters` or `caloriesText`
 * hides that block entirely instead of showing placeholders, so nothing is ever
 * invented after the fact. Non-null distance values are formatted by the existing
 * [FreeformDistancePace] component, which keeps its own em-dash placeholders for
 * unusable measurements; `caloriesText` is rendered verbatim because the caller
 * supplies it already localized (e.g. the recording screen's kcal estimate line).
 *
 * Typography mirrors the established recap/readout language: `wear_recap_time` and
 * `wear_recap_calories` labels in `bodyExtraSmall` via [SetValueSection], the
 * duration in [TimeViewer] with `numeralSmall` like the live freeform timer, and
 * the calorie value as [TightNumericText] in `numeralMicro` like the live block.
 *
 * [isMovingPace] selects the label that matches the supplied [paceDurationMillis]. New sessions
 * pass true and their confirmed movement time; legacy sessions keep the historical average-pace
 * label and total duration so their stored numbers stay meaningful.
 *
 * Layout: time and calories share one compact row, followed by the distance/pace pair. The
 * previous single column needed four stacked label+value rows plus section gaps; on a Watch 4
 * recap viewport that split the distance/pace labels from their values at the scroll edge.
 * Two paired rows keep every label next to its value in roughly half the height while still
 * scrolling for accessibility font scales. The [modifier] applies to the scrolling container;
 * keep any page-level padding outside it so the inset scrolls with the content.
 */
@Composable
internal fun FreeformSessionRecap(
    durationMillis: Long?,
    distanceMeters: Double?,
    caloriesText: String?,
    distanceUnit: DistanceUnit,
    modifier: Modifier = Modifier,
    paceDurationMillis: Long? = durationMillis,
    isMovingPace: Boolean = false,
    paceDistanceMeters: Double? = distanceMeters,
) {
    val labelStyle = MaterialTheme.typography.bodyExtraSmall
    val durationSeconds = durationMillis?.coerceAtLeast(0L)?.div(1_000L)
        ?.coerceAtMost(Int.MAX_VALUE.toLong())?.toInt()

    val timeSection: @Composable () -> Unit = {
        if (durationSeconds != null) {
            SetValueSection(
                label = stringResource(R.string.wear_recap_time),
                headerStyle = labelStyle,
            ) {
                TimeViewer(
                    seconds = durationSeconds,
                    color = MaterialTheme.colorScheme.onBackground,
                    style = MaterialTheme.typography.numeralSmall,
                )
            }
        }
    }
    val caloriesSection: @Composable () -> Unit = {
        val calories = caloriesText
        if (calories != null) {
            SetValueSection(
                label = stringResource(R.string.wear_recap_calories),
                headerStyle = labelStyle,
            ) {
                TightNumericText(
                    text = calories,
                    style = MaterialTheme.typography.numeralMicro,
                    textAlign = TextAlign.Center,
                    color = MaterialTheme.colorScheme.onBackground,
                )
            }
        }
    }

    Column(
        // The status page already insets the list horizontally. Extra padding here narrowed the
        // 40 mm recap enough to wrap the moving-pace label and crowd the time value.
        modifier = modifier,
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(RecapSectionSpacing),
    ) {
        when {
            durationSeconds != null && caloriesText != null -> {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(RecapColumnGap),
                    verticalAlignment = Alignment.Top,
                ) {
                    Box(modifier = Modifier.weight(1f), contentAlignment = Alignment.Center) {
                        timeSection()
                    }
                    Box(modifier = Modifier.weight(1f), contentAlignment = Alignment.Center) {
                        caloriesSection()
                    }
                }
            }
            durationSeconds != null -> timeSection()
            caloriesText != null -> caloriesSection()
        }

        val meters = distanceMeters
        if (meters != null) {
            FreeformDistancePace(
                distanceMeters = meters,
                elapsedMillis = paceDurationMillis?.coerceAtLeast(0L) ?: 0L,
                distanceUnit = distanceUnit,
                isMovingPace = isMovingPace,
                paceDistanceMeters = paceDistanceMeters ?: meters,
            )
        }
    }
}

/** Resolved pace display for a saved summary: measured duration plus which label is truthful. */
internal data class FreeformRecapPace(
    val durationMillis: Long,
    val isMovingPace: Boolean,
)

/**
 * Chooses the recap pace without inventing movement. A legacy summary (no movement fields) keeps
 * its historical total-duration average pace. A new summary uses confirmed movement time; when
 * its step source was unavailable the duration is zero and the moving-pace cell renders the
 * unavailable placeholder. Null summary means no distance/pace block.
 */
internal fun resolveFreeformRecapPace(summary: MotionCaptureRunSummary?): FreeformRecapPace? {
    val movingDuration = summary?.movingDurationMillis
    return when {
    summary == null -> null
    movingDuration != null -> FreeformRecapPace(
        durationMillis = movingDuration,
        isMovingPace = true,
    )
    summary.movementSource == null -> FreeformRecapPace(
        durationMillis = summary.durationMillis,
        isMovingPace = false,
    )
    else -> FreeformRecapPace(durationMillis = 0L, isMovingPace = true)
    }
}

// Keep the row/grid rhythm tight: both rows must fit the Watch 4 recap viewport, while the two
// gaps still separate the time/calories row from the distance/pace row.
private val RecapSectionSpacing = 6.dp
private val RecapColumnGap = 8.dp

@Preview(
    name = "Full recap [Watch4 40mm]",
    group = "FreeformSessionRecap",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Full recap [Watch7 44mm]",
    group = "FreeformSessionRecap",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun FullFreeformSessionRecapPreview() {
    MyWorkoutAssistantTheme {
        Box(
            modifier = Modifier.fillMaxSize(),
            contentAlignment = Alignment.Center,
        ) {
            FreeformSessionRecap(
                durationMillis = 2_764_000L,
                distanceMeters = 7_340.0,
                caloriesText = "≈ 412 kcal",
                distanceUnit = DistanceUnit.KILOMETERS,
            )
        }
    }
}

@Preview(
    name = "Duration only [Watch4 40mm]",
    group = "FreeformSessionRecap",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Duration only [Watch7 44mm]",
    group = "FreeformSessionRecap",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun DurationOnlyFreeformSessionRecapPreview() {
    MyWorkoutAssistantTheme {
        Box(
            modifier = Modifier.fillMaxSize(),
            contentAlignment = Alignment.Center,
        ) {
            FreeformSessionRecap(
                durationMillis = 1_245_000L,
                distanceMeters = null,
                caloriesText = null,
                distanceUnit = DistanceUnit.MILES,
            )
        }
    }
}
