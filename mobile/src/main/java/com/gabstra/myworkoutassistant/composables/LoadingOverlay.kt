package com.gabstra.myworkoutassistant.composables

import android.os.SystemClock
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.ui.text.rememberTextMeasurer
import com.gabstra.myworkoutassistant.shared.fitSeparatedLabel
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Error
import androidx.compose.material3.Icon
import androidx.compose.ui.unit.dp
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalInspectionMode
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.Spacing
import com.gabstra.myworkoutassistant.shared.MediumDarkGray
import com.gabstra.myworkoutassistant.workout.LoadingText
import kotlinx.coroutines.delay

@Composable
fun rememberMinimumLoadingVisibility(
    isLoading: Boolean,
    minVisibleMs: Long = 1_000L,
    showDelayMs: Long = 0L,
): Boolean {
    var show by remember { mutableStateOf(false) }
    var visibleSinceMs by remember { mutableLongStateOf(0L) }

    LaunchedEffect(isLoading) {
        if (isLoading) {
            if (showDelayMs > 0) {
                delay(showDelayMs)
            }
            if (!show) {
                show = true
                visibleSinceMs = SystemClock.elapsedRealtime()
            }
            return@LaunchedEffect
        }

        if (!show) {
            return@LaunchedEffect
        }

        val elapsedMs = SystemClock.elapsedRealtime() - visibleSinceMs
        val remainingMs = (minVisibleMs - elapsedMs).coerceAtLeast(0L)
        if (remainingMs > 0) {
            delay(remainingMs)
        }
        show = false
    }

    return show
}

@Composable
fun rememberDebouncedSavingVisible(
    isSaving: Boolean,
    delayMs: Long = 400L,
    minVisibleMs: Long = 0L,
): Boolean {
    return rememberMinimumLoadingVisibility(
        isLoading = isSaving,
        minVisibleMs = minVisibleMs,
        showDelayMs = delayMs,
    )
}

@Composable
fun LoadingOverlay(
    isVisible: Boolean,
    text: String = stringResource(R.string.overlay_loading),
    useOpaqueBackground: Boolean = false,
    progress: Float? = null,
    completed: Boolean = false,
    error: Boolean = false,
    animateText: Boolean = true,
    onCancel: (() -> Unit)? = null,
    onErrorDismiss: (() -> Unit)? = null,
    detailText: String? = null,
    failureGuidance: String? = null,
) {
    if (isVisible) {
        val interactionSource = remember { MutableInteractionSource() }
        val backgroundColor = if (useOpaqueBackground) {
            MaterialTheme.colorScheme.background
        } else {
            MaterialTheme.colorScheme.background.copy(alpha = 0.75f)
        }
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(backgroundColor)
                .clickable(
                    interactionSource = interactionSource,
                    indication = null,
                    onClick = {}
                ),
            contentAlignment = Alignment.Center
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .verticalScroll(rememberScrollState())
                    .padding(24.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                if (completed) {
                    Icon(
                        imageVector = Icons.Filled.Check,
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.primary,
                        modifier = Modifier.size(64.dp),
                    )
                } else if (error) {
                    Icon(
                        imageVector = Icons.Filled.Error,
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.error,
                        modifier = Modifier.size(64.dp),
                    )
                } else if (progress == null && !LocalInspectionMode.current) {
                    CircularProgressIndicator(
                        color = MaterialTheme.colorScheme.primary,
                        trackColor = MediumDarkGray,
                    )
                } else {
                    CircularProgressIndicator(
                        // Freeze the indeterminate animation for inspection, as on Wear.
                        progress = { progress?.coerceIn(0f, 1f) ?: 0.25f },
                        color = MaterialTheme.colorScheme.primary,
                        trackColor = MediumDarkGray,
                    )
                }
                Spacer(Modifier.height(Spacing.md))
                if (completed || error || !animateText) {
                    // Terminal states are static: an endlessly animating ellipsis would keep the
                    // accessibility tree from settling, so automation (and the gated visual
                    // evidence) could never dump the real completion/error screen.
                    SeparatedText(
                        text = text.trimEnd('.'),
                        style = MaterialTheme.typography.bodyLarge.copy(
                            color = if (error) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onBackground,
                        ),
                        textAlign = TextAlign.Center,
                        modifier = Modifier.fillMaxWidth(),
                    )
                } else {
                    LoadingText(
                        baseText = text.trimEnd('.'),
                        style = MaterialTheme.typography.bodyLarge.copy(
                            color = MaterialTheme.colorScheme.onBackground,
                        ),
                    )
                }
                detailText?.let { label ->
                    Spacer(Modifier.height(Spacing.sm))
                    BoxWithConstraints(contentAlignment = Alignment.Center) {
                        val style = MaterialTheme.typography.bodyMedium
                        Text(
                            text = rememberTextMeasurer().fitSeparatedLabel(label, style, constraints.maxWidth),
                            style = style,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            textAlign = TextAlign.Center,
                        )
                    }
                }
                failureGuidance?.let {
                    Spacer(Modifier.height(Spacing.md))
                    Text(
                        text = it,
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onBackground,
                        textAlign = TextAlign.Center,
                    )
                }
                if (onErrorDismiss != null) {
                    Spacer(Modifier.height(Spacing.sm))
                    Button(
                        onClick = onErrorDismiss,
                        colors = ButtonDefaults.buttonColors(
                            containerColor = MaterialTheme.colorScheme.primary,
                            contentColor = Color.Black,
                        ),
                    ) {
                        Text(stringResource(R.string.common_close))
                    }
                } else if (onCancel != null) {
                    Spacer(Modifier.height(Spacing.sm))
                    Button(
                        onClick = onCancel,
                        colors = ButtonDefaults.buttonColors(
                            containerColor = MaterialTheme.colorScheme.primary,
                            contentColor = Color.Black,
                        ),
                    ) {
                        Text(stringResource(R.string.common_cancel))
                    }
                }
            }
        }
    }
}
