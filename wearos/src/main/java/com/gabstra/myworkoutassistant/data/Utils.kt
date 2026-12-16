package com.gabstra.myworkoutassistant.data

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Context
import android.content.ContextWrapper
import android.net.Uri
import android.util.Log
import android.widget.Toast
import androidx.core.content.edit
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.BlendMode
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.graphics.drawscope.clipPath
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.wear.compose.material3.MaterialTheme
import com.gabstra.myworkoutassistant.DataLayerListenerService
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.rememberWearCoroutineScope
import com.gabstra.myworkoutassistant.shared.ErrorLog
import com.gabstra.myworkoutassistant.shared.MediumDarkGray
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryStore
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.ExerciseSessionSnapshot
import com.gabstra.myworkoutassistant.shared.adapters.ExerciseSessionSnapshotAdapter
import com.gabstra.myworkoutassistant.shared.adapters.SetAdapter
import com.gabstra.myworkoutassistant.shared.adapters.SetDataAdapter
import com.gabstra.myworkoutassistant.shared.adapters.WorkoutHistoryAdapter
import com.gabstra.myworkoutassistant.shared.adapters.UIntAdapter
import com.gabstra.myworkoutassistant.shared.compressString
import com.gabstra.myworkoutassistant.shared.datalayer.DataLayerPaths
import com.gabstra.myworkoutassistant.shared.datalayer.PROFILE_ID_KEY
import com.gabstra.myworkoutassistant.shared.datalayer.WORKOUT_DEFINITION_EDIT_KEY
import com.gabstra.myworkoutassistant.shared.datalayer.WatchWorkoutDefinitionEditCodec
import com.gabstra.myworkoutassistant.shared.datalayer.WatchWorkoutDefinitionEditIntent
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.shared.equipments.Barbell
import com.gabstra.myworkoutassistant.shared.equipments.Dumbbell
import com.gabstra.myworkoutassistant.shared.equipments.Dumbbells
import com.gabstra.myworkoutassistant.shared.equipments.Machine
import com.gabstra.myworkoutassistant.shared.equipments.PlateLoadedCable
import com.gabstra.myworkoutassistant.shared.equipments.WeightLoadedEquipment
import com.gabstra.myworkoutassistant.shared.equipments.WeightVest
import com.gabstra.myworkoutassistant.shared.fromWorkoutStoreToJSON
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetData
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.Set
import com.gabstra.myworkoutassistant.sync.WorkoutHistoryTransferCoordinator
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.DataClient
import com.google.android.gms.wearable.Node
import com.google.android.gms.wearable.PutDataMapRequest
import com.google.android.gms.wearable.Wearable
import com.google.android.horologist.annotations.ExperimentalHorologistApi
import com.google.android.horologist.data.AppHelperResultCode
import com.google.android.horologist.datalayer.watch.WearDataLayerAppHelper
import com.google.gson.GsonBuilder
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.selects.select
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.coroutines.sync.withLock
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.Locale
import java.util.UUID
import java.util.concurrent.CancellationException
import java.util.concurrent.ConcurrentHashMap
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow

fun FormatTime(seconds: Int): String {
    val hours = seconds / 3600
    val minutes = (seconds % 3600) / 60
    val remainingSeconds = seconds % 60
    return if (hours > 0) {
        String.format(Locale.US, "%02d:%02d:%02d", hours, minutes, remainingSeconds)
    } else {
        String.format(Locale.US, "%02d:%02d", minutes, remainingSeconds)
    }
}



// Default height for the content fade gradient
private val DEFAULT_CONTENT_FADE_HEIGHT = 5.dp

@Composable
@SuppressLint("FrequentlyChangingValue")
fun Modifier.verticalColumnScrollbar(
    scrollState: ScrollState,
    // Scrollbar appearance
    width: Dp = 4.dp,
    showScrollBarTrack: Boolean = true,
    scrollBarTrackColor: Color = MediumDarkGray,
    scrollBarColor: Color = MaterialTheme.colorScheme.onBackground,
    scrollBarCornerRadius: Dp = 4.dp,           // Dp radius for both track and thumb
    endPadding: Float = 0f,                     // px from the right edge
    trackHeight: Dp? = null,
    // Gap between track segments and the thumb (vertical gap above and below the thumb)
    thumbGap: Dp = 2.dp,
    maxThumbHeightFraction: Float = 0.75f,      // Maximum thumb height as fraction of track height (0.0..1.0)
    // Content fade effect
    enableTopFade: Boolean = false,
    enableBottomFade: Boolean = false,
    contentFadeHeight: Dp = DEFAULT_CONTENT_FADE_HEIGHT,
    contentFadeColor: Color = MaterialTheme.colorScheme.background
): Modifier {
    val rememberedShowTrack by rememberUpdatedState(showScrollBarTrack)
    val rememberedTrackColor by rememberUpdatedState(scrollBarTrackColor)
    val rememberedScrollBarColor by rememberUpdatedState(scrollBarColor)
    val rememberedWidth by rememberUpdatedState(width)
    val rememberedCornerRadius by rememberUpdatedState(scrollBarCornerRadius)
    val rememberedEndPadding by rememberUpdatedState(endPadding)
    val rememberedTrackHeight by rememberUpdatedState(trackHeight)
    val rememberedEnableTopFade by rememberUpdatedState(enableTopFade)
    val rememberedEnableBottomFade by rememberUpdatedState(enableBottomFade)
    val rememberedContentFadeHeight by rememberUpdatedState(contentFadeHeight)
    val rememberedContentFadeColor by rememberUpdatedState(contentFadeColor)
    val rememberedThumbGap by rememberUpdatedState(thumbGap)
    val rememberedMaxThumbHeightFraction by rememberUpdatedState(maxThumbHeightFraction)

    // State for scrollbar visibility
    var scrollbarVisible by remember { mutableStateOf(false) }
    var hideTimeoutJob by remember { mutableStateOf<Job?>(null) }
    val coroutineScope = rememberWearCoroutineScope()

    // Animate scrollbar opacity
    val scrollbarAlpha by animateFloatAsState(
        targetValue = if (scrollbarVisible) 1f else 0f,
        animationSpec = tween(durationMillis = 250),
        label = "scrollbar_fade"
    )

    // Show scrollbar on scroll interaction
    LaunchedEffect(scrollState.value) {
        scrollbarVisible = true
        hideTimeoutJob?.cancel()
        hideTimeoutJob = coroutineScope.launch {
            delay(2500) // 2.5 seconds
            scrollbarVisible = false
        }
    }

    return this
        .pointerInput(Unit) {
            detectTapGestures {
                scrollbarVisible = true
                hideTimeoutJob?.cancel()
                hideTimeoutJob = coroutineScope.launch {
                    delay(2500)
                    scrollbarVisible = false
                }
            }
        }
        .drawWithContent {
        // Draw content first
        drawContent()

        // --- Fades ---
        val fadeHeightPx = rememberedContentFadeHeight.toPx()
        val componentWidth = size.width
        val componentHeight = size.height
        val currentScrollValue = scrollState.value.toFloat()
        val maxScrollValue = scrollState.maxValue.toFloat()

        if (fadeHeightPx > 0f) {
            if (rememberedEnableTopFade) {
                val topAlpha = (currentScrollValue / fadeHeightPx).coerceIn(0f, 1f)
                if (topAlpha > 0f) {
                    val topFadeBrush = Brush.verticalGradient(
                        colors = listOf(rememberedContentFadeColor, Color.Transparent),
                        startY = 0f,
                        endY = fadeHeightPx.coerceAtMost(componentHeight)
                    )
                    drawRect(
                        brush = topFadeBrush,
                        alpha = topAlpha,
                        topLeft = Offset.Zero,
                        size = Size(componentWidth, fadeHeightPx.coerceAtMost(componentHeight))
                    )
                }
            }
            if (rememberedEnableBottomFade && maxScrollValue > 0) {
                val distanceToBottom = maxScrollValue - currentScrollValue
                val bottomAlpha = (distanceToBottom / fadeHeightPx).coerceIn(0f, 1f)
                if (bottomAlpha > 0f) {
                    val bottomFadeBrush = Brush.verticalGradient(
                        colors = listOf(Color.Transparent, rememberedContentFadeColor),
                        startY = (componentHeight - fadeHeightPx).coerceAtLeast(0f),
                        endY = componentHeight
                    )
                    drawRect(
                        brush = bottomFadeBrush,
                        alpha = bottomAlpha,
                        topLeft = Offset(0f, (componentHeight - fadeHeightPx).coerceAtLeast(0f)),
                        size = Size(componentWidth, fadeHeightPx.coerceAtMost(componentHeight))
                    )
                }
            }
        }

        // --- Scrollbar ---
        val viewportHeight = componentHeight
        val totalContentHeight = (maxScrollValue + viewportHeight).coerceAtLeast(viewportHeight)
        val visibleRatio = (viewportHeight / totalContentHeight).coerceIn(0f, 1f)
        if (visibleRatio >= 1f || maxScrollValue <= 0) return@drawWithContent

        val defaultTrackHeight = viewportHeight
        val actualTrackHeight =
            rememberedTrackHeight?.toPx()?.coerceAtMost(viewportHeight) ?: defaultTrackHeight

        val trackTop = if (actualTrackHeight < viewportHeight) {
            (viewportHeight - actualTrackHeight) / 2f
        } else 0f
        val trackBottom = trackTop + actualTrackHeight

        val barWidthPx = rememberedWidth.toPx()
        val paddingPx = rememberedEndPadding
        val radiusPx = rememberedCornerRadius.toPx()
        val gapPx = rememberedThumbGap.toPx().coerceAtLeast(0f)
        val corner = CornerRadius(radiusPx, radiusPx)

        val minThumbHeight = barWidthPx * 2
        val maxThumbHeight = actualTrackHeight * rememberedMaxThumbHeightFraction.coerceIn(0f, 1f)
        val computedThumbHeight = visibleRatio * actualTrackHeight
        val thumbHeight = computedThumbHeight
            .coerceAtLeast(minThumbHeight)
            .coerceAtMost(maxThumbHeight)

        val availableScrollSpace = maxScrollValue
        val availableTrackSpace = (actualTrackHeight - thumbHeight).coerceAtLeast(0f)
        val scrollProgress =
            if (availableScrollSpace > 0f) currentScrollValue / availableScrollSpace else 0f
        val clampedScrollProgress = scrollProgress.coerceIn(0f, 1f)
        val thumbTop = trackTop + clampedScrollProgress * availableTrackSpace
        val thumbBottom = thumbTop + thumbHeight

        val x = componentWidth - paddingPx - barWidthPx

        // Only draw scrollbar if alpha > 0
        if (scrollbarAlpha > 0f) {
            // 1) TRACK ABOVE (rounded at both ends)
            if (rememberedShowTrack) {
                val topSegTop = trackTop
                val topSegBottom = (thumbTop - gapPx).coerceAtLeast(topSegTop)
                val topHeight = (topSegBottom - topSegTop).coerceAtLeast(0f)
                if (topHeight > 0f) {
                    // Limit radius to half height to keep ends nicely rounded for short segments
                    val r = minOf(radiusPx, topHeight / 2f)
                    drawRoundRect(
                        color = rememberedTrackColor.copy(alpha = scrollbarAlpha),
                        topLeft = Offset(x, topSegTop),
                        size = Size(barWidthPx, topHeight),
                        cornerRadius = CornerRadius(r, r)
                    )
                }

                // 2) TRACK BELOW (rounded at both ends)
                val botSegTop = (thumbBottom + gapPx).coerceAtMost(trackBottom)
                val botSegBottom = trackBottom
                val botHeight = (botSegBottom - botSegTop).coerceAtLeast(0f)
                if (botHeight > 0f) {
                    val r = minOf(radiusPx, botHeight / 2f)
                    drawRoundRect(
                        color = rememberedTrackColor.copy(alpha = scrollbarAlpha),
                        topLeft = Offset(x, botSegTop),
                        size = Size(barWidthPx, botHeight),
                        cornerRadius = CornerRadius(r, r)
                    )
                }
            }

            // 3) THUMB (rounded at both ends)
            drawRoundRect(
                color = rememberedScrollBarColor.copy(alpha = scrollbarAlpha),
                topLeft = Offset(x, thumbTop),
                size = Size(barWidthPx, thumbHeight),
                cornerRadius = corner
            )
        }
    }
}

