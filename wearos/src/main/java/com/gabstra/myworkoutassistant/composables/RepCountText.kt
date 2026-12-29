package com.gabstra.myworkoutassistant.composables

import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.unit.em
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.formatReps

internal data class RepCountFormatter(val suffix: String) {
    fun format(exercise: Exercise?, reps: Int): AnnotatedString =
        wearMetricSuffixes(exercise.formatReps(reps, suffix), suffix)

    // Large detail numerals need a smaller unit than the compact exercise-list rows.
    fun formatDetail(exercise: Exercise?, reps: Int): AnnotatedString = buildAnnotatedString {
        val value = exercise.formatReps(reps, suffix)
        append(value)
        if (suffix.isNotEmpty() && value.endsWith(suffix)) {
            addStyle(SpanStyle(fontSize = 0.52.em), length - suffix.length, length)
        }
    }
}

@Composable
internal fun repCountFormatter() = RepCountFormatter(
    suffix = stringResource(R.string.set_reps_per_side_suffix),
)
