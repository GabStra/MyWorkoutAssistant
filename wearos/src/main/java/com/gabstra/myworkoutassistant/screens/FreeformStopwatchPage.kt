package com.gabstra.myworkoutassistant.screens

import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Stop
import androidx.wear.compose.material3.Icon
import com.gabstra.myworkoutassistant.shared.Green
import com.gabstra.myworkoutassistant.shared.Red
import com.gabstra.myworkoutassistant.composables.EnhancedIconButton
import com.gabstra.myworkoutassistant.composables.wearColoredIconButtonColors
import com.gabstra.myworkoutassistant.composables.WearStandardIconButtonSize
import com.gabstra.myworkoutassistant.composables.WearStandardIconButtonIconSize
import android.os.SystemClock
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.ScreenScaffold
import androidx.wear.compose.material3.ScrollIndicator
import androidx.wear.compose.material3.ScrollIndicatorDefaults
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.TimeViewer
import com.gabstra.myworkoutassistant.composables.WorkoutPagerHeaderReservedHeight
import com.gabstra.myworkoutassistant.composables.WorkoutPagerTitle
import com.gabstra.myworkoutassistant.presentation.theme.numeralMicro
import com.gabstra.myworkoutassistant.services.FreeformStopwatch
import com.gabstra.myworkoutassistant.shared.motion.formatStopwatchRecord
import com.gabstra.myworkoutassistant.shared.MediumDarkGray
import kotlinx.coroutines.delay

@Composable
internal fun FreeformStopwatchPage(
    extraHeaderSpace: Dp,
    stopwatch: FreeformStopwatch,
    onStartClick: () -> Unit,
    onStopClick: () -> Unit,
    elapsedRealtime: () -> Long = SystemClock::elapsedRealtime,
) {
    var nowElapsedMs by remember { mutableLongStateOf(elapsedRealtime()) }
    LaunchedEffect(stopwatch.startedAtElapsedMs) {
        while (stopwatch.isRunning) {
            nowElapsedMs = elapsedRealtime()
            delay(200L)
        }
    }
    val scrollState = rememberScrollState()
    ScreenScaffold(
        scrollState = scrollState,
        modifier = Modifier.fillMaxSize(),
        scrollIndicator = {
            ScrollIndicator(state = scrollState, colors = ScrollIndicatorDefaults.colors(
                indicatorColor = MaterialTheme.colorScheme.onBackground, trackColor = MediumDarkGray))
        },
    ) { _ ->
        Column(
            modifier = Modifier.fillMaxSize()
                .padding(top = WorkoutPagerHeaderReservedHeight + extraHeaderSpace, bottom = 16.dp)
                .clipToBounds()
                .verticalScroll(scrollState)
                .testTag("freeformStopwatchList")
                .padding(start = 25.dp, end = 25.dp, bottom = 28.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            WorkoutPagerTitle(stringResource(R.string.freeform_stopwatch_title))
            TimeViewer(
                seconds = (stopwatch.displayMillis(nowElapsedMs) / 1_000L).toInt(),
                color = MaterialTheme.colorScheme.onBackground,
                style = MaterialTheme.typography.numeralSmall,
            )
            // The same round play and stop buttons as the set and run screens.
            val description = stringResource(
                if (stopwatch.isRunning) R.string.freeform_stopwatch_stop else R.string.wear_start)
            EnhancedIconButton(
                modifier = Modifier.size(WearStandardIconButtonSize).testTag("freeformStopwatchButton"),
                hitBoxScale = 1f,
                onClick = if (stopwatch.isRunning) onStopClick else onStartClick,
                colors = wearColoredIconButtonColors(containerColor = if (stopwatch.isRunning) Red else Green),
            ) {
                Icon(
                    modifier = Modifier.size(WearStandardIconButtonIconSize),
                    imageVector = if (stopwatch.isRunning) Icons.Default.Stop else Icons.Default.PlayArrow,
                    contentDescription = description,
                    tint = androidx.wear.compose.material3.LocalContentColor.current,
                )
            }
            FreeformStopwatchRecords(stopwatch.recordsMillis)
        }
    }
}

/** Numbered in the order they were taken, newest first. */
@Composable
internal fun FreeformStopwatchRecords(recordsMillis: List<Long>) {
    recordsMillis.indices.reversed().forEach { index ->
        Text(
            text = "#${index + 1}   ${formatStopwatchRecord(recordsMillis[index])}",
            style = MaterialTheme.typography.numeralMicro,
            color = MaterialTheme.colorScheme.onBackground,
        )
    }
}
