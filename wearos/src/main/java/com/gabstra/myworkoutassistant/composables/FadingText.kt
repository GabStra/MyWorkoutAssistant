package com.gabstra.myworkoutassistant.composables

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.tween
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.wrapContentHeight

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.draw.drawWithCache
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalInspectionMode
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.wear.compose.material3.LocalTextStyle
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text
import kotlinx.coroutines.delay

@Composable
fun FadingText(
    text: String,
    modifier: Modifier = Modifier,
    style: TextStyle = LocalTextStyle.current,
    color: Color = MaterialTheme.colorScheme.onBackground,
    fadeWidth: Dp = DefaultMarqueeFadeWidth,
    textAlign: TextAlign? = null,
    onClick: (() -> Unit)? = null,
    fadeColor: Color = MaterialTheme.colorScheme.background,
    maxLines: Int = 1,
) {
    FadingText(
        text = AnnotatedString(text),
        modifier = modifier,
        style = style,
        color = color,
        fadeWidth = fadeWidth,
        textAlign = textAlign,
        onClick = onClick,
        fadeColor = fadeColor,
        maxLines = maxLines,
    )
}

@Composable
fun FadingText(
    text: AnnotatedString,
    modifier: Modifier = Modifier,
    style: TextStyle = LocalTextStyle.current,
    color: Color = MaterialTheme.colorScheme.onBackground,
    fadeWidth: Dp = DefaultMarqueeFadeWidth,
    textAlign: TextAlign? = null,
    onClick: (() -> Unit)? = null,
    fadeColor: Color = MaterialTheme.colorScheme.background,
    maxLines: Int = 1,
) {
    val isInspectionMode = LocalInspectionMode.current
    val density = LocalDensity.current
    val layoutDirection = LocalLayoutDirection.current
    val textMeasurer = rememberTextMeasurer()

    val marqueeState = rememberTrackableMarqueeState()

    // Fitting text wraps to its content, so the inner Box cannot center itself inside a
    // full-width container. Align the wrapped Box within the container as well.
    val containerAlignment = when (textAlign) {
        TextAlign.Start, TextAlign.Left -> Alignment.TopStart
        TextAlign.End, TextAlign.Right -> Alignment.TopEnd
        else -> Alignment.TopCenter
    }

    BoxWithConstraints(
        modifier = modifier.then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier),
        contentAlignment = containerAlignment,
    ) {
        val containerWidthPx = constraints.maxWidth

        // Measure the current text during composition. Using the previous layout callback would
        // draw one frame with the old title's overflow state after a title change (fade/marquee
        // or tight-numeric layout on or off), which is the visible header flicker.
        val layout = remember(text, style, containerWidthPx, density, layoutDirection, maxLines, textMeasurer) {
            textMeasurer.measure(
                text = text,
                style = style,
                softWrap = maxLines > 1,
                maxLines = if (maxLines > 1) Int.MAX_VALUE else 1,
                constraints = if (maxLines > 1) Constraints(maxWidth = containerWidthPx) else Constraints(),
                layoutDirection = layoutDirection,
                density = density,
            )
        }
        val verticalOverflow = maxLines > 1 && layout.lineCount > maxLines
        val hasOverflow = maxLines == 1 && containerWidthPx > 0 && layout.size.width > containerWidthPx

        // Numeric styles that fit get the same ink-tight box as TightNumericText; the marquee
        // keeps its clipping box because it animates inside a fixed viewport.
        val tightNumeric = maxLines == 1 && !isInspectionMode && !hasOverflow && style.isTightNumericStyle()
        val tightHeight = if (tightNumeric) {
            with(density) { (style.fontSize * NumericLineHeightScale).toDp() }
        } else {
            0.dp
        }

        // Wrap content by default so Weight(1f, fill = false) parents can shrink to their text;
        // callers that need full width pass Modifier.fillMaxWidth() themselves.
        val boxModifier = Modifier
            .then(if (tightNumeric) Modifier.height(tightHeight) else Modifier.clipToBounds())
            .then(
                // Offscreen compositing is only needed while the marquee is scrolling (fading edges).
                if (hasOverflow) {
                    Modifier.graphicsLayer(compositingStrategy = CompositingStrategy.Offscreen)
                } else {
                    Modifier
                }
            )

        val textModifier = if (verticalOverflow) {
            verticalMarquee(layout, maxLines, fadeWidth, fadeColor)
        } else if (hasOverflow) {
            Modifier
                .fillMaxWidth()
                .trackableMarquee(
                    state = marqueeState,
                    iterations = Int.MAX_VALUE,
                    // fades are drawn inside the marquee node (updates every frame)
                    edgeFadeWidth = fadeWidth,
                    edgeFadeColor = fadeColor,
                )
        } else if (tightNumeric) {
            // Unbounded measurement so the clamped box trims layout space without clipping glyphs.
            Modifier.wrapContentHeight(unbounded = true)
        } else {
            // Fitting text wraps to its content; the marquee branch above still fills the
            // available width so the scroll viewport is stable.
            Modifier
        }

        // Fitting text wraps to its content, so textAlign cannot place it: the Box alignment must.
        val contentAlignment = when (textAlign) {
            TextAlign.Start, TextAlign.Left -> Alignment.CenterStart
            TextAlign.End, TextAlign.Right -> Alignment.CenterEnd
            else -> Alignment.Center
        }

        Box(modifier = boxModifier, contentAlignment = contentAlignment) {
            Text(
                text = text,
                style = style,
                color = color,
                modifier = textModifier,
                textAlign = textAlign,
                maxLines = if (verticalOverflow) Int.MAX_VALUE else maxLines,
                overflow = TextOverflow.Clip,
                softWrap = maxLines > 1
            )
        }
    }
}

@Composable
private fun verticalMarquee(
    layout: TextLayoutResult,
    maxLines: Int,
    fadeWidth: Dp,
    fadeColor: Color,
): Modifier {
    val density = LocalDensity.current
    // Keep the entire name in one paragraph. Move its viewport by whole lines,
    // never changing the wrap width or fading a stationary line.
    val last = layout.lineCount - maxLines
    val animate = decorativeAnimationsEnabled
    val offset = remember(layout, maxLines, animate) { Animatable(0f) }
    val viewport = layout.getLineBottom(maxLines - 1)
    if (animate) {
        LaunchedEffect(offset) {
            var line = 0
            var direction = 1
            while (true) {
                delay(if (line == 0 || line == last) 2000L else 1400L)
                line += direction
                offset.animateTo(layout.getLineTop(line), tween(560))
                if (line == last || line == 0) direction = -direction
            }
        }
    }
    return Modifier
        .fillMaxWidth()
        .height(with(density) { viewport.toDp() })
        .clipToBounds()
        .drawWithCache {
            val fade = fadeWidth.toPx().coerceIn(0f, size.height / 3)
            if (fade == 0f || fadeColor == Color.Unspecified) {
                return@drawWithCache onDrawWithContent { drawContent() }
            }
            val clear = fadeColor.copy(alpha = 0f)
            val edges = Brush.verticalGradient(
                0f to fadeColor,
                fade / size.height to clear,
                1f - fade / size.height to clear,
                1f to fadeColor,
            )
            onDrawWithContent {
                drawContent()
                val y = offset.value
                val line = layout.getLineForVerticalPosition(y)
                val distance = minOf(y - layout.getLineTop(line), layout.getLineBottom(line) - y)
                drawRect(edges, alpha = (distance / fade).coerceIn(0f, 1f))
            }
        }
        .wrapContentHeight(Alignment.Top, unbounded = true)
        .graphicsLayer { translationY = -offset.value }
}