@Composable
@SuppressLint("FrequentlyChangingValue")
fun Modifier.verticalLazyColumnScrollbar(
    lazyListState: LazyListState,
    // Scrollbar appearance
    width: Dp = 4.dp,
    showScrollBarTrack: Boolean = true,
    scrollBarTrackColor: Color = MaterialTheme.colorScheme.surfaceContainerHigh,
    scrollBarColor: Color = MaterialTheme.colorScheme.onBackground,
    scrollBarCornerRadius: Dp = 4.dp,
    endPadding: Float = 0f,
    trackHeight: Dp? = null,
    thumbGap: Dp = 2.dp,
    maxThumbHeightFraction: Float = 0.75f,      // Maximum thumb height as fraction of track height (0.0..1.0)
    // Content fade effect
    enableTopFade: Boolean = false,
    enableBottomFade: Boolean = false,
    contentFadeHeight: Dp = DEFAULT_CONTENT_FADE_HEIGHT,
    contentFadeColor: Color = MaterialTheme.colorScheme.background
): Modifier {
    val rememberedShowTrack by rememberUpdatedState(showScrollBarTrack)
    val rememberedTrackColor by rememberUpdatedState(scrollBarTrackColor)
    val rememberedScrollBarColor by rememberUpdatedState(scrollBarColor)
    val rememberedWidth by rememberUpdatedState(width)
    val rememberedCornerRadius by rememberUpdatedState(scrollBarCornerRadius)
    val rememberedEndPadding by rememberUpdatedState(endPadding)
    val rememberedTrackHeight by rememberUpdatedState(trackHeight)
    val rememberedEnableTopFade by rememberUpdatedState(enableTopFade)
    val rememberedEnableBottomFade by rememberUpdatedState(enableBottomFade)
    val rememberedContentFadeHeight by rememberUpdatedState(contentFadeHeight)
    val rememberedContentFadeColor by rememberUpdatedState(contentFadeColor)
    val rememberedThumbGap by rememberUpdatedState(thumbGap)
    val rememberedMaxThumbHeightFraction by rememberUpdatedState(maxThumbHeightFraction)

    // State for scrollbar visibility
    var scrollbarVisible by remember { mutableStateOf(false) }
    var hideTimeoutJob by remember { mutableStateOf<Job?>(null) }
    val coroutineScope = rememberWearCoroutineScope()

    // Animate scrollbar opacity
    val scrollbarAlpha by animateFloatAsState(
        targetValue = if (scrollbarVisible) 1f else 0f,
        animationSpec = tween(durationMillis = 250),
        label = "scrollbar_fade"
    )

    val layoutInfo = lazyListState.layoutInfo
    val visibleItemsInfo = layoutInfo.visibleItemsInfo

    // Show scrollbar on scroll interaction - use firstVisibleItemIndex to track scroll changes
    val firstVisibleItemIndex = visibleItemsInfo.firstOrNull()?.index ?: 0
    LaunchedEffect(firstVisibleItemIndex, lazyListState.firstVisibleItemScrollOffset) {
        scrollbarVisible = true
        hideTimeoutJob?.cancel()
        hideTimeoutJob = coroutineScope.launch {
            delay(2500) // 2.5 seconds
            scrollbarVisible = false
        }
    }

    return this
        .pointerInput(Unit) {
            detectTapGestures {
                scrollbarVisible = true
                hideTimeoutJob?.cancel()
                hideTimeoutJob = coroutineScope.launch {
                    delay(2500)
                    scrollbarVisible = false
                }
            }
        }
        .drawWithContent {
        drawContent()

        val componentWidth = size.width
        val componentHeight = size.height
        val viewportHeight = componentHeight

        // Calculate scroll position and total content height
        val firstVisibleItem = visibleItemsInfo.firstOrNull()
        
        if (firstVisibleItem == null || layoutInfo.totalItemsCount == 0) {
            return@drawWithContent
        }

        // Calculate current scroll position (pixels scrolled)
        val currentScrollValue = if (firstVisibleItem.index > 0) {
            // Estimate: sum of heights of items before first visible item
            // Use average item height from visible items as estimate
            val avgItemHeight = if (visibleItemsInfo.isNotEmpty()) {
                visibleItemsInfo.sumOf { it.size }.toFloat() / visibleItemsInfo.size
            } else {
                firstVisibleItem.size.toFloat()
            }
            (firstVisibleItem.index * avgItemHeight) - firstVisibleItem.offset
        } else {
            (-firstVisibleItem.offset).toFloat()
        }

        // Calculate total content height
        // Estimate based on visible items and total item count
        val avgItemHeight = if (visibleItemsInfo.isNotEmpty()) {
            visibleItemsInfo.sumOf { it.size }.toFloat() / visibleItemsInfo.size
        } else {
            firstVisibleItem.size.toFloat()
        }
        val estimatedTotalHeight = layoutInfo.totalItemsCount * avgItemHeight
        val maxScrollValue = (estimatedTotalHeight - viewportHeight).coerceAtLeast(0f)

        // --- Fades ---
        val fadeHeightPx = rememberedContentFadeHeight.toPx()
        if (fadeHeightPx > 0f) {
            if (rememberedEnableTopFade) {
                val topAlpha = (currentScrollValue / fadeHeightPx).coerceIn(0f, 1f)
                if (topAlpha > 0f) {
                    val topFadeBrush = Brush.verticalGradient(
                        colors = listOf(rememberedContentFadeColor, Color.Transparent),
                        startY = 0f,
                        endY = fadeHeightPx.coerceAtMost(componentHeight)
                    )
                    drawRect(
                        brush = topFadeBrush,
                        alpha = topAlpha,
                        topLeft = Offset.Zero,
                        size = Size(componentWidth, fadeHeightPx.coerceAtMost(componentHeight))
                    )
                }
            }
            if (rememberedEnableBottomFade && maxScrollValue > 0) {
                val distanceToBottom = maxScrollValue - currentScrollValue
                val bottomAlpha = (distanceToBottom / fadeHeightPx).coerceIn(0f, 1f)
                if (bottomAlpha > 0f) {
                    val bottomFadeBrush = Brush.verticalGradient(
                        colors = listOf(Color.Transparent, rememberedContentFadeColor),
                        startY = (componentHeight - fadeHeightPx).coerceAtLeast(0f),
                        endY = componentHeight
                    )
                    drawRect(
                        brush = bottomFadeBrush,
                        alpha = bottomAlpha,
                        topLeft = Offset(0f, (componentHeight - fadeHeightPx).coerceAtLeast(0f)),
                        size = Size(componentWidth, fadeHeightPx.coerceAtMost(componentHeight))
                    )
                }
            }
        }

        // --- Scrollbar ---
        val totalContentHeight = (maxScrollValue + viewportHeight).coerceAtLeast(viewportHeight)
        val visibleRatio = (viewportHeight / totalContentHeight).coerceIn(0f, 1f)
        if (visibleRatio >= 1f || maxScrollValue <= 0) return@drawWithContent

        val defaultTrackHeight = viewportHeight
        val actualTrackHeight =
            rememberedTrackHeight?.toPx()?.coerceAtMost(viewportHeight) ?: defaultTrackHeight

        val trackTop = if (actualTrackHeight < viewportHeight) {
            (viewportHeight - actualTrackHeight) / 2f
        } else 0f
        val trackBottom = trackTop + actualTrackHeight

        val barWidthPx = rememberedWidth.toPx()
        val paddingPx = rememberedEndPadding
        val radiusPx = rememberedCornerRadius.toPx()
        val gapPx = rememberedThumbGap.toPx().coerceAtLeast(0f)
        val corner = CornerRadius(radiusPx, radiusPx)

        val minThumbHeight = barWidthPx * 2
        val maxThumbHeight = actualTrackHeight * rememberedMaxThumbHeightFraction.coerceIn(0f, 1f)
        val computedThumbHeight = visibleRatio * actualTrackHeight
        val thumbHeight = computedThumbHeight
            .coerceAtLeast(minThumbHeight)
            .coerceAtMost(maxThumbHeight)

        val availableScrollSpace = maxScrollValue
        val availableTrackSpace = (actualTrackHeight - thumbHeight).coerceAtLeast(0f)
        val scrollProgress =
            if (availableScrollSpace > 0f) currentScrollValue / availableScrollSpace else 0f
        val clampedScrollProgress = scrollProgress.coerceIn(0f, 1f)
        val thumbTop = trackTop + clampedScrollProgress * availableTrackSpace
        val thumbBottom = thumbTop + thumbHeight

        val x = componentWidth - paddingPx - barWidthPx

        // Only draw scrollbar if alpha > 0
        if (scrollbarAlpha > 0f) {
            // 1) TRACK ABOVE
            if (rememberedShowTrack) {
                val topSegTop = trackTop
                val topSegBottom = (thumbTop - gapPx).coerceAtLeast(topSegTop)
                val topHeight = (topSegBottom - topSegTop).coerceAtLeast(0f)
                if (topHeight > 0f) {
                    val r = minOf(radiusPx, topHeight / 2f)
                    drawRoundRect(
                        color = rememberedTrackColor.copy(alpha = scrollbarAlpha),
                        topLeft = Offset(x, topSegTop),
                        size = Size(barWidthPx, topHeight),
                        cornerRadius = CornerRadius(r, r)
                    )
                }

                // 2) TRACK BELOW
                val botSegTop = (thumbBottom + gapPx).coerceAtMost(trackBottom)
                val botSegBottom = trackBottom
                val botHeight = (botSegBottom - botSegTop).coerceAtLeast(0f)
                if (botHeight > 0f) {
                    val r = minOf(radiusPx, botHeight / 2f)
                    drawRoundRect(
                        color = rememberedTrackColor.copy(alpha = scrollbarAlpha),
                        topLeft = Offset(x, botSegTop),
                        size = Size(barWidthPx, botHeight),
                        cornerRadius = CornerRadius(r, r)
                    )
                }
            }

            // 3) THUMB
            drawRoundRect(
                color = rememberedScrollBarColor.copy(alpha = scrollbarAlpha),
                topLeft = Offset(x, thumbTop),
                size = Size(barWidthPx, thumbHeight),
                cornerRadius = corner
            )
        }
    }
}

