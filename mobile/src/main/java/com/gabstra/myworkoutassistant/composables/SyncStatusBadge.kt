package com.gabstra.myworkoutassistant.composables

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalInspectionMode
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.R

@Composable
fun SyncStatusBadge(
    visible: Boolean,
    modifier: Modifier = Modifier,
) {
    val syncingDescription = stringResource(R.string.loc_syncing_with_watch)
    AnimatedVisibility(
        visible = visible,
        modifier = modifier.statusBarsPadding(),
        enter = fadeIn(animationSpec = tween(durationMillis = 120)),
        exit = fadeOut(animationSpec = tween(durationMillis = 120)),
    ) {
        val bar = Modifier
            .fillMaxWidth()
            .height(3.dp)
            .semantics { contentDescription = syncingDescription }
        val track = androidx.compose.ui.graphics.Color.Transparent
        if (LocalInspectionMode.current) {
            LinearProgressIndicator(progress = { 0.25f }, modifier = bar, trackColor = track)
        } else {
            LinearProgressIndicator(
                modifier = bar,
                color = MaterialTheme.colorScheme.primary,
                trackColor = track,
            )
        }
    }
}
