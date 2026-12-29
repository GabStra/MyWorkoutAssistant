package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.em
import androidx.compose.ui.unit.Dp
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.shared.equipments.WeightLoadedEquipment
import com.gabstra.myworkoutassistant.shared.formatWeight
import com.gabstra.myworkoutassistant.presentation.theme.numeralMicro
import com.gabstra.myworkoutassistant.presentation.theme.workoutSecondaryContent

/** Scale units without overriding the value's normal, highlighted or status color. */
internal fun wearMetricSuffixes(text: String, vararg suffixes: String) =
    styledMetricSuffixes(text, Color.Unspecified, *suffixes)

/** Keep placeholders and non-numeric markers (e.g. BW) unitless. */
internal fun wearMeasurement(value: String, unit: String): AnnotatedString = buildAnnotatedString {
    append(value)
    if (unit.isNotEmpty() && value.any(Char::isDigit)) {
        if (!unit.startsWith('/') && !unit.startsWith('%')) append("\u202F")
        withStyle(SpanStyle(fontSize = 0.75.em)) { append(unit) }
    }
}

/** Equipment formats paired weights per implement, followed by the implement count. */
internal fun wearWeight(value: String): AnnotatedString = buildAnnotatedString {
    append(wearMeasurement(value.substringBefore(" x "), "kg"))
    if (" x " in value) append(" × " + value.substringAfter(" x "))
}

internal fun wearLoad(weight: Double, equipment: WeightLoadedEquipment?) =
    wearWeight(equipment?.formatWeight(weight)?.takeIf(String::isNotBlank) ?: formatWeight(weight))

/** Localized target lines have a label followed by a number or range and its optional unit. */
internal fun styledWorkoutTarget(text: String, unit: String = "") = buildAnnotatedString {
    append(wearMetricSuffixes(text, unit))
    val start = text.indexOfFirst { it.isDigit() }
    if (start >= 0) addStyle(SpanStyle(color = Color.White), start, length)
}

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