fun Context.findActivity(): Activity? {
    var currentContext = this
    while (currentContext is ContextWrapper) {
        if (currentContext is Activity) {
            return currentContext
        }
        currentContext = currentContext.baseContext
    }
    return null
}

// Helper object to manage sync handshake state
object SyncHandshakeManager {
    private val pendingAcks = ConcurrentHashMap<String, CompletableDeferred<Unit>>()
    private val pendingCompletions = ConcurrentHashMap<String, CompletableDeferred<Unit>>()
    private val pendingErrors = ConcurrentHashMap<String, CompletableDeferred<String>>()
    private val completedCompletions = ConcurrentHashMap.newKeySet<String>()
    private val completedErrors = ConcurrentHashMap<String, String>()

    fun registerAckWaiter(transactionId: String): CompletableDeferred<Unit> {
        val deferred = CompletableDeferred<Unit>()
        pendingAcks[transactionId] = deferred
        return deferred
    }

    fun registerCompletionWaiter(transactionId: String): CompletableDeferred<Unit> {
        if (completedCompletions.remove(transactionId)) {
            return CompletableDeferred<Unit>().apply { complete(Unit) }
        }
        return pendingCompletions.compute(transactionId) { _, existing ->
            when {
                existing == null -> CompletableDeferred<Unit>()
                existing.isCancelled -> CompletableDeferred<Unit>()
                else -> existing
            }
        } ?: CompletableDeferred<Unit>()
    }

    fun registerErrorWaiter(transactionId: String): CompletableDeferred<String> {
        val completedError = completedErrors.remove(transactionId)
        if (completedError != null) {
            return CompletableDeferred<String>().apply { complete(completedError) }
        }
        return pendingErrors.compute(transactionId) { _, existing ->
            when {
                existing == null -> CompletableDeferred<String>()
                existing.isCancelled -> CompletableDeferred<String>()
                else -> existing
            }
        } ?: CompletableDeferred<String>()
    }
    
    fun hasError(transactionId: String): Boolean {
        if (completedErrors.containsKey(transactionId)) return true
        val deferred = pendingErrors[transactionId]
        return deferred?.isCompleted == true
    }

    fun completeAck(transactionId: String) {
        pendingAcks.remove(transactionId)?.complete(Unit)
    }

    fun completeCompletion(transactionId: String) {
        completedCompletions.add(transactionId)
        pendingCompletions[transactionId]?.let {
            if (!it.isCompleted) {
                it.complete(Unit)
            }
        }
    }

    fun hasCompletion(transactionId: String): Boolean {
        if (completedCompletions.contains(transactionId)) return true
        val deferred = pendingCompletions[transactionId]
        return deferred?.isCompleted == true
    }

    fun completeError(transactionId: String, errorMessage: String) {
        completedErrors[transactionId] = errorMessage
        pendingErrors[transactionId]?.let {
            if (!it.isCompleted) {
                it.complete(errorMessage)
            }
        }
    }

    fun cleanup(transactionId: String) {
        pendingAcks.remove(transactionId)?.cancel()
        pendingCompletions.remove(transactionId)?.cancel()
        pendingErrors.remove(transactionId)?.cancel()
        completedCompletions.remove(transactionId)
        completedErrors.remove(transactionId)
    }
}

private object WorkoutHistorySyncFaultInjection {
    private const val PREFS_NAME = "e2e_workout_history_sync_faults"
    private const val TARGET_CHUNK_INDEX_KEY = "target_chunk_index"
    private const val SKIP_INITIAL_CHUNK_ONCE_KEY = "skip_initial_chunk_once"
    private const val SKIP_INITIAL_CHUNK_CONSUMED_KEY = "skip_initial_chunk_consumed"
    private const val SEND_STALE_RETRY_AFTER_COMPLETION_ONCE_KEY =
        "send_stale_retry_after_completion_once"
    private const val SEND_STALE_RETRY_AFTER_COMPLETION_CONSUMED_KEY =
        "send_stale_retry_after_completion_consumed"

    fun shouldSkipInitialChunkOnce(
        context: android.content.Context?,
        chunkIndex: Int,
        chunksCount: Int
    ): Boolean {
        if (context == null || chunksCount <= 1) return false
        val prefs = context.getSharedPreferences(PREFS_NAME, android.content.Context.MODE_PRIVATE)
        if (!prefs.getBoolean(SKIP_INITIAL_CHUNK_ONCE_KEY, false)) return false
        if (prefs.getBoolean(SKIP_INITIAL_CHUNK_CONSUMED_KEY, false)) return false
        val configuredIndex = prefs.getInt(TARGET_CHUNK_INDEX_KEY, -1)
        val fallbackIndex = when {
            chunksCount >= 3 -> 1
            else -> 0
        }
        val targetIndex = configuredIndex.takeIf { it in 0 until chunksCount - 1 } ?: fallbackIndex
        if (chunkIndex != targetIndex) return false
        prefs.edit {
            putBoolean(SKIP_INITIAL_CHUNK_CONSUMED_KEY, true)
        }
        Log.w(
            "WorkoutSync",
            "E2E fault injection: skipping initial workout history chunk index=$chunkIndex once"
        )
        return true
    }

    fun consumeLateStaleRetryAfterCompletionSpec(
        context: android.content.Context?,
        chunksCount: Int
    ): Int? {
        if (context == null || chunksCount == 0) return null
        val prefs = context.getSharedPreferences(PREFS_NAME, android.content.Context.MODE_PRIVATE)
        if (!prefs.getBoolean(SEND_STALE_RETRY_AFTER_COMPLETION_ONCE_KEY, false)) return null
        if (prefs.getBoolean(SEND_STALE_RETRY_AFTER_COMPLETION_CONSUMED_KEY, false)) return null
        val configuredIndex = prefs.getInt(TARGET_CHUNK_INDEX_KEY, -1)
        val fallbackIndex = when {
            chunksCount >= 2 -> 1
            else -> 0
        }
        val targetIndex = configuredIndex.takeIf { it in 0 until chunksCount } ?: fallbackIndex
        prefs.edit {
            putBoolean(SEND_STALE_RETRY_AFTER_COMPLETION_CONSUMED_KEY, true)
        }
        return targetIndex
    }
}

internal data class MissingChunksSyncError(
    val missingIndices: List<Int>,
    val retryGeneration: Int,
)

