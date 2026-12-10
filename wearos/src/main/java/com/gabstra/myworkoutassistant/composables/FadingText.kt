package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.wrapContentHeight

import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalInspectionMode
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.wear.compose.material3.LocalTextStyle
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text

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
        val containerWidthPx = with(density) { maxWidth.toPx() }

        // Measure the current text during composition. Using the previous layout callback would
        // draw one frame with the old title's overflow state after a title change (fade/marquee
        // or tight-numeric layout on or off), which is the visible header flicker.
        val hasOverflow = remember(text, style, containerWidthPx, density, layoutDirection) {
            if (containerWidthPx <= 0f) {
                false
            } else {
                val layout = textMeasurer.measure(
                    text = text,
                    style = style,
                    overflow = TextOverflow.Clip,
                    softWrap = false,
                    maxLines = 1,
                    layoutDirection = layoutDirection,
                    density = density,
                )
                layout.hasVisualOverflow || layout.size.width.toFloat() > containerWidthPx
            }
        }

        // Numeric styles that fit get the same ink-tight box as TightNumericText; the marquee
        // keeps its clipping box because it animates inside a fixed viewport.
        val tightNumeric = !isInspectionMode && !hasOverflow && style.isTightNumericStyle()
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

        val textModifier = if (hasOverflow) {
            Modifier
                .fillMaxWidth()
                .trackableMarquee(
                    state = marqueeState,
                    iterations = Int.MAX_VALUE,
                    // fades are drawn inside the marquee node (updates every frame)
                    edgeFadeWidth = fadeWidth,
                    edgeFadeColor = fadeColor,
                    animationsEnabled = !isInspectionMode,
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
                maxLines = 1,
                overflow = TextOverflow.Clip,
                softWrap = false
            )
        }
    }
}
