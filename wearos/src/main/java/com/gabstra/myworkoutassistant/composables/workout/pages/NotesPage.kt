package com.gabstra.myworkoutassistant.composables.workout.pages

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.dp
import androidx.wear.compose.foundation.lazy.TransformingLazyColumn
import androidx.wear.compose.foundation.lazy.items
import androidx.wear.compose.foundation.lazy.rememberTransformingLazyColumnState
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.WorkoutPagerTitle
import com.gabstra.myworkoutassistant.composables.workoutPagerTitleTextStyle

private val NoteHorizontalPadding = 25.dp

/** A short note is centred under the title; a longer one scrolls together with it. */
@Composable
fun NotesPage(notes: String) {
    val title = stringResource(R.string.components_notes_title)
    val text = notes.ifEmpty { stringResource(R.string.components_notes_empty) }
    val titleStyle = workoutPagerTitleTextStyle()
    val noteStyle = MaterialTheme.typography.bodyLarge.copy(textAlign = TextAlign.Center)
    val noteColor = MaterialTheme.colorScheme.onBackground
    val scrollState = rememberTransformingLazyColumnState()
    val measurer = rememberTextMeasurer()

    BoxWithConstraints(Modifier.fillMaxSize()) {
        val noteWidth = with(LocalDensity.current) {
            (constraints.maxWidth - (NoteHorizontalPadding * 2).roundToPx()).coerceAtLeast(1)
        }
        val layout = measurer.measure(text, noteStyle, constraints = Constraints(maxWidth = noteWidth))
        val titleHeight = measurer.measure(
            title, titleStyle, constraints = Constraints(maxWidth = constraints.maxWidth),
        ).size.height

        if (titleHeight + layout.size.height <= constraints.maxHeight) {
            Column(Modifier.fillMaxSize().testTag("exercise-notes-scroll")) {
                WorkoutPagerTitle(title)
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .weight(1f)
                        .padding(horizontal = NoteHorizontalPadding),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(text, Modifier.fillMaxWidth(), style = noteStyle, color = noteColor)
                }
            }
        } else {
            // One item per line keeps a long note scrollable with the crown in small steps.
            val lines = (0 until layout.lineCount).map { line ->
                text.substring(layout.getLineStart(line), layout.getLineEnd(line)).trimEnd()
            }
            TransformingLazyColumn(
                state = scrollState,
                modifier = Modifier.fillMaxSize().testTag("exercise-notes-scroll"),
            ) {
                item { WorkoutPagerTitle(title) }
                items(lines) { line ->
                    Text(
                        line,
                        Modifier.fillMaxWidth().padding(horizontal = NoteHorizontalPadding),
                        style = noteStyle,
                        color = noteColor,
                    )
                }
            }
        }
    }
}