internal object WorkoutHistoryRetryProtocol {
    fun parseMissingChunksError(errorMessage: String): MissingChunksSyncError? {
        return try {
            val indicesPattern = Regex("Missing indices: \\[(\\d+(?:, \\d+)*)\\]")
            val retryGenerationPattern = Regex("Retry generation: (\\d+)")
            val missingIndices = indicesPattern.find(errorMessage)
                ?.groupValues
                ?.get(1)
                ?.split(", ")
                ?.mapNotNull { it.toIntOrNull() }
                ?: emptyList()
            if (missingIndices.isEmpty()) {
                return null
            }
            val retryGeneration = retryGenerationPattern.find(errorMessage)
                ?.groupValues
                ?.get(1)
                ?.toIntOrNull()
                ?.coerceAtLeast(1)
                ?: 1
            MissingChunksSyncError(
                missingIndices = missingIndices,
                retryGeneration = retryGeneration
            )
        } catch (e: Exception) {
            Log.e("DataLayerSync", "Failed to parse missing chunks from error message: $errorMessage", e)
            null
        }
    }
}

/**
 * Checks whether the paired phone transport is reachable before attempting sync.
 * The transaction handshake remains the authoritative check that the phone app is installed
 * and listening; static capability discovery can temporarily return an empty set after installs.
 * Retries up to 3 times with exponential backoff.
 */
suspend fun checkConnection(
    context: android.content.Context,
    maxRetries: Int = 3
): Boolean = withContext(Dispatchers.IO) {
    var attempt = 0
    while (attempt < maxRetries) {
        try {
            Log.d("WorkoutSync", "checkConnection: Checking connection (attempt ${attempt + 1}/$maxRetries)")
            val nodes = Tasks.await(
                Wearable.getNodeClient(context).connectedNodes,
                10,
                java.util.concurrent.TimeUnit.SECONDS
            )
            val hasConnection = nodes.isNotEmpty()
            
            Log.d("WorkoutSync", "checkConnection: Found ${nodes.size} connected node(s): ${nodes.map { it.id }}")
            
            if (hasConnection) {
                Log.d("WorkoutSync", "checkConnection: Paired phone transport reachable: ${nodes.size} node(s)")
                return@withContext true
            } else {
                Log.w("WorkoutSync", "checkConnection: No paired phone transport found (attempt ${attempt + 1}/$maxRetries)")
            }
        } catch (e: Exception) {
            Log.w("WorkoutSync", "checkConnection: Connection check failed (attempt ${attempt + 1}/$maxRetries): ${e.message}", e)
        }
        
        attempt++
        if (attempt < maxRetries) {
            // Exponential backoff: 500ms, 1000ms, 2000ms
            val delayMs = 500L * (1 shl (attempt - 1))
            delay(delayMs)
        }
    }
    
    Log.e("DataLayerSync", "Connection check failed after $maxRetries attempts")
    false
}

/** Tasks.await blocks forever when the Play Services connection is wedged; cap it so callers
 *  can treat a stalled DataLayer put as best-effort instead of hanging their flow. */
suspend fun <T> awaitDataLayerTaskWithTimeout(
    timeoutMillis: Long,
    await: () -> T
): T? = withTimeoutOrNull(timeoutMillis) { withContext(Dispatchers.IO) { await() } }

suspend fun sendSyncRequest(dataClient: DataClient, transactionId: String, context: android.content.Context? = null): Boolean {
    val maxRetries = 3
    var attempt = 0
    
    while (attempt < maxRetries) {
        try {
            Log.d("DataLayerSync", "Starting handshake for transaction: $transactionId (attempt ${attempt + 1}/$maxRetries)")
            
            // Note: Connection check is done by the caller (sendWorkoutHistoryStore)
            // to avoid redundant checks
            
            // Register waiter BEFORE sending request to avoid race condition
            val ackWaiter = SyncHandshakeManager.registerAckWaiter(transactionId)
            
            val requestPath = DataLayerPaths.buildPath(DataLayerPaths.SYNC_REQUEST_PREFIX, transactionId)
            val request = PutDataMapRequest.create(requestPath).apply {
                dataMap.putString("transactionId", transactionId)
                dataMap.putString("timestamp", System.currentTimeMillis().toString())
            }.asPutDataRequest().setUrgent()
            
            Log.d("DataLayerSync", "Sending sync request for transaction: $transactionId")
            val putResult = awaitDataLayerTaskWithTimeout(10_000L) {
                Tasks.await(dataClient.putDataItem(request))
            }
            if (putResult == null) {
                // The local DataLayer put itself stalled: retrying cannot help until the
                // Play Services connection recovers, so fail the handshake immediately.
                Log.e("DataLayerSync", "Sync request put stalled for transaction: $transactionId")
                SyncHandshakeManager.cleanup(transactionId)
                return false
            }
            
            Log.d("DataLayerSync", "Waiting for acknowledgment for transaction: $transactionId")
            // Wait for acknowledgment with timeout
            val ackReceived = withTimeoutOrNull(DataLayerListenerService.HANDSHAKE_TIMEOUT_MS) {
                ackWaiter.await()
                Log.d("DataLayerSync", "Received acknowledgment for transaction: $transactionId")
                true
            } ?: false
            
            if (!ackReceived) {
                Log.e("DataLayerSync", "Handshake timeout for transaction: $transactionId after ${DataLayerListenerService.HANDSHAKE_TIMEOUT_MS}ms (attempt ${attempt + 1}/$maxRetries)")
                if (attempt < maxRetries - 1) {
                    // Exponential backoff with jitter
                    val baseDelay = 500L * (1 shl attempt)
                    val jitter = (0..100).random().toLong()
                    delay(baseDelay + jitter)
                    attempt++
                    continue
                }
                SyncHandshakeManager.cleanup(transactionId)
                return false
            } else {
                Log.d("DataLayerSync", "Handshake successful for transaction: $transactionId")
                return true
            }
        } catch (exception: Exception) {
            Log.e("DataLayerSync", "Error sending sync request for transaction: $transactionId (attempt ${attempt + 1}/$maxRetries): ${exception.message}", exception)
            if (attempt < maxRetries - 1) {
                // Exponential backoff with jitter
                val baseDelay = 500L * (1 shl attempt)
                val jitter = (0..100).random().toLong()
                delay(baseDelay + jitter)
                attempt++
                continue
            }
            SyncHandshakeManager.cleanup(transactionId)
            return false
        }
    }
    
    SyncHandshakeManager.cleanup(transactionId)
    return false
}

suspend fun waitForSyncCompletion(transactionId: String): Boolean {
    return try {
        val completionWaiter = SyncHandshakeManager.registerCompletionWaiter(transactionId)
        
        // await() handles already-completed deferreds correctly, so we can use it directly
        // But check first for early return and logging
        if (completionWaiter.isCompleted) {
            Log.d("DataLayerSync", "Completion waiter already completed for transaction: $transactionId")
            SyncHandshakeManager.cleanup(transactionId)
            return true
        }
        
        val completionReceived = withTimeoutOrNull(DataLayerListenerService.COMPLETION_TIMEOUT_MS) {
            completionWaiter.await()
            true
        } ?: false
        
        if (!completionReceived) {
            Log.w("DataLayerSync", "Completion timeout for transaction: $transactionId (data may have been received)")
        }
        
        SyncHandshakeManager.cleanup(transactionId)
        completionReceived
    } catch (exception: Exception) {
        Log.e("DataLayerSync", "Error waiting for sync completion", exception)
        SyncHandshakeManager.cleanup(transactionId)
        false
    }
}

suspend fun sendWorkoutStore(
    dataClient: DataClient,
    workoutStore: WorkoutStore,
    profileId: String,
    editIntent: WatchWorkoutDefinitionEditIntent? = null,
) {
    val transactionId = UUID.randomUUID().toString()
    Log.d("DataLayerSync", "Starting workout store sync, transactionId=$transactionId")
    try {
        val handshakeSuccess = sendSyncRequest(dataClient, transactionId)
        if (!handshakeSuccess) {
            Log.e(
                "DataLayerSync",
                "Failed to establish connection for workout store sync (transaction: $transactionId)"
            )
            throw IllegalStateException("Workout store handshake failed for transaction: $transactionId")
        }

        val completionWaiter = SyncHandshakeManager.registerCompletionWaiter(transactionId)
        val errorWaiter = SyncHandshakeManager.registerErrorWaiter(transactionId)

        val workoutStorePath = DataLayerPaths.buildPath(DataLayerPaths.WORKOUT_STORE_PREFIX, transactionId)
        val request = PutDataMapRequest.create(workoutStorePath).apply {
            // A structured edit is self-contained. Omitting the session-hydrated snapshot makes an
            // old phone fail the transaction instead of silently applying it as a legacy merge and
            // acknowledging an edit it does not understand.
            if (editIntent == null) {
                val jsonString = fromWorkoutStoreToJSON(workoutStore)
                dataMap.putByteArray("compressedJson", compressString(jsonString))
            }
            dataMap.putString("timestamp", System.currentTimeMillis().toString())
            dataMap.putString("transactionId", transactionId)
            // Which profile this store belongs to; the phone applies it there, not to whichever
            // profile happens to be open.
            dataMap.putString(PROFILE_ID_KEY, profileId)
            // New clients name the exact fields they edited and send no snapshot at all.
            editIntent?.let { intent ->
                dataMap.putString(
                    WORKOUT_DEFINITION_EDIT_KEY,
                    WatchWorkoutDefinitionEditCodec.encode(intent),
                )
            }
        }.asPutDataRequest().setUrgent()

        Tasks.await(dataClient.putDataItem(request))

        val completionTimeout = DataLayerListenerService.calculateCompletionTimeout(1)
        Log.d(
            "DataLayerSync",
            "Using completion timeout: ${completionTimeout}ms for workout store, transaction: $transactionId"
        )

        val result = withTimeoutOrNull(completionTimeout) {
            select<Pair<Boolean, String?>> {
                completionWaiter.onAwait.invoke {
                    Pair(true, null)
                }
                errorWaiter.onAwait.invoke { errorMessage ->
                    Pair(false, errorMessage)
                }
            }
        }

        when {
            result == null -> {
                Log.e(
                    "DataLayerSync",
                    "Completion timeout for workout store transaction: $transactionId (timeout: ${completionTimeout}ms)"
                )
                SyncHandshakeManager.cleanup(transactionId)
                throw IllegalStateException(
                    "Workout store sync timed out for transaction: $transactionId after ${completionTimeout}ms"
                )
            }
            result.first -> {
                Log.d("DataLayerSync", "Sync completed successfully for transaction: $transactionId")
                SyncHandshakeManager.cleanup(transactionId)
            }
            else -> {
                val errorMessage = result.second ?: "Unknown error"
                Log.e(
                    "DataLayerSync",
                    "Sync error for workout store transaction: $transactionId, error: $errorMessage"
                )
                SyncHandshakeManager.cleanup(transactionId)
                throw IllegalStateException(
                    "Workout store sync failed for transaction: $transactionId, error: $errorMessage"
                )
            }
        }
    } catch (exception: Exception) {
        SyncHandshakeManager.cleanup(transactionId)
        throw exception
    }
}

