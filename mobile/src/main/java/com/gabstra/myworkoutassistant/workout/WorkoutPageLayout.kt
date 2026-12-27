package com.gabstra.myworkoutassistant.workout

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/**
 * Spreads a workout page over the whole viewport: the first child sits at the top, the last at the
 * bottom and the others share the space between. Scrolls only when the content does not fit.
 */
@Composable
internal fun WorkoutFillColumn(
    modifier: Modifier = Modifier,
    content: @Composable ColumnScope.() -> Unit,
) {
    BoxWithConstraints(modifier = modifier) {
        val viewportHeight = maxHeight
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .heightIn(min = viewportHeight),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.SpaceBetween,
            content = content,
        )
    }
}

@Composable
internal fun workoutValueStyle() = MaterialTheme.typography.displayLarge.copy(
    fontSize = 96.sp,
    lineHeight = 104.sp,
    fontWeight = androidx.compose.ui.text.font.FontWeight.Bold,
)

internal val WorkoutValueHeight = 120.dp

/** Full-width primary action at the bottom of a workout page. */
internal val WorkoutActionHeight = 64.dp
