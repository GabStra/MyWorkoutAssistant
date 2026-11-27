package com.gabstra.myworkoutassistant.composables.workout.pages

import com.gabstra.myworkoutassistant.composables.ExerciseNameText
import com.gabstra.myworkoutassistant.composables.LocalWorkoutPagerIndicatorReservedHeight
import com.gabstra.myworkoutassistant.composables.workoutSectionLabelTextStyle
import com.gabstra.myworkoutassistant.composables.WorkoutPagerPageSafeAreaPadding

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalLocale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.wear.compose.foundation.lazy.TransformingLazyColumn
import androidx.wear.compose.foundation.lazy.items
import androidx.wear.compose.foundation.lazy.rememberTransformingLazyColumnState
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.ScreenScaffold
import androidx.wear.compose.material3.ScrollIndicator
import androidx.wear.compose.material3.ScrollIndicatorDefaults
import androidx.wear.compose.material3.Text
import androidx.wear.compose.material3.lazy.ResponsiveTransformationSpec
import androidx.wear.compose.material3.lazy.TransformationVariableSpec
import androidx.wear.compose.material3.lazy.rememberTransformationSpec
import androidx.wear.compose.material3.lazy.transformedHeight
import com.gabstra.myworkoutassistant.shared.MediumDarkGray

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
}

/** A section with a title and a list of lines (e.g. "Equipment" / ["Barbell"] or "Accessories" / ["Bench", "Rings"]). */
data class TitledLinesSection(
    val title: String,
    val lines: List<String>,
    val presentation: TitledLinesSectionPresentation = TitledLinesSectionPresentation.WRAPPING,
)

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
    val spec = rememberTransformationSpec(
        ResponsiveTransformationSpec.smallScreen(
            containerAlpha = TransformationVariableSpec(1f),
            contentAlpha = TransformationVariableSpec(1f),
            scale = TransformationVariableSpec(0.75f)
        ),
        ResponsiveTransformationSpec.largeScreen(
            containerAlpha = TransformationVariableSpec(1f),
            contentAlpha = TransformationVariableSpec(1f),
            scale = TransformationVariableSpec(0.6f)
        )
    )

    ScreenScaffold(
        modifier = modifier.padding(bottom = pagerIndicatorReservedHeight),
        scrollState = state,
        scrollIndicator = {
            ScrollIndicator(
                state = state,
                colors = ScrollIndicatorDefaults.colors(
                    indicatorColor = MaterialTheme.colorScheme.onBackground,
                    trackColor = MediumDarkGray
                )
            )
        }
    ) { contentPadding ->
        TransformingLazyColumn(
            state = state,
            modifier = Modifier.padding(horizontal = 25.dp),
            contentPadding = WorkoutPagerPageSafeAreaPadding,
            verticalArrangement = Arrangement.spacedBy(10.dp)
        ) {
            items(sections) { section ->
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .transformedHeight(this, spec)
                        .graphicsLayer { with(spec) { applyContainerTransformation(scrollProgress) } }
                ) {
                    Column(
                        modifier = Modifier.graphicsLayer {
                            with(spec) { applyContentTransformation(scrollProgress) }
                        }
                    ) {
                        TitledLinesSectionItem(
                            section = section,
                            modifier = Modifier.fillMaxWidth()
                        )
                    }
                }
            }
        }
    }
}