private val workoutHistoryStoreGson by lazy {
    GsonBuilder()
        .registerTypeAdapter(LocalDate::class.java, WearLocalDateAdapter())
        .registerTypeAdapter(LocalTime::class.java, WearLocalTimeAdapter())
        .registerTypeAdapter(LocalDateTime::class.java, WearLocalDateTimeAdapter())
        .registerTypeAdapter(Set::class.java, SetAdapter())
        .registerTypeAdapter(SetData::class.java, SetDataAdapter())
        .registerTypeAdapter(BodyWeightSetData::class.java, SetDataAdapter())
        .registerTypeAdapter(EnduranceSetData::class.java, SetDataAdapter())
        .registerTypeAdapter(TimedDurationSetData::class.java, SetDataAdapter())
        .registerTypeAdapter(RestSetData::class.java, SetDataAdapter())
        .registerTypeAdapter(WeightSetData::class.java, SetDataAdapter())
        .registerTypeAdapter(ExerciseSessionSnapshot::class.java, ExerciseSessionSnapshotAdapter())
        .registerTypeAdapter(com.gabstra.myworkoutassistant.shared.WorkoutHistory::class.java, WorkoutHistoryAdapter())
        .registerTypeAdapter(UInt::class.java, UIntAdapter())
        .create()
}

/**
 * Sends a WorkoutHistoryStore to the phone via the Data Layer.
 * @param transactionId Optional; if null, one is generated. Caller can pass one to register for SYNC_COMPLETE (markHistorySyncedForTransaction).
 * @return Pair(success, transactionIdUsed). The transactionId is always returned so the caller can register it for completion tracking.
 */
suspend fun sendWorkoutHistoryStore(
    dataClient: DataClient,
    workoutHistoryStore: WorkoutHistoryStore,
    context: android.content.Context? = null,
    transactionId: String? = null,
    profileId: String? = null,
    batchPreflight: WorkoutHistoryBatchSendPreflight? = null,
    reconciliationOnly: Boolean = false
): Pair<Boolean, String> {
    val usedTransactionId = transactionId ?: UUID.randomUUID().toString()
    if (WorkoutHistoryTransferCoordinator.sendMutex.isLocked) {
        Log.d(
            "DataLayerSync",
            "Queued workout history transaction behind an active send: $usedTransactionId"
        )
    }
    return WorkoutHistoryTransferCoordinator.sendMutex.withLock {
        sendWorkoutHistoryStoreInternal(
            dataClient = dataClient,
            workoutHistoryStore = workoutHistoryStore,
            context = context,
            usedTransactionId = usedTransactionId,
            profileId = profileId,
            batchPreflight = batchPreflight,
            reconciliationOnly = reconciliationOnly
        )
    }
}

data class WorkoutHistoryBatchSendPreflight(
    val connectionAvailable: Boolean,
    val handshakeSucceeded: Boolean
)

/**
 * Performs the one-off network checks for a batch of history sends: removes abandoned payloads,
 * verifies the phone transport, and completes a single handshake. Callers pass the result to
 * [sendWorkoutHistoryStore] so individual sends skip the repeated preamble.
 */
internal suspend fun prepareWorkoutHistoryBatchSend(
    context: Context,
    dataClient: DataClient
): WorkoutHistoryBatchSendPreflight {
    cleanupAbandonedWorkoutHistoryPayloadDataItems(dataClient)

    val connectionAvailable = checkConnection(context)
    if (!connectionAvailable) {
        Log.d("DataLayerSync", "Skipping workout history batch sync - phone not connected")
        return WorkoutHistoryBatchSendPreflight(
            connectionAvailable = false,
            handshakeSucceeded = false
        )
    }

    val handshakeTransactionId = UUID.randomUUID().toString()
    val handshakeSucceeded = try {
        sendSyncRequest(dataClient, handshakeTransactionId, context)
    } finally {
        SyncHandshakeManager.cleanup(handshakeTransactionId)
        cleanupWorkoutHistoryTransactionDataItems(dataClient, handshakeTransactionId)
    }
    if (!handshakeSucceeded) {
        Log.w(
            "DataLayerSync",
            "Batch handshake failed (no ACK) - proceeding with best-effort sends"
        )
    }
    return WorkoutHistoryBatchSendPreflight(
        connectionAvailable = true,
        handshakeSucceeded = handshakeSucceeded
    )
}

