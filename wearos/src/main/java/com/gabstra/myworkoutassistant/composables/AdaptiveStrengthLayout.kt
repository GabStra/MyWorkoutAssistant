package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.wrapContentHeight
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.layout.HorizontalAlignmentLine
import androidx.compose.ui.layout.Layout
import androidx.compose.ui.layout.layout
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.wear.compose.material3.MaterialTheme
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.presentation.theme.numeralMicro
import java.util.UUID

/** Use the largest value size that fits the available cue-constrained viewport. */
@Composable
internal fun rememberAdaptiveStrengthLayout(setId: UUID, hasCue: Boolean): Pair<ScrollState, Int> {
    val scroll = rememberScrollState()
    val initialLevel = if (LocalConfiguration.current.screenWidthDp <= 200) 1 else 0
    var compactLevel by remember(setId, hasCue, initialLevel) { mutableIntStateOf(initialLevel) }
    LaunchedEffect(scroll, setId, hasCue, initialLevel) {
        var previousViewport = 0
        snapshotFlow { scroll.viewportSize to scroll.maxValue }.collect { (viewport, overflow) ->
            if (viewport > 0) {
                if (previousViewport > 0 && viewport > previousViewport && compactLevel > initialLevel) {
                    compactLevel = initialLevel
                } else if (hasCue && overflow > 0 && compactLevel < 2) {
                    compactLevel++
                }
                previousViewport = viewport
            }
        }
    }
    return scroll to compactLevel
}

@Composable
internal fun setValueStyle(compactLevel: Int = 0): TextStyle {
    val typography = MaterialTheme.typography
    val width = LocalConfiguration.current.screenWidthDp
    return remember(typography, compactLevel, width) {
        (when (compactLevel) {
            0, 1 -> {
                // Scale between the compact and regular numeral roles without a jump at 200dp.
                val base = if (compactLevel == 0) typography.numeralSmall else typography.numeralExtraSmall
                val size = (24f + (width - 198) / 4f).coerceIn(19f, base.fontSize.value).sp
                base.copy(fontSize = size, lineHeight = size * NumericLineHeightScale)
            }
            else -> typography.numeralExtraSmall.copy(fontSize = 15.sp, lineHeight = 13.5.sp)
        }).copy(fontWeight = FontWeight.Medium)
    }
}

/** Center the measured stack, shrinking gaps before requiring scrolling on small watches. */
internal class CenteredSetArrangement(
    private val maxGap: Dp,
    // Raise the stack while there is spare height: the header sits closer to it than the heart rate.
    private val lift: Dp = 0.dp,
) : Arrangement.Vertical {
    override fun Density.arrange(totalSize: Int, sizes: IntArray, outPositions: IntArray) {
        if (sizes.isEmpty()) return
        val spare = (totalSize - sizes.sum()).coerceAtLeast(0)
        val gapCount = sizes.size - 1
        val gap = minOf(maxGap.roundToPx(), spare / gapCount.coerceAtLeast(1))
        var y = ((spare - gap * gapCount) / 2 - lift.roundToPx()).coerceAtLeast(0)
        for (index in sizes.indices) {
            outPositions[index] = y
            y += sizes[index] + gap
        }
    }
}

internal val SetDetailArrangement = CenteredSetArrangement(maxGap = 6.dp)

/** Title, timer, calories and load/goal of a timed set, all separated by the same gap. */
private val TimedSetArrangement = CenteredSetArrangement(maxGap = 10.dp, lift = 4.dp)

/** Lines the exercise title may use; a timed set drops to one when its content does not fit. */
internal val LocalSetTitleMaxLines = compositionLocalOf { Int.MAX_VALUE }

// The cue lives outside the scroll mask, but follows the last row rather than the screen edge.
internal val SetContentBottom = HorizontalAlignmentLine(::maxOf)

internal fun Modifier.reportSetContentBottom() = layout { measurable, constraints ->
    val child = measurable.measure(constraints)
    layout(child.width, child.height, mapOf(SetContentBottom to child.height)) {
        child.placeRelative(0, 0)
    }
}

@Composable
internal fun SetDetailContent(
    scroll: ScrollState = rememberScrollState(),
    editing: Boolean = false,
    scrollModifier: Modifier = Modifier,
    arrangement: Arrangement.Vertical = SetDetailArrangement,
    content: @Composable (Dp) -> Unit,
) {
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val viewportHeight = maxHeight
        Layout(
            modifier = Modifier
                .fillMaxSize()
                .alpha(if (editing) 0f else 1f)
                .verticalScroll(scroll, enabled = !editing)
                .then(scrollModifier)
                .heightIn(min = viewportHeight),
            content = { content(viewportHeight) },
        ) { measurables, constraints ->
            val loose = constraints.copy(minWidth = 0, minHeight = 0)
            val rows = measurables.map { it.measure(loose) }
            val heights = IntArray(rows.size) { rows[it].height }
            val height = maxOf(constraints.minHeight, heights.sum())
            val positions = IntArray(rows.size)
            with(arrangement) { arrange(height, heights, positions) }
            val bottom = if (rows.isEmpty()) 0 else positions.last() + heights.last()
            layout(constraints.maxWidth, height, mapOf(SetContentBottom to bottom)) {
                rows.forEachIndexed { index, row ->
                    row.placeRelative((constraints.maxWidth - row.width) / 2, positions[index])
                }
            }
        }
    }
}

