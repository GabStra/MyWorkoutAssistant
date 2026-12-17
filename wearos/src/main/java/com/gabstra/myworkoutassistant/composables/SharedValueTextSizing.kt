package com.gabstra.myworkoutassistant.composables

import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextMeasurer
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.sp
import kotlin.math.max

internal data class SharedValueTextLayout(
    val fontSize: TextUnit,
    val columnWidths: List<Dp>,
)

/**
 * Sizes sibling single-line values as one unit so they keep the same numeral height.
 *
 * Each `ScalableFadingText` scales independently against its own column width. Measuring
 * the values together lets both columns share the largest font size that still fits the
 * row, instead of shrinking only the longer value. Header widths are used as a floor so
 * short values do not force their labels to wrap.
 */
internal fun measureSharedValueTextLayout(
    measurer: TextMeasurer,
    texts: List<AnnotatedString>,
    minimumColumnWidthsPx: List<Float>,
    maxWidthPx: Float,
    spacingPx: Float,
    baseStyle: TextStyle,
    minTextSize: TextUnit,
    density: Density,
): SharedValueTextLayout {
    val baseFontSize = baseStyle.fontSize
    if (texts.isEmpty()) {
        return SharedValueTextLayout(baseFontSize, emptyList())
    }

    val totalSpacingPx = spacingPx * (texts.size - 1).coerceAtLeast(0)
    val availablePx = (maxWidthPx - totalSpacingPx).coerceAtLeast(0f)
    val minimumWidthsPx = if (minimumColumnWidthsPx.sum() > availablePx && availablePx > 0f) {
        val scale = availablePx / minimumColumnWidthsPx.sum()
        minimumColumnWidthsPx.map { it * scale }
    } else {
        minimumColumnWidthsPx
    }

    fun widthsAt(fontSize: TextUnit): List<Float> =
        texts.mapIndexed { index, text ->
            val textWidthPx = measurer.measure(
                text = text,
                style = baseStyle.copy(fontSize = fontSize),
                maxLines = 1,
                softWrap = false,
            ).size.width.toFloat()
            max(minimumWidthsPx.getOrElse(index) { 0f }, textWidthPx)
        }

    fun fits(widths: List<Float>): Boolean = widths.sum() <= availablePx

    var chosenFontSize = baseFontSize
    var chosenWidths = widthsAt(chosenFontSize)
    if (availablePx > 0f && !fits(chosenWidths) && baseFontSize.value > minTextSize.value) {
        var low = minTextSize.value
        var high = baseFontSize.value
        repeat(12) {
            val mid = (low + high) / 2f
            if (fits(widthsAt(mid.sp))) {
                low = mid
            } else {
                high = mid
            }
        }
        chosenFontSize = low.sp
        chosenWidths = widthsAt(chosenFontSize)
    }

    return SharedValueTextLayout(
        fontSize = chosenFontSize,
        columnWidths = chosenWidths.map { with(density) { it.toDp() } },
    )
}