private suspend fun sendWorkoutHistoryStoreInternal(
    dataClient: DataClient,
    workoutHistoryStore: WorkoutHistoryStore,
    context: android.content.Context?,
    usedTransactionId: String,
    profileId: String?,
    batchPreflight: WorkoutHistoryBatchSendPreflight?,
    reconciliationOnly: Boolean
): Pair<Boolean, String> {
    try {
        if (batchPreflight == null) {
            cleanupAbandonedWorkoutHistoryPayloadDataItems(dataClient)

            // Check if phone is connected before attempting sync
            // This prevents sync attempts when phone is not available
            if (context != null) {
                val hasConnection = withContext(Dispatchers.IO) {
                    checkConnection(context)
                }
                if (!hasConnection) {
                    Log.d("DataLayerSync", "Skipping workout history sync - phone not connected (transaction: $usedTransactionId)")
                    return Pair(false, usedTransactionId)
                }
            }

            // Send sync request and wait for acknowledgment
            val handshakeSuccess = sendSyncRequest(dataClient, usedTransactionId, context)
            if (!handshakeSuccess) {
                // Handshake (ACK) failed or timed out, but the phone clearly received the request
                // in our logs, so fall back to best-effort send instead of aborting.
                // This avoids blocking sync when the ACK data item doesn't make it back to the watch.
                Log.w(
                    "DataLayerSync",
                    "Handshake failed (no ACK) for transaction: $usedTransactionId - proceeding with best-effort send"
                )
            }
        } else if (!batchPreflight.connectionAvailable) {
            Log.d("DataLayerSync", "Skipping workout history sync - phone not connected (transaction: $usedTransactionId)")
            return Pair(false, usedTransactionId)
        }

        // Register completion and error waiters BEFORE sending data
        val completionWaiter = SyncHandshakeManager.registerCompletionWaiter(usedTransactionId)
        val errorWaiter = SyncHandshakeManager.registerErrorWaiter(usedTransactionId)

    val jsonString = workoutHistoryStoreGson.toJson(workoutHistoryStore)
    val chunkSize = 90_000
    val compressedData = compressString(jsonString)
    val chunks = ArrayList<ByteArray>((compressedData.size + chunkSize - 1) / chunkSize)
    var offset = 0
    while (offset < compressedData.size) {
        val end = minOf(offset + chunkSize, compressedData.size)
        chunks += compressedData.copyOfRange(offset, end)
        offset = end
    }
    Log.d(
        "WorkoutSync",
        "SYNC_TRACE event=start side=wear direction=send tx=$usedTransactionId historyId=${workoutHistoryStore.WorkoutHistory.id} isDone=${workoutHistoryStore.WorkoutHistory.isDone} chunks=${chunks.size} bytes=${compressedData.size}"
    )

        val startPrefix = if (reconciliationOnly) {
            DataLayerPaths.WORKOUT_HISTORY_RECONCILE_START_PREFIX
        } else {
            DataLayerPaths.WORKOUT_HISTORY_START_PREFIX
        }
        val chunkPrefix = if (reconciliationOnly) DataLayerPaths.WORKOUT_HISTORY_RECONCILE_CHUNK_PREFIX
            else DataLayerPaths.WORKOUT_HISTORY_CHUNK_PREFIX
        val startPath = DataLayerPaths.buildPath(startPrefix, usedTransactionId)
        val startRequest = PutDataMapRequest.create(startPath).apply {
            dataMap.putBoolean("isStart", true)
            dataMap.putInt("chunksCount", chunks.size)
            dataMap.putString("timestamp", System.currentTimeMillis().toString())
            dataMap.putString("transactionId", usedTransactionId)
            // Which profile produced this session, so the phone files it with the right person.
            (profileId ?: if (reconciliationOnly) null else context?.let { Profiles.activeProfileId(it) })
                ?.let { dataMap.putString(PROFILE_ID_KEY, it) }
            if (reconciliationOnly) dataMap.putBoolean("reconciliationOnly", true)
        }.asPutDataRequest().setUrgent()

        Tasks.await(dataClient.putDataItem(startRequest))

        // Send chunks with indices
        chunks.forEachIndexed { index, chunk ->
            val isLastChunk = index == chunks.size - 1
            val shouldSkipForE2e = WorkoutHistorySyncFaultInjection.shouldSkipInitialChunkOnce(
                context = context,
                chunkIndex = index,
                chunksCount = chunks.size
            )
            val chunkPath = DataLayerPaths.buildPath(chunkPrefix, usedTransactionId, index)

            val request = PutDataMapRequest.create(chunkPath).apply {
                dataMap.putByteArray("chunk", chunk)
                dataMap.putInt("chunkIndex", index)
                if(isLastChunk) {
                    dataMap.putBoolean("isLastChunk", true)
                }
                dataMap.putString("timestamp", System.currentTimeMillis().toString())
                dataMap.putString("transactionId", usedTransactionId)
            }.asPutDataRequest().setUrgent()

            Log.d(
                "WorkoutSync",
                "SYNC_TRACE event=chunk side=wear direction=send tx=$usedTransactionId index=$index isLast=$isLastChunk isRetry=false"
            )
            if (!shouldSkipForE2e) {
                Tasks.await(dataClient.putDataItem(request))
            }

        }

        // Calculate dynamic timeout based on chunk count
        val completionTimeout = DataLayerListenerService.calculateCompletionTimeout(chunks.size)
        Log.d("DataLayerSync", "Using dynamic completion timeout: ${completionTimeout}ms for ${chunks.size} chunks, transaction: $usedTransactionId")

        // Wait for either completion, error, or timeout - with retry logic
        var retryAttempt = 0
        val maxRetries = 5 // Increased from 3 to 5 for better recovery
        var currentCompletionWaiter = completionWaiter
        var currentErrorWaiter = errorWaiter

        while (retryAttempt <= maxRetries) {
            // Use select which handles already-completed deferreds correctly
            // onAwait will immediately return if the deferred is already completed
            val result = withTimeoutOrNull(completionTimeout) {
                select<Pair<Boolean, String?>> {
                    currentCompletionWaiter.onAwait.invoke {
                        Pair(true, null)
                    }
                    currentErrorWaiter.onAwait.invoke { errorMessage ->
                        Pair(false, errorMessage)
                    }
                }
            }
            
            // Check if completion was already received (select handles this, but we check for logging)
            if (currentCompletionWaiter.isCompleted && result?.first != true) {
                Log.d("DataLayerSync", "Completion waiter was already completed for workout history transaction: $usedTransactionId")
                SyncHandshakeManager.cleanup(usedTransactionId)
                return Pair(true, usedTransactionId)
            }
            
            when {
                result == null -> {
                    // Timeout occurred
                    Log.e("DataLayerSync", "Completion timeout for workout history transaction: $usedTransactionId (attempt $retryAttempt)")
                    if (retryAttempt < maxRetries) {
                        // Exponential backoff with jitter for timeout retries
                        val baseDelay = 500L * (1 shl retryAttempt)
                        val jitter = (0..200).random().toLong()
                        delay(baseDelay + jitter)
                        retryAttempt++
                        // Re-register waiters for retry
                        currentCompletionWaiter = SyncHandshakeManager.registerCompletionWaiter(usedTransactionId)
                        currentErrorWaiter = SyncHandshakeManager.registerErrorWaiter(usedTransactionId)
                        continue
                    }
                    Log.d(
                        "WorkoutSync",
                        "SYNC_TRACE event=complete side=wear direction=recv tx=$usedTransactionId result=timeout"
                    )
                    SyncHandshakeManager.cleanup(usedTransactionId)
                    return Pair(false, usedTransactionId)
                }
                result.first -> {
                    // Completion received
                    Log.d("DataLayerSync", "Sync completed successfully for workout history transaction: $usedTransactionId")
                    Log.d(
                        "WorkoutSync",
                        "SYNC_TRACE event=complete side=wear direction=recv tx=$usedTransactionId result=success"
                    )
                    return finishSuccessfulWorkoutHistorySend(
                        dataClient = dataClient,
                        context = context,
                        transactionId = usedTransactionId,
                        chunks = chunks,
                        chunkPrefix = chunkPrefix
                    )
                }
                else -> {
                    // Error received
                    val errorMessage = result.second ?: "Unknown error"
                    Log.e("DataLayerSync", "Sync error for workout history transaction: $usedTransactionId, error: $errorMessage (attempt $retryAttempt)")
                    Log.d(
                        "WorkoutSync",
                        "SYNC_TRACE event=error side=wear direction=recv tx=$usedTransactionId message=$errorMessage"
                    )
                    
                    // Check if it's a missing chunks error and we can retry
                    if (errorMessage.startsWith("MISSING_CHUNKS:") && retryAttempt < maxRetries) {
                        val missingChunksError = WorkoutHistoryRetryProtocol.parseMissingChunksError(errorMessage)
                        if (missingChunksError != null && missingChunksError.missingIndices.isNotEmpty()) {
                            val missingIndices = missingChunksError.missingIndices
                            val retryGeneration = missingChunksError.retryGeneration
                            // Check if completion was already received before starting retry
                            if (SyncHandshakeManager.hasCompletion(usedTransactionId)) {
                                Log.d("DataLayerSync", "Completion already received before retry for transaction: $usedTransactionId")
                                return finishSuccessfulWorkoutHistorySend(
                                    dataClient = dataClient,
                                    context = context,
                                    transactionId = usedTransactionId,
                                    chunks = chunks,
                                    chunkPrefix = chunkPrefix
                                )
                            }
                            
                            Log.d(
                                "DataLayerSync",
                                "Attempting retry ${retryAttempt + 1} for missing chunks: $missingIndices " +
                                    "(retryGeneration=$retryGeneration)"
                            )
                            Log.d(
                                "WorkoutSync",
                                "SYNC_TRACE event=missing_chunks side=wear direction=retry " +
                                    "tx=$usedTransactionId missing=$missingIndices retryGeneration=$retryGeneration"
                            )
                            try {
                                // Register new waiters for the retry attempt
                                // registerCompletionWaiter now handles race conditions atomically
                                currentCompletionWaiter = SyncHandshakeManager.registerCompletionWaiter(usedTransactionId)
                                currentErrorWaiter = SyncHandshakeManager.registerErrorWaiter(usedTransactionId)
                                
                                // Check immediately after registration if completion was already received
                                // This handles the case where completion arrives between error and retry registration
                                if (currentCompletionWaiter.isCompleted) {
                                    Log.d("DataLayerSync", "Completion already received when registering retry waiter for transaction: $usedTransactionId")
                                    return finishSuccessfulWorkoutHistorySend(
                                        dataClient = dataClient,
                                        context = context,
                                        transactionId = usedTransactionId,
                                        chunks = chunks,
                                        chunkPrefix = chunkPrefix
                                    )
                                }
                                
                                retryMissingChunks(
                                    dataClient = dataClient,
                                    transactionId = usedTransactionId,
                                    missingIndices = missingIndices,
                                    chunks = chunks,
                                    retryGeneration = retryGeneration,
                                    chunkPrefix = chunkPrefix
                                )
                                retryAttempt++
                                // Exponential backoff with jitter: 500ms, 1000ms, 2000ms, 4000ms, 8000ms
                                val baseDelay = 500L * (1 shl (retryAttempt - 1))
                                val jitter = (0..200).random().toLong()
                                delay(baseDelay + jitter)
                                Log.d("DataLayerSync", "Retry delay: ${baseDelay + jitter}ms for attempt $retryAttempt")
                                
                                // Check again before continuing loop (completion might have arrived during retry)
                                if (currentCompletionWaiter.isCompleted) {
                                    Log.d("DataLayerSync", "Completion received during retry for transaction: $usedTransactionId")
                                    return finishSuccessfulWorkoutHistorySend(
                                        dataClient = dataClient,
                                        context = context,
                                        transactionId = usedTransactionId,
                                        chunks = chunks,
                                        chunkPrefix = chunkPrefix
                                    )
                                }
                                
                                continue
                            } catch (retryException: Exception) {
                                Log.e("DataLayerSync", "Retry failed: ${retryException.message}", retryException)
                                SyncHandshakeManager.cleanup(usedTransactionId)
                                return Pair(false, usedTransactionId)
                            }
                        }
                    }
                    
                    // Not a retryable error or max retries reached
                    SyncHandshakeManager.cleanup(usedTransactionId)
                    Log.e("DataLayerSync", "Sync failed for workout history transaction: $usedTransactionId after $retryAttempt retry attempts: $errorMessage")
                    return Pair(false, usedTransactionId)
                }
            }
        }
        
        // Should not reach here, but handle it anyway
        SyncHandshakeManager.cleanup(usedTransactionId)
        return Pair(false, usedTransactionId)
    } catch (cancellationException: CancellationException) {
        SyncHandshakeManager.cleanup(usedTransactionId)
        cancellationException.printStackTrace()
        return Pair(false, usedTransactionId)
    } catch(exception: Exception) {
        SyncHandshakeManager.cleanup(usedTransactionId)
        Log.e("DataLayerSync", "Error sending workout history store", exception)
        exception.printStackTrace()
        return Pair(false, usedTransactionId)
    } finally {
        cleanupWorkoutHistoryTransactionDataItems(dataClient, usedTransactionId)
    }
}

