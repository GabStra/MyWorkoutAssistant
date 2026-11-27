package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.SubcomposeLayout
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalInspectionMode
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.dp
import androidx.wear.compose.material.CircularProgressIndicator
import androidx.wear.compose.material3.Icon
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.preview.WearDevicePreviews
import com.gabstra.myworkoutassistant.shared.MediumDarkGray
import kotlin.math.roundToInt
import kotlin.math.sqrt

private const val CompletionIconWidthFraction = 0.4f
private const val MinimumIconWidthFraction = 0.2f
private const val MinimumTextWidthFraction = 0.5f
private val RoundScreenEdgeInset = 10.dp
private val CompletionIconSpacing = 8.dp
private val StatusDetailSpacing = 4.dp
private const val StatusMaxLines = 2
private const val FailureStatusMaxLines = 3
private const val DetailMaxLines = 2

/** Static arc fraction used only when preview inspection renders the indeterminate loader. */
private const val InspectionProgressFraction = 0.25f

private enum class RoundContentSlot {
    Icon,
    Status,
    Detail,
    Content,
}

/**
 * Full-screen Wear loader that keeps its status and optional detail/profile label inside the
 * circular display's safe area.
 *
 * A round screen has a different horizontal chord at every vertical position: a label that
 * fits at the center can still be clipped by the bottom curve. The content is therefore laid
 * out as one vertically centred stack, and the text column is narrowed to the chord available
 * at the stack's widest vertical extent. Long profile names wrap onto their own line(s) instead
 * of being ellipsized behind the status, and the check icon shrinks only when the stack would
 * not otherwise fit. Short status text and the animated-dot state keep their existing size.
 */
@Composable
fun FullScreenLoadingIndicator(
    text: String? = null,
    modifier: Modifier = Modifier,
    progress: Float? = null,
    completed: Boolean = false,
    failed: Boolean = false,
    detailText: String? = null,
    content: @Composable () -> Unit = {},
) {
    // The indeterminate CircularProgressIndicator runs an infinite transition, so a
    // Robolectric preview capture never becomes idle while it is composed. Inspection renders
    // a static determinate arc instead; the production animation is unchanged.
    val settledProgress = progress ?: if (LocalInspectionMode.current) {
        InspectionProgressFraction
    } else {
        null
    }
    Box(
        modifier = modifier.fillMaxSize(),
        contentAlignment = Alignment.Center,
    ) {
        if (!completed && !failed) {
            if (settledProgress == null) {
                CircularProgressIndicator(
                    modifier = Modifier.fillMaxSize(),
                    strokeWidth = 4.dp,
                    indicatorColor = MaterialTheme.colorScheme.primary,
                    trackColor = MediumDarkGray,
                )
            } else {
                CircularProgressIndicator(
                    progress = settledProgress.coerceIn(0f, 1f),
                    modifier = Modifier.fillMaxSize(),
                    strokeWidth = 4.dp,
                    indicatorColor = MaterialTheme.colorScheme.primary,
                    trackColor = MediumDarkGray,
                )
            }
        }

        RoundScreenContent(
            status = text,
            animateStatus = !completed,
            statusMaxLines = if (failed) FailureStatusMaxLines else StatusMaxLines,
            detail = detailText,
            showCompletionIcon = completed,
            content = content,
        )
    }
}

