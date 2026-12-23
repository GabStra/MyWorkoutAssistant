package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text

object WorkoutPagerLayoutTokens {
    val WorkoutHeaderTopPadding = 7.5.dp
    val WorkoutHeaderHeight = 25.dp
    val HeartRateReadoutCenter = 28.dp
    val HeartRateReadoutHeight = 30.dp
    val HeartRateReadoutInset = HeartRateReadoutCenter + HeartRateReadoutHeight / 2
    val HorizontalPagerBottomContentPadding = 40.dp
    val BottomIndicatorSpacing = 7.5.dp
    // Band under a vertical page's "1/5" counter's top edge; keeps it clear of the pager dots.
    val StepCounterBandHeight = 36.dp
    val ExerciseTitleHorizontalPadding = 37.5.dp
    // The exercise name on the exercises and movement pages, under the header.
    val ExercisePageTitleInset = 30.dp
    val OverlayContentHorizontalPadding = 10.dp
}

val WorkoutPagerHeaderReservedHeight =
    WorkoutPagerLayoutTokens.WorkoutHeaderTopPadding + WorkoutPagerLayoutTokens.WorkoutHeaderHeight

val WorkoutPagerPageSafeAreaPadding = PaddingValues(
    top = WorkoutPagerHeaderReservedHeight,
    bottom = WorkoutPagerLayoutTokens.HorizontalPagerBottomContentPadding
)

@Composable
fun workoutPagerTitleTextStyle(): TextStyle =
    MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.SemiBold)

/** The heading at the top of a horizontal pager page, so every page uses the same one. */
@Composable
fun WorkoutPagerTitle(
    text: String,
    modifier: Modifier = Modifier,
    style: TextStyle = workoutPagerTitleTextStyle(),
) {
    Text(
        text = text,
        modifier = modifier.fillMaxWidth(),
        style = style,
        color = MaterialTheme.colorScheme.onBackground,
        textAlign = TextAlign.Center,
    )
}

@Composable
fun workoutSectionLabelTextStyle(): TextStyle =
    MaterialTheme.typography.bodySmall.copy(fontWeight = FontWeight.SemiBold)
