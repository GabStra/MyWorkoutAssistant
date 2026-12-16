package com.gabstra.myworkoutassistant.workout


import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.width
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Constraints
import com.gabstra.myworkoutassistant.shared.fitSeparatedLabel
import kotlinx.coroutines.delay

@Composable
fun LoadingText(
    baseText: String,
    style: TextStyle = MaterialTheme.typography.titleMedium,
    textAlign: TextAlign = TextAlign.Center,
    modifier: Modifier = Modifier,
) {
    val measurer = rememberTextMeasurer()
    val density = LocalDensity.current

    val dotCount = remember { mutableIntStateOf(0) }

    LaunchedEffect(Unit) {
        while (true) {
            delay(500)
            dotCount.intValue = (dotCount.intValue + 1) % 4
        }
    }

    BoxWithConstraints(
        modifier = modifier.fillMaxWidth(),
        // The single-line branch measures itself to its intrinsic width. Without centering the
        // wrapping box it is placed at the start of the full-width column, so the status text
        // sits left of the loader instead of under it.
        contentAlignment = Alignment.Center,
    ) {
        // Keep the original jitter-free single-line layout when the status (plus its widest
        // ellipsis animation state) fits. Long values such as a profile name must wrap inside
        // the available width instead of keeping the measured single-line width, which used to
        // place most of the text outside the screen.
        val singleLineWidthDp = remember(measurer, baseText, style, density) {
            with(density) {
                measurer
                    .measure(text = AnnotatedString("$baseText..."), style = style, maxLines = 1)
                    .size.width
                    .toDp()
            }
        }
        val fitsOnOneLine = singleLineWidthDp <= maxWidth

        if (fitsOnOneLine) {
            Box(Modifier.width(singleLineWidthDp)) {
                Text(
                    text = baseText + ".".repeat(dotCount.intValue),
                    style = style,
                    textAlign = textAlign,
                    maxLines = 1,
                    modifier = Modifier.fillMaxWidth().semantics { contentDescription = baseText },
                )
            }
        } else {
            val widest = measurer.fitSeparatedLabel("$baseText...", style, constraints.maxWidth)
            val reservedLineCount = remember(
                measurer,
                baseText,
                style,
                density,
                constraints.maxWidth,
            ) {
                measurer
                    .measure(
                        text = AnnotatedString(widest),
                        style = style,
                        maxLines = Int.MAX_VALUE,
                        constraints = Constraints(maxWidth = constraints.maxWidth),
                    )
                    .lineCount
                    .coerceAtLeast(1)
            }
            Text(
                text = widest.removeSuffix("...") + ".".repeat(dotCount.intValue),
                style = style,
                textAlign = textAlign,
                maxLines = Int.MAX_VALUE,
                minLines = reservedLineCount,
                softWrap = true,
                modifier = Modifier
                    .fillMaxWidth()
                    .semantics { contentDescription = baseText },
            )
        }
    }
}
