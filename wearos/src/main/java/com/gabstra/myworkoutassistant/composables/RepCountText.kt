package com.gabstra.myworkoutassistant.composables

import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.unit.em
import androidx.wear.compose.material3.MaterialTheme
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.presentation.theme.tertiaryContent
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.formatReps

internal data class RepCountFormatter(val suffix: String, val suffixColor: Color) {
    fun format(exercise: Exercise?, reps: Int): AnnotatedString =
        styledMetricSuffixes(exercise.formatReps(reps, suffix), suffixColor, suffix)

    // Large detail numerals need a smaller unit than the compact exercise-list rows.
    fun formatDetail(exercise: Exercise?, reps: Int): AnnotatedString = buildAnnotatedString {
        val value = exercise.formatReps(reps, suffix)
        append(value)
        if (suffix.isNotEmpty() && value.endsWith(suffix)) {
            addStyle(SpanStyle(fontSize = 0.52.em, color = suffixColor), length - suffix.length, length)
        }
    }
}

@Composable
internal fun repCountFormatter(suffixColor: Color = MaterialTheme.colorScheme.tertiaryContent) = RepCountFormatter(
    suffix = stringResource(R.string.set_reps_per_side_suffix),
    suffixColor = suffixColor,
)
