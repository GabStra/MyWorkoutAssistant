package com.gabstra.myworkoutassistant.shared

import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.text.TextMeasurer
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.unit.Constraints

// Also covers the zero-width break and nonbreaking space in grouped plate labels.
// A bare dot in a name, decimal, measurement or leading list bullet is not a divider.
private val divider = Regex("""[ \t]+\u200B?[·•][ \t\u00A0]+""")

/** Preserve spans and explicit breaks. A divider joins groups only when they fit on one row. */
fun TextMeasurer.fitSeparatedLabel(
    source: AnnotatedString,
    style: TextStyle,
    width: Int,
): AnnotatedString {
    if (width <= 0 || width == Constraints.Infinity || !divider.containsMatchIn(source)) return source
    val bounds = Constraints(maxWidth = width)
    fun fits(start: Int, end: Int) = !measure(
        source.subSequence(start, end), style, maxLines = 1, constraints = bounds,
    ).hasVisualOverflow

    val breaks = mutableListOf<IntRange>()
    var lineStart = 0
    while (lineStart < source.length) {
        val end = source.text.indexOf('\n', lineStart).let { if (it == -1) source.length else it }
        val separators = divider.findAll(source, lineStart).takeWhile { it.range.first < end }.toList()
        if (separators.isNotEmpty() && !fits(lineStart, end)) {
            var rowStart = lineStart
            separators.forEachIndexed { index, match ->
                val groupEnd = separators.getOrNull(index + 1)?.range?.first ?: end
                if (!fits(rowStart, groupEnd)) {
                    breaks += match.range
                    rowStart = match.range.last + 1
                }
            }
        }
        lineStart = end + 1
    }
    if (breaks.isEmpty()) return source
    return buildAnnotatedString {
        var start = 0
        for (range in breaks) {
            append(source, start, range.first)
            append('\n')
            start = range.last + 1
        }
        append(source, start, source.length)
    }
}

fun TextMeasurer.fitSeparatedLabel(text: String, style: TextStyle, width: Int): String =
    fitSeparatedLabel(AnnotatedString(text), style, width).text

/** Use Text's resolved style and inner width, including padding, weight and font scaling.
 * Always reflow the original, not the previously wrapped value, when constraints change. */
class SeparatedLabel internal constructor(
    private val source: AnnotatedString,
    private val measurer: TextMeasurer,
) {
    var text by mutableStateOf(source)
        private set

    fun onLayout(result: TextLayoutResult) {
        val input = result.layoutInput
        if (input.maxLines == 1 || !input.softWrap) return
        text = measurer.fitSeparatedLabel(source, input.style, input.constraints.maxWidth)
    }
}

@Composable
fun rememberSeparatedLabel(source: AnnotatedString, measurer: TextMeasurer): SeparatedLabel {
    return remember(source, measurer) { SeparatedLabel(source, measurer) }
}
