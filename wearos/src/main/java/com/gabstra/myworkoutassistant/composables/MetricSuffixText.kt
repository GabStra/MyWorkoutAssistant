package com.gabstra.myworkoutassistant.composables

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.unit.em

/** Keep units visually secondary and closer to their value without permitting a line break. */
internal fun styledMetricSuffixes(text: String, color: Color, vararg suffixes: String): AnnotatedString {
    var compactText = text
    suffixes.filter { it.isNotEmpty() }.forEach { suffix -> compactText = compactText.replace(" $suffix", "\u202f$suffix") }
    return buildAnnotatedString {
        append(compactText)
        suffixes.filter { it.isNotEmpty() }.forEach { suffix ->
            var start = compactText.indexOf(suffix)
            while (start >= 0) {
                addStyle(SpanStyle(fontSize = 0.75.em, color = color), start, start + suffix.length)
                start = compactText.indexOf(suffix, start + suffix.length)
            }
        }
    }
}
