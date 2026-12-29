package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.layout.widthIn
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.wear.compose.material3.MaterialTheme
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.presentation.theme.workoutSecondaryContent

@Composable
internal fun TargetRepRangeLabel(targetRepRange: String, modifier: Modifier = Modifier) {
    ScalableFadingText(
        text = styledWorkoutTarget(stringResource(R.string.components_target_reps, targetRepRange)),
        modifier = modifier.widthIn(max = minOf(130.dp, LocalConfiguration.current.screenWidthDp.dp * 0.65f)),
        style = MaterialTheme.typography.bodyExtraSmall,
        minTextSize = 10.sp,
        color = MaterialTheme.colorScheme.workoutSecondaryContent,
    )
}
