package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.Dp
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.presentation.theme.numeralMicro
import com.gabstra.myworkoutassistant.presentation.theme.workoutSecondaryContent

/** Scale units without overriding the value's normal, highlighted or status color. */
internal fun wearMetricSuffixes(text: String, vararg suffixes: String) =
    styledMetricSuffixes(text, Color.Unspecified, *suffixes)

internal val SetValueHeaderToValueSpacing = 2.5.dp

@Composable
internal fun SetValueSection(
    label: String,
    headerStyle: TextStyle,
    modifier: Modifier = Modifier,
    headerToValueSpacing: Dp = SetValueHeaderToValueSpacing,
    content: @Composable () -> Unit,
) {
    Column(
        modifier = modifier,
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(headerToValueSpacing)
    ) {
        Text(
            text = label,
            style = headerStyle,
            textAlign = TextAlign.Center,
            color = MaterialTheme.colorScheme.workoutSecondaryContent,
        )
        content()
    }
}

/** The running calorie estimate; the label is dropped where a timed set has no room for it. */
@Composable
internal fun LiveCalories(
    kcal: Int,
    showLabel: Boolean,
    style: TextStyle = MaterialTheme.typography.numeralMicro,
) {
    val value: @Composable () -> Unit = {
        TightNumericText(
            text = wearMetricSuffixes(
                stringResource(R.string.set_calories_value, kcal),
                "kcal",
            ),
            style = style,
            textAlign = TextAlign.Center,
            color = MaterialTheme.colorScheme.onBackground,
        )
    }
    if (showLabel) {
        SetValueSection(
            label = stringResource(R.string.set_label_calories),
            headerStyle = MaterialTheme.typography.bodyExtraSmall,
            content = value,
        )
    } else value()
}
