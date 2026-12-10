package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp
import androidx.wear.compose.material3.MaterialTheme
import java.util.UUID

private val WholeWeightFraction = Regex("(?<=\\d)\\.00(?=\\s|$)")

/** Preserve equipment-specific suffixes and keep fixed precision while editing. */
internal fun strengthWeightLabel(formattedWeight: String, isEditing: Boolean): String =
    if (isEditing) formattedWeight else formattedWeight.replace(WholeWeightFraction, "")

/** Use the largest value size that fits the available cue-constrained viewport. */
@Composable
internal fun rememberAdaptiveStrengthLayout(setId: UUID, hasCue: Boolean): Pair<ScrollState, Int> {
    val scroll = rememberScrollState()
    var compactLevel by remember(setId, hasCue) { mutableIntStateOf(0) }
    LaunchedEffect(scroll, setId, hasCue) {
        var previousViewport = 0
        snapshotFlow { scroll.viewportSize to scroll.maxValue }.collect { (viewport, overflow) ->
            if (viewport > 0) {
                if (previousViewport > 0 && viewport > previousViewport && compactLevel > 0) {
                    compactLevel = 0
                } else if (hasCue && overflow > 0 && compactLevel < 2) {
                    compactLevel++
                }
                previousViewport = viewport
            }
        }
    }
    return scroll to compactLevel
}

@Composable
internal fun strengthValueStyle(compactLevel: Int): TextStyle {
    val typography = MaterialTheme.typography
    return remember(typography, compactLevel) {
        (when (compactLevel) {
            0 -> typography.numeralSmall
            1 -> typography.numeralExtraSmall
            else -> typography.numeralExtraSmall.copy(fontSize = 15.sp, lineHeight = 13.5.sp)
        }).copy(fontWeight = FontWeight.Medium)
    }
}
