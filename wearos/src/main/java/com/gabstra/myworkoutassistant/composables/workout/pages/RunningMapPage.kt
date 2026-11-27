package com.gabstra.myworkoutassistant.composables.workout.pages

import com.gabstra.myworkoutassistant.composables.WearRunningRouteMap

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.preview.WearDevicePreviews
import androidx.compose.ui.unit.dp
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.shared.Green
import com.gabstra.myworkoutassistant.shared.Red
import com.gabstra.myworkoutassistant.shared.running.RunningRoutePoint

private val PageHorizontalPadding = 8.dp
private val PageVerticalPadding = 4.dp
private val MapHorizontalPadding = 12.dp
private val MapLegendSpacing = 5.dp
private val MapLegendHeightSlack = 2.dp

// Keep the map useful when the legend has grown under a large font scale. If this minimum
// no longer fits the page, the column scrolls instead of clipping the legend or the map.
private val MinMapHeight = 72.dp

/**
 * The route gets its own page because the metrics page could only spare an 88dp strip.
 * The map is sized from the height the pager actually hands this page, minus the measured
 * legend line, so the whole rounded map and its start/now/scale legends fit the round
 * viewport at first paint. A fixed height overflowed the Watch4 page by more than 100dp and
 * the pager's rectangular clip cut the map before the legend could be seen.
 *
 * The map stays narrower than the page so the margins remain swipeable: the map consumes
 * horizontal drags for panning. When a large font scale leaves less than [MinMapHeight] for
 * the map, the column keeps that minimum and scrolls instead of crushing the route.
 */
@Composable
internal fun RunningMapPage(
    route: List<RunningRoutePoint>,
    modifier: Modifier = Modifier,
) {
    val legendStyle = MaterialTheme.typography.bodyExtraSmall
    val startLabel = stringResource(R.string.run_start_label)
    val nowLabel = stringResource(R.string.run_now_label)
    val textMeasurer = rememberTextMeasurer()

    BoxWithConstraints(
        modifier = modifier
            .fillMaxSize()
            .padding(horizontal = PageHorizontalPadding, vertical = PageVerticalPadding),
    ) {
        val density = LocalDensity.current
        // Route ticks recompose this page every second; measure the legend only when its
        // text, style or font scale actually changes.
        val legendHeight = remember(startLabel, legendStyle, density) {
            with(density) {
                textMeasurer.measure(
                    text = AnnotatedString(startLabel),
                    style = legendStyle,
                    maxLines = 1,
                ).size.height.toDp()
            }
        }
        val mapWidth = (maxWidth - MapHorizontalPadding * 2).coerceAtLeast(0.dp)
        val availableMapHeight =
            maxHeight - legendHeight - MapLegendSpacing - MapLegendHeightSlack
        // A square cap keeps the map readable on taller pages without letting it outgrow
        // the round viewport's width.
        val mapHeight = minOf(availableMapHeight, mapWidth).coerceAtLeast(MinMapHeight)

        Column(
            modifier = Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState()),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(MapLegendSpacing),
        ) {
            WearRunningRouteMap(
                route = route,
                modifier = Modifier
                    .padding(horizontal = MapHorizontalPadding)
                    .height(mapHeight),
                backgroundColor = MaterialTheme.colorScheme.surfaceContainerHigh,
                gridColor = MaterialTheme.colorScheme.outline.copy(alpha = 0.45f),
                routeColor = MaterialTheme.colorScheme.primary,
                startColor = Green,
                currentColor = Red,
                labelColor = MaterialTheme.colorScheme.onSurface,
            )
            Row(
                modifier = Modifier.fillMaxWidth().padding(horizontal = 20.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Text(startLabel, style = legendStyle, color = Green)
                Text(nowLabel, style = legendStyle, color = Red)
            }
        }
    }
}

/** Sample track for previews of the map page and of the exercise pager page that hosts it. */
internal val PREVIEW_RUN_ROUTE = listOf(
    RunningRoutePoint(45.4642, 9.1900, 0),
    RunningRoutePoint(45.4648, 9.1912, 30_000),
    RunningRoutePoint(45.4656, 9.1921, 60_000),
    RunningRoutePoint(45.4665, 9.1915, 90_000),
    RunningRoutePoint(45.4671, 9.1902, 120_000),
    RunningRoutePoint(45.4667, 9.1889, 150_000),
)

@WearDevicePreviews
@Composable
private fun RunningMapPagePreview() {
    MyWorkoutAssistantTheme {
        RunningMapPage(route = PREVIEW_RUN_ROUTE, modifier = Modifier.fillMaxSize())
    }
}