internal suspend fun cleanupAbandonedWorkoutHistoryPayloadDataItems(dataClient: DataClient) {
    listOf(
        DataLayerPaths.WORKOUT_HISTORY_START_PREFIX,
        DataLayerPaths.WORKOUT_HISTORY_RECONCILE_START_PREFIX,
        DataLayerPaths.WORKOUT_HISTORY_RECONCILE_CHUNK_PREFIX,
        DataLayerPaths.WORKOUT_HISTORY_CHUNK_PREFIX
    ).forEach { pathPrefix ->
        try {
            val uri = Uri.Builder()
                .scheme("wear")
                .path(pathPrefix)
                .build()
            val deletedCount = Tasks.await(
                dataClient.deleteDataItems(uri, DataClient.FILTER_PREFIX)
            )
            if (deletedCount > 0) {
                Log.d(
                    "DataLayerSync",
                    "Removed $deletedCount abandoned workout-history DataItem(s) for prefix=$pathPrefix"
                )
            }
        } catch (exception: Exception) {
            Log.w(
                "DataLayerSync",
                "Failed to remove abandoned workout-history DataItems for prefix=$pathPrefix: ${exception.message}"
            )
        }
    }
}

private suspend fun cleanupWorkoutHistoryTransactionDataItems(
    dataClient: DataClient,
    transactionId: String
) {
    val transactionPaths = listOf(
        DataLayerPaths.buildPath(DataLayerPaths.SYNC_REQUEST_PREFIX, transactionId),
        DataLayerPaths.buildPath(DataLayerPaths.WORKOUT_HISTORY_START_PREFIX, transactionId),
        DataLayerPaths.buildPath(DataLayerPaths.WORKOUT_HISTORY_RECONCILE_START_PREFIX, transactionId),
        DataLayerPaths.buildPath(DataLayerPaths.WORKOUT_HISTORY_RECONCILE_CHUNK_PREFIX, transactionId),
        DataLayerPaths.buildPath(DataLayerPaths.WORKOUT_HISTORY_CHUNK_PREFIX, transactionId)
    )

    transactionPaths.forEach { path ->
        try {
            val uri = Uri.Builder()
                .scheme("wear")
                .path(path)
                .build()
            val deletedCount = Tasks.await(
                dataClient.deleteDataItems(uri, DataClient.FILTER_PREFIX)
            )
            Log.d(
                "DataLayerSync",
                "Cleaned up $deletedCount DataItem(s) for path=$path transaction=$transactionId"
            )
        } catch (exception: Exception) {
            Log.w(
                "DataLayerSync",
                "Failed to clean up DataItems for path=$path transaction=$transactionId: ${exception.message}"
            )
        }
    }
}

fun sendErrorLogsToMobile(
    context: android.content.Context,
    dataClient: DataClient,
    errorLogs: List<ErrorLog>
): Boolean {
    try {
        if (errorLogs.isEmpty()) {
            return true // No logs to send, consider it successful
        }
        Log.d("DataLayerSync", "Sending ${errorLogs.size} error logs to mobile")
        val gson = GsonBuilder()
            .registerTypeAdapter(LocalDateTime::class.java, WearLocalDateTimeAdapter())
            .create()
        val jsonString = gson.toJson(errorLogs)
        val compressedData = compressString(jsonString)
        val request = PutDataMapRequest.create("/errorLogsSync").apply {
            dataMap.putByteArray("compressedJson", compressedData)
            dataMap.putString("timestamp", System.currentTimeMillis().toString())
            // Diagnostics belong to the profile that produced them.
            dataMap.putString(PROFILE_ID_KEY, Profiles.activeProfileId(context))
        }.asPutDataRequest().setUrgent()

        dataClient.putDataItem(request)
        return true
    } catch (exception: Exception) {
        exception.printStackTrace()
        return false
    }
}

@OptIn(ExperimentalHorologistApi::class)
suspend fun openSettingsOnPhoneApp(context: Context, dataClient: DataClient, phoneNode: Node, appHelper: WearDataLayerAppHelper) : Boolean {
    try {
        val result = appHelper.startRemoteOwnApp(phoneNode.id)
        val pageRequestSucceeded = sendOpenPageRequestToPhone(dataClient, "settings")

        if (
            result != AppHelperResultCode.APP_HELPER_RESULT_SUCCESS &&
            !pageRequestSucceeded
        ) {
            withContext(Dispatchers.Main) {
                Toast.makeText(
                    context,
                    context.getString(R.string.wear_open_phone_app_failed),
                    Toast.LENGTH_SHORT,
                ).show()
            }
            return false
        }

        return true

    } catch (cancellationException: CancellationException) {
        cancellationException.printStackTrace()
        return false
    } catch (exception: Exception) {
        exception.printStackTrace()
        return false
    }
}

private suspend fun sendOpenPageRequestToPhone(
    dataClient: DataClient,
    page: String
): Boolean = withContext(Dispatchers.IO) {
    try {
        val request = PutDataMapRequest.create("/openPagePath").apply {
            dataMap.putString("page", page)
            dataMap.putString("timestamp", System.currentTimeMillis().toString())
        }.asPutDataRequest().setUrgent()

        Tasks.await(dataClient.putDataItem(request))
        true
    } catch (exception: Exception) {
        Log.w("DataLayerSync", "Failed to enqueue phone page request for $page", exception)
        false
    }
}

data class LongPressRepeatSpeedStage(
    val holdTimeMillis: Long,
    val intervalMillis: Long,
)

private val DefaultLongPressRepeatSpeedStages = listOf(
    LongPressRepeatSpeedStage(holdTimeMillis = 0L, intervalMillis = 150L),
    LongPressRepeatSpeedStage(holdTimeMillis = 1_500L, intervalMillis = 100L),
    LongPressRepeatSpeedStage(holdTimeMillis = 3_000L, intervalMillis = 60L),
)

private fun resolveLongPressRepeatInterval(
    elapsedHoldMillis: Long,
    speedStages: List<LongPressRepeatSpeedStage>,
    fallbackIntervalMillis: Long,
): Long {
    return speedStages
        .lastOrNull { elapsedHoldMillis >= it.holdTimeMillis }
        ?.intervalMillis
        ?: fallbackIntervalMillis
}

@SuppressLint("SuspiciousModifierThen")
@OptIn(ExperimentalComposeUiApi::class)
fun Modifier.repeatActionOnLongPressOrTap(
    thresholdMillis: Long = 5000L,
    intervalMillis: Long = 1000L,
    speedStages: List<LongPressRepeatSpeedStage> = DefaultLongPressRepeatSpeedStages,
    enabled: Boolean = true,
    onPressedChange: (Boolean) -> Unit = {},
    onAction: (elapsedHoldMillis: Long) -> Unit,
    onTap: () -> Unit
): Modifier = this.then(
    pointerInput(enabled) {
        coroutineScope {
            var repeatedActionHappening = false
            detectTapGestures(
                onPress = { _ ->
                    if (!enabled) return@detectTapGestures
                    onPressedChange(true)
                    val job = launch {
                        delay(thresholdMillis)
                        val repeatStartMillis = System.currentTimeMillis()
                        do {
                            if (!enabled) break
                            repeatedActionHappening = true
                            val elapsedHoldMillis = System.currentTimeMillis() - repeatStartMillis
                            onAction(elapsedHoldMillis)
                            delay(
                                resolveLongPressRepeatInterval(
                                    elapsedHoldMillis = elapsedHoldMillis,
                                    speedStages = speedStages,
                                    fallbackIntervalMillis = intervalMillis,
                                )
                            )
                        } while (isActive)
                    }
                    try {
                        tryAwaitRelease()
                    } finally {
                        job.cancel()
                        repeatedActionHappening = false
                        onPressedChange(false)
                    }
                },
                onTap = {
                    if(enabled && !repeatedActionHappening) onTap()
                }
            )
        }
    }
)

@SuppressLint("SuspiciousModifierThen")
@OptIn(ExperimentalComposeUiApi::class)
fun Modifier.repeatActionOnLongPress(
    thresholdMillis: Long = 5000L,
    intervalMillis: Long = 1000L,
    speedStages: List<LongPressRepeatSpeedStage> = DefaultLongPressRepeatSpeedStages,
    onPressStart: () -> Unit,
    onBeforeLongPressRepeat: () -> Unit,
    onLongPressRepeat: () -> Unit,
    onRelease: () -> Unit
): Modifier = this.then(
    pointerInput(Unit) {
        coroutineScope {
            detectTapGestures(
                onPress = { _ ->
                    onPressStart()
                    val job = launch {
                        delay(thresholdMillis)
                        onBeforeLongPressRepeat()
                        val repeatStartMillis = System.currentTimeMillis()
                        do {
                            val elapsedHoldMillis = System.currentTimeMillis() - repeatStartMillis
                            delay(
                                resolveLongPressRepeatInterval(
                                    elapsedHoldMillis = elapsedHoldMillis,
                                    speedStages = speedStages,
                                    fallbackIntervalMillis = intervalMillis,
                                )
                            )
                            onLongPressRepeat()
                        } while (isActive)
                    }

                    tryAwaitRelease()
                    job.cancel()
                    onRelease()
                }
            )
        }
    }
)

fun combineChunks(chunks: List<ByteArray>): ByteArray {
    val totalLength = chunks.sumOf { it.size }
    val combinedArray = ByteArray(totalLength)

    var currentPosition = 0
    for (chunk in chunks) {
        chunk.copyInto(combinedArray, currentPosition)
        currentPosition += chunk.size
    }

    return combinedArray
}

/**
 * Retries sending specific missing chunks
 */
