package com.gabstra.myworkoutassistant.composables.workout.pages

import com.gabstra.myworkoutassistant.composables.ExerciseNameText
import com.gabstra.myworkoutassistant.composables.LocalWorkoutPagerIndicatorReservedHeight
import com.gabstra.myworkoutassistant.composables.workoutSectionLabelTextStyle
import com.gabstra.myworkoutassistant.composables.WorkoutPagerPageSafeAreaPadding

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalLocale
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.text.TextMeasurer
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text
import androidx.wear.compose.foundation.lazy.TransformingLazyColumn
import androidx.wear.compose.foundation.lazy.items
import androidx.wear.compose.foundation.lazy.rememberTransformingLazyColumnState
import androidx.wear.compose.material3.lazy.ResponsiveTransformationSpec
import androidx.wear.compose.material3.lazy.TransformationVariableSpec
import androidx.wear.compose.material3.lazy.rememberTransformationSpec
import androidx.wear.compose.material3.lazy.transformedHeight

/**
 * How the lines of a [TitledLinesSection] are presented.
 *
 * [WRAPPING] is the default so user-authored content (notes, plateau guidance, equipment names)
 * keeps its natural multi-line layout. [FADING] is reserved for single-line exercise names, which
 * fade/scroll horizontally instead of wrapping.
 */
enum class TitledLinesSectionPresentation {
    WRAPPING,
    FADING,
    NOTE,
}

/** A section with a title and a list of lines (e.g. "Equipment" / ["Barbell"] or "Accessories" / ["Bench", "Rings"]). */
data class TitledLinesSection(
    val title: String,
    val lines: List<String>,
    val presentation: TitledLinesSectionPresentation = TitledLinesSectionPresentation.WRAPPING,
)

private data class InfoPageItem(val section: TitledLinesSection? = null, val noteChunk: String? = null)

private fun noteChunks(text: String, measurer: TextMeasurer, style: TextStyle, width: Int): List<String> {
    if (text.isEmpty()) return emptyList()
    val layout = measurer.measure(text, style = style, constraints = Constraints(maxWidth = width.coerceAtLeast(1)))
    return (0 until layout.lineCount).map { line ->
        val start = layout.getLineStart(line)
        val end = layout.getLineEnd(line)
        text.substring(start, end)
    }
}

@Composable
private fun TitledLinesSectionItem(
    section: TitledLinesSection,
    modifier: Modifier = Modifier
) {
    Column(
        modifier = modifier,
    ) {
        Text(
            text = section.title.uppercase(LocalLocale.current.platformLocale),
            modifier = Modifier.fillMaxWidth(),
            style = workoutSectionLabelTextStyle(),
            color = MaterialTheme.colorScheme.onBackground,
            textAlign = TextAlign.Center
        )
        section.lines.forEach { line ->
            val lineModifier = Modifier.padding(top = 5.dp).fillMaxWidth()
            val lineStyle = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.SemiBold)
            when (section.presentation) {
                // Exercise names stay on one fading line instead of wrapping; the full text is
                // still exposed to accessibility.
                TitledLinesSectionPresentation.FADING -> ExerciseNameText(
                    text = line,
                    modifier = lineModifier,
                    style = lineStyle,
                    color = MaterialTheme.colorScheme.onBackground,
                    textAlign = TextAlign.Center
                )
                // User-authored content (notes, plateau guidance, equipment, accessories) wraps.
                TitledLinesSectionPresentation.WRAPPING -> Text(
                    text = line,
                    modifier = lineModifier,
                    style = lineStyle,
                    color = MaterialTheme.colorScheme.onBackground,
                    textAlign = TextAlign.Center
                )
                TitledLinesSectionPresentation.NOTE -> Text(
                    text = line,
                    modifier = lineModifier,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onBackground,
                    textAlign = TextAlign.Start,
                )
            }
        }
    }
}

/**
 * Full-screen scrollable page that shows a list of sections, each with a bold title and lines.
 * No buttons; navigation/dismiss is handled by the parent (e.g. back gesture).
 * Use for content like "Equipment: Barbell" and "Accessories: Bench, Rings".
 */
@Composable
fun TitledLinesPage(
    sections: List<TitledLinesSection>,
    modifier: Modifier = Modifier
) {
    val state = rememberTransformingLazyColumnState()
    // Keep scrollable content above the pager's bottom dot band.
    val pagerIndicatorReservedHeight = LocalWorkoutPagerIndicatorReservedHeight.current
    val notesOnly = sections.size == 1 && sections[0].presentation == TitledLinesSectionPresentation.NOTE
    val spec = rememberTransformationSpec(
        ResponsiveTransformationSpec.smallScreen(
            containerAlpha = TransformationVariableSpec(1f), contentAlpha = TransformationVariableSpec(1f),
            scale = TransformationVariableSpec(if (notesOnly) 1f else 0.75f)),
        ResponsiveTransformationSpec.largeScreen(
            containerAlpha = TransformationVariableSpec(1f), contentAlpha = TransformationVariableSpec(1f),
            scale = TransformationVariableSpec(if (notesOnly) 1f else 0.6f)),
    )
    BoxWithConstraints(modifier = modifier) {
    val measurer = rememberTextMeasurer()
    val noteStyle = MaterialTheme.typography.bodySmall
    val noteWidth = with(LocalDensity.current) { (maxWidth - 50.dp).roundToPx() }
    val pageItems = sections.flatMap { section ->
        if (section.presentation != TitledLinesSectionPresentation.NOTE) listOf(InfoPageItem(section = section))
        else {
            val chunks = section.lines.flatMap { noteChunks(it, measurer, noteStyle, noteWidth) }
            listOf(InfoPageItem(section = section.copy(lines = chunks.take(1)))) +
                chunks.drop(1).map { InfoPageItem(noteChunk = it) }
        }
    }
    TransformingLazyColumn(
        state = state,
        modifier = Modifier.testTag(if (notesOnly) "exercise-notes-scroll" else "exercise-info-scroll")
            .padding(bottom = pagerIndicatorReservedHeight).padding(horizontal = 25.dp),
        contentPadding = if (notesOnly) PaddingValues(0.dp) else WorkoutPagerPageSafeAreaPadding,
        verticalArrangement = Arrangement.spacedBy(if (notesOnly) 0.dp else 10.dp),
    ) {
        items(pageItems) { item ->
            Box(Modifier.fillMaxWidth().transformedHeight(this, spec)
                .graphicsLayer { with(spec) { applyContainerTransformation(scrollProgress) } }) {
                Column(Modifier.graphicsLayer { with(spec) { applyContentTransformation(scrollProgress) } }) {
                    item.section?.let { TitledLinesSectionItem(it, Modifier.fillMaxWidth()) }
                    item.noteChunk?.let { Text(it, modifier = Modifier.fillMaxWidth(),
                        style = noteStyle, color = MaterialTheme.colorScheme.onBackground,
                        textAlign = TextAlign.Start) }
                }
            }
        }
    }
    }
}