@Composable
private fun RoundScreenContent(
    status: String?,
    animateStatus: Boolean,
    statusMaxLines: Int,
    detail: String?,
    showCompletionIcon: Boolean,
    content: @Composable () -> Unit,
) {
    val density = LocalDensity.current
    val textMeasurer = rememberTextMeasurer()
    val statusStyle = MaterialTheme.typography.titleMedium
    val detailStyle = MaterialTheme.typography.bodyLarge

    SubcomposeLayout(modifier = Modifier.fillMaxSize()) { constraints ->
        val availableWidth = constraints.maxWidth
        val availableHeight = constraints.maxHeight
        if (availableWidth <= 0 || availableHeight <= 0) {
            layout(availableWidth, availableHeight) {}
        } else {
            val edgeInset = with(density) { RoundScreenEdgeInset.roundToPx() }
            val iconSpacing = with(density) { CompletionIconSpacing.roundToPx() }
            val textSpacing = with(density) { StatusDetailSpacing.roundToPx() }
            val maxTextWidth = (availableWidth - edgeInset * 2).coerceAtLeast(1)
            val minTextWidth = (maxTextWidth * MinimumTextWidthFraction)
                .roundToInt()
                .coerceIn(1, maxTextWidth)
            // The screen is a circle; the safe area is the chord at the stack's vertical extent.
            val safeRadius = (minOf(availableWidth, availableHeight) / 2f - edgeInset)
                .coerceAtLeast(1f)

            // The content slot is measured as one block so multi-child content keeps its layout.
            val contentPlaceable = subcompose(RoundContentSlot.Content) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    content()
                }
            }.firstOrNull()?.measure(Constraints(maxWidth = maxTextWidth))
            val contentHeight = contentPlaceable?.height ?: 0

            fun textHeightAt(width: Int): Int {
                val statusHeight = status?.let {
                    textMeasurer.measure(
                        text = AnnotatedString(if (animateStatus) "$it..." else it),
                        style = statusStyle,
                        overflow = TextOverflow.Ellipsis,
                        maxLines = statusMaxLines,
                        constraints = Constraints(maxWidth = width),
                    ).size.height
                } ?: 0
                val detailHeight = detail?.let {
                    textMeasurer.measure(
                        text = AnnotatedString(it),
                        style = detailStyle,
                        overflow = TextOverflow.Ellipsis,
                        maxLines = DetailMaxLines,
                        constraints = Constraints(maxWidth = width),
                    ).size.height
                } ?: 0
                val gap = if (status != null && detail != null) textSpacing else 0
                return statusHeight + detailHeight + gap
            }

            var iconSize = if (showCompletionIcon) {
                (availableWidth * CompletionIconWidthFraction)
                    .roundToInt()
                    .coerceAtMost(maxTextWidth)
            } else {
                0
            }
            val minimumIconSize = (availableWidth * MinimumIconWidthFraction).roundToInt()

            var textWidth = maxTextWidth
            repeat(8) {
                val textHeight = textHeightAt(textWidth)
                val contentGap = if (textHeight > 0 && contentHeight > 0) textSpacing else 0
                var stackHeight = textHeight + contentHeight + contentGap + iconSize
                if (iconSize > 0 && (textHeight > 0 || contentHeight > 0)) {
                    stackHeight += iconSpacing
                }

                val maxStackHeight = (safeRadius * 2).roundToInt()
                if (iconSize > minimumIconSize && stackHeight > maxStackHeight) {
                    iconSize = (iconSize - (stackHeight - maxStackHeight))
                        .coerceAtLeast(minimumIconSize)
                }

                val halfExtent = stackHeight / 2f
                if (halfExtent >= safeRadius) return@repeat
                val chordHalfWidth = sqrt(safeRadius * safeRadius - halfExtent * halfExtent)
                val nextWidth = (chordHalfWidth * 2f)
                    .roundToInt()
                    .coerceIn(minTextWidth, maxTextWidth)
                if (nextWidth >= textWidth) return@repeat
                textWidth = nextWidth
            }

            val iconPlaceable = if (iconSize > 0) {
                subcompose(RoundContentSlot.Icon) {
                    Icon(
                        imageVector = Icons.Filled.Check,
                        contentDescription = null,
                        modifier = Modifier.size(with(density) { iconSize.toDp() }),
                        tint = MaterialTheme.colorScheme.primary,
                    )
                }.firstOrNull()?.measure(Constraints())
            } else {
                null
            }

            val statusPlaceable = status?.let { statusText ->
                subcompose(RoundContentSlot.Status) {
                    if (animateStatus) {
                        LoadingText(
                            baseText = statusText,
                            modifier = Modifier.fillMaxWidth(),
                            style = statusStyle,
                            maxLines = statusMaxLines,
                            textAlign = TextAlign.Center,
                        )
                    } else {
                        Text(
                            text = statusText,
                            modifier = Modifier.fillMaxWidth(),
                            style = statusStyle,
                            maxLines = statusMaxLines,
                            overflow = TextOverflow.Ellipsis,
                            textAlign = TextAlign.Center,
                        )
                    }
                }.firstOrNull()?.measure(Constraints(maxWidth = textWidth))
            }

            val detailPlaceable = detail?.let { detailText ->
                subcompose(RoundContentSlot.Detail) {
                    Text(
                        text = detailText,
                        modifier = Modifier.fillMaxWidth(),
                        style = detailStyle,
                        maxLines = DetailMaxLines,
                        overflow = TextOverflow.Ellipsis,
                        textAlign = TextAlign.Center,
                    )
                }.firstOrNull()?.measure(Constraints(maxWidth = textWidth))
            }

            var measuredHeight = 0
            var hasPrevious = false
            fun addMeasuredPart(partHeight: Int, gap: Int) {
                if (partHeight <= 0) return
                if (hasPrevious) measuredHeight += gap
                measuredHeight += partHeight
                hasPrevious = true
            }

            addMeasuredPart(iconPlaceable?.height ?: 0, iconSpacing)
            addMeasuredPart(statusPlaceable?.height ?: 0, textSpacing)
            addMeasuredPart(detailPlaceable?.height ?: 0, textSpacing)
            addMeasuredPart(contentHeight, textSpacing)

            val top = ((availableHeight - measuredHeight) / 2).coerceAtLeast(0)

            layout(availableWidth, availableHeight) {
                var y = top
                iconPlaceable?.let {
                    it.placeRelative((availableWidth - it.width) / 2, y)
                    y += it.height + iconSpacing
                }
                statusPlaceable?.let {
                    it.placeRelative((availableWidth - it.width) / 2, y)
                    y += it.height + textSpacing
                }
                detailPlaceable?.let {
                    it.placeRelative((availableWidth - it.width) / 2, y)
                    y += it.height + textSpacing
                }
                contentPlaceable?.let {
                    it.placeRelative((availableWidth - it.width) / 2, y)
                }
            }
        }
    }
}

/** Deterministic Wear previews for the loader states used by the preparing flow. */
@WearDevicePreviews
@Composable
private fun FullScreenLoadingIndicatorCheckingHeartRatePreview() {
    MyWorkoutAssistantTheme {
        FullScreenLoadingIndicator(text = "Checking your heart rate")
    }
}

@WearDevicePreviews
@Composable
private fun FullScreenLoadingIndicatorWorkoutProgressPreview() {
    MyWorkoutAssistantTheme {
        FullScreenLoadingIndicator(
            text = "Getting your workout ready",
            progress = 0.65f,
        )
    }
}

@WearDevicePreviews
@Composable
private fun FullScreenLoadingIndicatorFailurePreview() {
    MyWorkoutAssistantTheme {
        FullScreenLoadingIndicator(
            text = "No heart rate yet.\nCheck your sensor or skip for now.",
            failed = true,
        )
    }
}