private suspend fun retryMissingChunks(
    dataClient: DataClient,
    transactionId: String,
    missingIndices: List<Int>,
    chunks: List<ByteArray>,
    retryGeneration: Int,
    chunkPrefix: String
) {
    if (missingIndices.isEmpty()) {
        Log.w("DataLayerSync", "retryMissingChunks called with empty missing indices list")
        return
    }

    Log.d(
        "DataLayerSync",
        "Retrying ${missingIndices.size} missing chunks for transaction: $transactionId, " +
            "indices: $missingIndices, retryGeneration=$retryGeneration"
    )
    Log.d(
        "WorkoutSync",
        "SYNC_TRACE event=missing_chunks side=wear direction=retry tx=$transactionId " +
            "missing=$missingIndices retryGeneration=$retryGeneration"
    )

    // Send missing chunks one by one
    missingIndices.forEachIndexed { retryIndex, chunkIndex ->
        if (chunkIndex < 0 || chunkIndex >= chunks.size) {
            Log.e("DataLayerSync", "Invalid chunk index in retry: $chunkIndex (total chunks: ${chunks.size})")
            return@forEachIndexed
        }

        val chunk = chunks[chunkIndex]
        val isLastRetryChunk = retryIndex == missingIndices.size - 1

        val chunkPath = DataLayerPaths.buildPath(
            chunkPrefix,
            transactionId,
            chunkIndex
        )
        val request = PutDataMapRequest.create(chunkPath).apply {
            dataMap.putByteArray("chunk", chunk)
            dataMap.putInt("chunkIndex", chunkIndex)
            dataMap.putBoolean("isRetry", true)
            dataMap.putInt("retryGeneration", retryGeneration)
            if (isLastRetryChunk) {
                dataMap.putBoolean("isLastRetryChunk", true)
            }
            dataMap.putString("timestamp", System.currentTimeMillis().toString())
            dataMap.putString("transactionId", transactionId)
        }.asPutDataRequest().setUrgent()

        Log.d(
            "WorkoutSync",
            "SYNC_TRACE event=chunk side=wear direction=send tx=$transactionId index=$chunkIndex " +
                "isLast=$isLastRetryChunk isRetry=true retryGeneration=$retryGeneration"
        )
        Tasks.await(dataClient.putDataItem(request))

        if (!isLastRetryChunk) {
            delay(500)
        }
    }

    // Small delay after last retry chunk
    delay(100)
    Log.d("DataLayerSync", "Finished sending retry chunks for transaction: $transactionId")
}

private suspend fun finishSuccessfulWorkoutHistorySend(
    dataClient: DataClient,
    context: android.content.Context?,
    transactionId: String,
    chunks: List<ByteArray>,
    chunkPrefix: String
): Pair<Boolean, String> {
    sendLateStaleRetryAfterCompletionIfConfigured(
        dataClient = dataClient,
        context = context,
        transactionId = transactionId,
        chunks = chunks,
        chunkPrefix = chunkPrefix
    )
    SyncHandshakeManager.cleanup(transactionId)
    return Pair(true, transactionId)
}

private suspend fun sendLateStaleRetryAfterCompletionIfConfigured(
    dataClient: DataClient,
    context: android.content.Context?,
    transactionId: String,
    chunks: List<ByteArray>,
    chunkPrefix: String
) {
    val targetChunkIndex = WorkoutHistorySyncFaultInjection.consumeLateStaleRetryAfterCompletionSpec(
        context = context,
        chunksCount = chunks.size
    ) ?: return
    val chunk = chunks.getOrNull(targetChunkIndex) ?: return
    val retryGeneration = 1

    delay(1_000)
    val chunkPath = DataLayerPaths.buildPath(
        chunkPrefix,
        transactionId,
        targetChunkIndex
    )
    val request = PutDataMapRequest.create(chunkPath).apply {
        dataMap.putByteArray("chunk", chunk)
        dataMap.putInt("chunkIndex", targetChunkIndex)
        dataMap.putBoolean("isRetry", true)
        dataMap.putBoolean("isLastRetryChunk", true)
        dataMap.putInt("retryGeneration", retryGeneration)
        dataMap.putString("timestamp", System.currentTimeMillis().toString())
        dataMap.putString("transactionId", transactionId)
    }.asPutDataRequest().setUrgent()

    Log.w(
        "WorkoutSync",
        "E2E fault injection: sending late stale retry chunk after completion " +
            "tx=$transactionId index=$targetChunkIndex retryGeneration=$retryGeneration"
    )
    Tasks.await(dataClient.putDataItem(request))
    delay(500)
}

fun calculateIntensity(weight: Float, oneRepMax: Float): Float {
    return weight / oneRepMax
}

fun calculateOneRepMax(weight: Double, reps: Int): Double =
    weight * reps.toDouble().pow(0.10)

fun calculateVolume(weight: Double, reps: Int): Double {
    if(weight == 0.0) return reps.toDouble()
    return weight * reps
}

fun getContrastRatio(color1: Color, color2: Color): Double {
    val luminance1 = color1.luminance()
    val luminance2 = color2.luminance()

    return (max(luminance1, luminance2) + 0.05) / (min(luminance1, luminance2) + 0.05)
}

fun Modifier.circleMask(radiusOffset: Dp = 0.dp, fadeWidth: Dp = 0.dp): Modifier = this
    .graphicsLayer {
        // DstIn must blend against this node's own pixels only, never the ring drawn beneath.
        if (fadeWidth > 0.dp) compositingStrategy = CompositingStrategy.Offscreen
    }
    .drawWithContent {
        val radius = (size.width * 0.5f) - radiusOffset.toPx()
        if (radius <= 0f) return@drawWithContent
        val center = Offset(size.width / 2, size.height / 2)
        val path = androidx.compose.ui.graphics.Path().apply {
            addOval(Rect(center.x - radius, center.y - radius, center.x + radius, center.y + radius))
        }

        // Clip the path and draw the content
        clipPath(path) {
            this@drawWithContent.drawContent()
        }

        if (fadeWidth > 0.dp) {
            // Radial alpha ramp: opaque core, fading out across the band, zero at the edge.
            val fadePx = fadeWidth.toPx().coerceAtMost(radius)
            val brush = Brush.radialGradient(
                colorStops = arrayOf(
                    ((radius - fadePx) / radius) to Color.Black,
                    1f to Color.Transparent,
                ),
                center = center,
                radius = radius,
            )
            drawCircle(brush = brush, center = center, radius = radius, blendMode = BlendMode.DstIn)
            // The oval is radiusOffset larger than the node's half-height, so the radial
            // band never reaches the padded top/bottom edges; ramp those separately.
            val verticalFade = fadeWidth.toPx().coerceAtMost(size.height / 2f)
            if (verticalFade > 0f) {
                val t = verticalFade / size.height
                drawRect(
                    brush = Brush.verticalGradient(
                        0f to Color.Transparent,
                        t to Color.Black,
                        1f - t to Color.Black,
                        1f to Color.Transparent,
                    ),
                    blendMode = BlendMode.DstIn,
                )
            }
        }
    }

@SuppressLint("DefaultLocale")
fun formatNumber(value: Double, unit: String? = null): String = (when {
    value >= 1_000_000 -> String.format("%.1fM", value / 1_000_000f)
    value >= 1_000 -> String.format("%.1fk", value / 1_000f)
    else -> String.format("%.1f", value)
}.replace(",", ".").replace(".0", "") + (unit?.let { " $it" } ?: "")).trim()

fun Double.round(decimals: Int): Double {
    var multiplier = 1.0
    repeat(decimals) { multiplier *= 10 }
    return kotlin.math.round(this * multiplier) / multiplier
}

fun Float.round(decimals: Int): Float {
    var multiplier = 1.0f
    repeat(decimals) { multiplier *= 10 }
    return kotlin.math.round(this * multiplier) / multiplier
}

fun Double.truncate(decimals: Int): Double {
    var multiplier = 1.0
    repeat(decimals) { multiplier *= 10 }
    return kotlin.math.truncate(this * multiplier) / multiplier
}

fun Float.truncate(decimals: Int): Float {
    var multiplier = 1.0f
    repeat(decimals) { multiplier *= 10 }
    return kotlin.math.truncate((this * multiplier).toDouble()).toFloat() / multiplier
}

fun getValueInRange(startAngle: Float, endAngle: Float, percentage: Float): Float {
    return startAngle + (endAngle - startAngle) * percentage
}



fun FormatWeightForSetScreen(equipment: WeightLoadedEquipment, weight: Double): String {
    if(weight <= 0) return "-"

    fun formatWeight(weight:Double): String {
        if (weight % 1.0 == 0.0) {
            return weight.toInt().toString()
        }

        return "%.2f".format(weight).replace(",", ".")
    }

    return when (equipment) {
        is Barbell -> {
            val sideWeight = (weight - equipment.barWeight) / 2
            if(sideWeight == 0.0) return "Empty"


            "${formatWeight(weight)} kg ($sideWeight kg/side)"

            "${formatWeight(sideWeight)} kg/side (Tot: ${formatWeight(weight)} kg)".replace(",", ".")
        }
        is Dumbbells -> {
            val dumbbellWeight = weight / 2
            "${formatWeight(dumbbellWeight)} kg/dumbbell (Tot: ${formatWeight(weight)} kg)".replace(",", ".")
        }
        is Dumbbell ->
            "${formatWeight(weight)} kg"
        is PlateLoadedCable -> "${formatWeight(weight)} kg".replace(",", ".")
        is Machine -> "${formatWeight(weight)} kg".replace(",", ".")
        is WeightVest -> "${formatWeight(weight)} kg".replace(",", ".")
        else -> "$weight kg".replace(",", ".")
    }
}

fun Modifier.scrim(visible: Boolean, color: Color) = this.then(
    if (!visible) Modifier
    else Modifier
        .drawWithContent {
            drawContent()
            drawRect(color) // overlay on top
        }
        .pointerInput(Unit) { // swallow all pointer events while visible
            awaitPointerEventScope {
                while (true) {
                    val event = awaitPointerEvent()
                    event.changes.forEach { it.consume() }
                }
            }
        }
)
