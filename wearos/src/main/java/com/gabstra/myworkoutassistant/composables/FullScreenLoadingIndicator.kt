package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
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
import com.gabstra.myworkoutassistant.shared.fitSeparatedLabel
import kotlin.math.roundToInt
import kotlin.math.sqrt

private const val CompletionIconWidthFraction = 0.4f
private const val MinimumIconWidthFraction = 0.2f
// A stack occupying 60% of the safe diameter leaves an 80% chord for its labels.
private const val CompletionStackHeightFraction = 0.6f
private const val MinimumTextWidthFraction = 0.5f
private val RoundScreenEdgeInset = 10.dp
private val CompletionIconSpacing = 8.dp
private val StatusDetailSpacing = 4.dp
private const val StatusMaxLines = 2
private const val DetailMaxLines = 2

/**
 * Width of the failure text column as a fraction of the round safe diameter. The remaining
 * chord is turned into vertical inset so that a complete line can be scrolled to the screen
 * centre, where the circular display is widest.
 */
private const val FailureTextWidthFraction = 0.85f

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
 *
 * Failure content takes a separate, non-animated path: the incomplete-progress dots are never
 * appended to failure punctuation, and status plus guidance are laid out in a vertically
 * scrollable column so a long recovery instruction is never ellipsized. The status, guidance
 * and profile label each keep an accessible contrast against the black background.
 */
