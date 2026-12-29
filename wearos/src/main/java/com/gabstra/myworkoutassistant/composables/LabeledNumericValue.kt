package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.wear.compose.material3.LocalTextStyle
import androidx.wear.compose.material3.MaterialTheme
import com.gabstra.myworkoutassistant.presentation.theme.workoutSecondaryContent
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.presentation.theme.asNumeral

/**
 * Label and its value with a real gap between them: the label keeps [style], the value
 * renders [style]'s numeral variant (same size, tabular, tight), and [suffix] stays attached to the value on either layout.
 *
 * When the parts do not fit the available width side by side, they stack vertically
 * (label above value) instead of clipping.
 */
@Composable
fun LabeledNumericValue(
    label: String,
    value: String,
    modifier: Modifier = Modifier,
    style: TextStyle = LocalTextStyle.current,
    // Defaults to the label style's numeral variant; pass a style to override.
    valueStyle: TextStyle = style.asNumeral(),
    color: Color = Color.Unspecified,
    gap: Dp = 3.dp,
    suffix: String = "",
) {
    LabeledNumericValue(
        label, if (suffix.isBlank()) AnnotatedString(value) else wearMeasurement(value, suffix.trim()),
        modifier, style, valueStyle, color, gap,
    )
}

@Composable
internal fun LabeledNumericValue(
    label: String,
    value: AnnotatedString,
    modifier: Modifier = Modifier,
    style: TextStyle = LocalTextStyle.current,
    valueStyle: TextStyle = style.asNumeral(),
    color: Color = Color.Unspecified,
    gap: Dp = 3.dp,
) {
    val labelColor = MaterialTheme.colorScheme.workoutSecondaryContent
    val measurer = rememberTextMeasurer()
    val density = LocalDensity.current
    val labelWidth = measurer.measure(AnnotatedString(label), style, maxLines = 1, softWrap = false).size.width
    val valueWidth = measurer.measure(value, valueStyle, maxLines = 1, softWrap = false).size.width
    val requiredWidth = labelWidth + valueWidth + with(density) { gap.toPx() }

    BoxWithConstraints(modifier = modifier) {
        val fitsInRow = constraints.maxWidth == Constraints.Infinity ||
            constraints.maxWidth >= requiredWidth

        if (fitsInRow) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(gap, Alignment.CenterHorizontally),
            ) {
                LabelText(label, style, labelColor)
                ValueText(value, valueStyle, color)
            }
        } else {
            Column(
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(gap / 2),
            ) {
                LabelText(label, style, labelColor)
                ValueText(value, valueStyle, color)
            }
        }
    }
}

@Composable
private fun LabelText(text: String, style: TextStyle, color: Color) {
    Text(text = text, style = style, color = color, maxLines = 1, softWrap = false)
}

@Composable
private fun ValueText(text: AnnotatedString, style: TextStyle, color: Color) {
    Text(text = text, style = style, color = color, maxLines = 1, softWrap = false)
}