/** Measure the timer after the start/replay hit target has claimed its space. */
@Composable
internal fun SetTimerRow(
    seconds: Int,
    action: (@Composable () -> Unit)?,
    compact: Boolean = false,
    timer: @Composable (TextStyle) -> Unit,
) {
    val style = setValueStyle(compactLevel = if (compact) 1 else 0)
    val measurer = rememberTextMeasurer()
    val sample = if (seconds >= 3600) "88:88:88" else "88:88"
    Row(
        modifier = Modifier.padding(horizontal = 14.dp),
        horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.CenterHorizontally),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        // Do not let the taller action hit box displace the timer when it appears.
        BoxWithConstraints(Modifier.weight(1f, fill = false).align(Alignment.Top)) {
            val width = constraints.maxWidth
            val fitted = remember(style, sample, width, measurer) {
                val natural = measurer.measure(sample, style).size.width
                val scale = minOf(1f, width.toFloat() / natural)
                style.copy(fontSize = style.fontSize * scale, lineHeight = style.lineHeight * scale)
            }
            SetValueSection(
                label = stringResource(R.string.set_label_timer),
                headerStyle = MaterialTheme.typography.bodyExtraSmall,
            ) { timer(fitted) }
        }
        action?.invoke()
    }
}

@Composable
internal fun TimedSetContent(
    title: @Composable () -> Unit,
    load: String?,
    goal: String?,
    loadModifier: Modifier,
    extraInfo: @Composable () -> Unit,
    setId: UUID,
    calories: (@Composable (showLabel: Boolean) -> Unit)? = null,
    timer: @Composable (Modifier, Boolean) -> Unit,
) {
    val hasMetrics = load != null || goal != null
    val scroll = rememberScrollState()
    var tight by remember(setId) { mutableStateOf(false) }
    LaunchedEffect(scroll, setId) {
        snapshotFlow { scroll.viewportSize > 0 && scroll.maxValue > 0 }.collect { overflows ->
            if (overflows) tight = true
        }
    }
    SetDetailContent(scroll = scroll, arrangement = TimedSetArrangement) { viewportHeight ->
        val compact = (hasMetrics || calories != null) && viewportHeight < 115.dp
        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(5.dp),
        ) {
            CompositionLocalProvider(LocalSetTitleMaxLines provides if (tight) 1 else Int.MAX_VALUE) {
                title()
            }
            if (!hasMetrics) extraInfo()
        }
        // Keep the gaps stable when the start button disappears.
        val timerHeight = when {
            !hasMetrics -> 0.dp
            compact -> CompactTimerActionHeight
            else -> WearSecondaryIconButtonHitBoxSize
        }
        timer(Modifier.fillMaxWidth().heightIn(min = timerHeight), compact)
        calories?.invoke(!tight)
        if (hasMetrics) {
            Column(
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(5.dp),
            ) {
                TimedSetDetails(load, goal, loadModifier)
                extraInfo()
            }
        }
    }
}

private val CompactTimerActionHeight = 38.dp

// Allow the transparent part of the 48dp touch target to extend into the row spacing.
internal fun timerActionModifier(compact: Boolean): Modifier =
    if (compact) Modifier.height(CompactTimerActionHeight).wrapContentHeight(unbounded = true)
    else Modifier

@Composable
private fun TimedSetDetails(load: String?, goal: String?, loadModifier: Modifier) {
    FlowRow(
        horizontalArrangement = Arrangement.spacedBy(16.dp, Alignment.CenterHorizontally),
        verticalArrangement = Arrangement.spacedBy(2.dp),
    ) {
        if (load != null) {
            TimedSetMetric(stringResource(R.string.set_label_load), load, loadModifier)
        }
        if (goal != null) {
            TimedSetMetric(stringResource(R.string.set_label_goal), goal)
        }
    }
}

@Composable
private fun TimedSetMetric(label: String, value: String, modifier: Modifier = Modifier) {
    SetValueSection(
        label = label,
        headerStyle = MaterialTheme.typography.bodyExtraSmall,
        modifier = modifier.padding(bottom = 3.dp),
        headerToValueSpacing = 1.dp,
    ) {
        // Leave room for unit descenders (e.g. kg) at the viewport's bottom edge.
        TightNumericText(text = value, style = MaterialTheme.typography.numeralMicro)
    }
}