@Composable
fun FullScreenLoadingIndicator(
    text: String? = null,
    modifier: Modifier = Modifier,
    progress: Float? = null,
    completed: Boolean = false,
    failed: Boolean = false,
    detailText: String? = null,
    /**
     * Additional actionable instruction shown only while [failed] is true. It is rendered
     * as body copy after the status/profile label and scrolls instead of truncating; pass the
     * short status headline in [text] so both remain readable on a round display.
     */
    failureGuidance: String? = null,
    animateText: Boolean = true,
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

        if (failed) {
            RoundScreenFailureContent(
                status = text,
                guidance = failureGuidance,
                detail = detailText,
                content = content,
            )
        } else {
            RoundScreenContent(
                status = text,
                animateStatus = animateText && !completed,
                statusMaxLines = StatusMaxLines,
                detail = detailText,
                showCompletionIcon = completed,
                content = content,
            )
        }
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

            fun fittedStatus(text: String, width: Int): String =
                textMeasurer.fitSeparatedLabel(
                    // The animated dots replace any ellipsis the status already ends with.
                    if (animateStatus) "${text.trimEnd('…', '.')}..." else text,
                    statusStyle,
                    width,
                )

            fun textHeightAt(width: Int): Int {
                val statusHeight = status?.let {
                    textMeasurer.measure(
                        text = AnnotatedString(fittedStatus(it, width)),
                        style = statusStyle,
                        overflow = TextOverflow.Ellipsis,
                        maxLines = statusMaxLines,
                        constraints = Constraints(maxWidth = width),
                    ).size.height
                } ?: 0
                val detailHeight = detail?.let {
                    val fitted = textMeasurer.fitSeparatedLabel(it, detailStyle, width)
                    textMeasurer.measure(
                        text = AnnotatedString(fitted),
                        style = detailStyle,
                        overflow = TextOverflow.Ellipsis,
                        maxLines = if (fitted == it) DetailMaxLines else DetailMaxLines + 1,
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

                val maxStackHeight = (safeRadius * 2 * CompletionStackHeightFraction).roundToInt()
                if (iconSize > minimumIconSize && stackHeight > maxStackHeight) {
                    val previousSize = iconSize
                    iconSize = (iconSize - (stackHeight - maxStackHeight))
                        .coerceAtLeast(minimumIconSize)
                    stackHeight -= previousSize - iconSize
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
                val fitted = fittedStatus(statusText, textWidth)
                subcompose(RoundContentSlot.Status) {
                    if (animateStatus) {
                        LoadingText(
                            baseText = fitted.removeSuffix("..."),
                            modifier = Modifier.fillMaxWidth(),
                            style = statusStyle,
                            maxLines = statusMaxLines,
                            textAlign = TextAlign.Center,
                        )
                    } else {
                        Text(
                            text = fitted,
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
                val fitted = textMeasurer.fitSeparatedLabel(detailText, detailStyle, textWidth)
                subcompose(RoundContentSlot.Detail) {
                    Text(
                        text = fitted,
                        modifier = Modifier.fillMaxWidth(),
                        style = detailStyle,
                        maxLines = if (fitted == detailText) DetailMaxLines else DetailMaxLines + 1,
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

/**
 * Failure layout for the round loader.
 *
 * Failure copy is informational, not a liveness cue, so it never animates punctuation and is
 * never ellipsized. [status] is the short headline, [guidance] is the full actionable
 * instruction and [detail] is the profile name. All three live in one vertically scrollable
 * column: a long instruction can be read in full with the standard Wear scroll gesture, while a
 * short one stays centred. The column width is derived from the circle chord at the content's
 * vertical inset so a line is fully visible when scrolled to the screen centre; the status uses
 * the high-contrast theme error color and the remaining copy uses on-background/on-surface
 * text colors.
 */
@Composable
private fun RoundScreenFailureContent(
    status: String?,
    guidance: String?,
    detail: String?,
    content: @Composable () -> Unit,
) {
    val density = LocalDensity.current
    val scrollState = rememberScrollState()
    val statusStyle = MaterialTheme.typography.titleMedium
    val guidanceStyle = MaterialTheme.typography.bodyMedium
    val detailStyle = MaterialTheme.typography.bodyMedium
    val textMeasurer = rememberTextMeasurer()

    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        val widthPx = constraints.maxWidth
        val heightPx = constraints.maxHeight
        if (widthPx > 0 && heightPx > 0) {
            val edgeInsetPx = with(density) { RoundScreenEdgeInset.roundToPx() }
            val safeRadius = (minOf(widthPx, heightPx) / 2f - edgeInsetPx)
                .coerceAtLeast(1f)
            val textHalfWidth = (safeRadius * FailureTextWidthFraction)
                .coerceIn(1f, safeRadius)
            val verticalInsetPx = safeRadius - sqrt(
                (safeRadius * safeRadius - textHalfWidth * textHalfWidth).coerceAtLeast(0f)
            )
            val horizontalInset = with(density) {
                (widthPx / 2f - textHalfWidth).coerceAtLeast(0f).toDp()
            }
            val verticalInset = with(density) { verticalInsetPx.toDp() }
            val minimumContentHeight = (maxHeight - verticalInset * 2f).coerceAtLeast(0.dp)

            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .verticalScroll(scrollState)
                    .padding(horizontal = horizontalInset, vertical = verticalInset)
                    .heightIn(min = minimumContentHeight),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(
                    space = StatusDetailSpacing,
                    alignment = Alignment.CenterVertically,
                ),
            ) {
                status?.let { statusText ->
                    SeparatedText(
                        text = statusText,
                        modifier = Modifier.fillMaxWidth(),
                        style = statusStyle,
                        color = MaterialTheme.colorScheme.error,
                        textAlign = TextAlign.Center,
                    )
                }
                detail?.let { detailText ->
                    Text(
                        text = textMeasurer.fitSeparatedLabel(
                            detailText, detailStyle, widthPx - 2 * with(density) { horizontalInset.roundToPx() },
                        ),
                        modifier = Modifier.fillMaxWidth(),
                        style = detailStyle,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        textAlign = TextAlign.Center,
                    )
                }
                guidance?.let { guidanceText ->
                    Text(
                        text = guidanceText,
                        modifier = Modifier.fillMaxWidth(),
                        style = guidanceStyle,
                        color = MaterialTheme.colorScheme.onBackground,
                        textAlign = TextAlign.Center,
                    )
                }
                content()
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
