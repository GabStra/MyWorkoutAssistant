package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.Spacing
import com.gabstra.myworkoutassistant.shared.cycling.FtpAssessment
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme

@Composable
internal fun FtpAssessmentCard(assessment: FtpAssessment) {
    val ftp = assessment.ftpWatts
    val average = assessment.averageWatts
    StyledCard(modifier = Modifier.fillMaxWidth()) {
        if (ftp == null || average == null) {
            Column(Modifier.padding(Spacing.md), verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
                ContentTitle(text = stringResource(R.string.ftp_incomplete))
                Text(
                    stringResource(R.string.ftp_incomplete_hint),
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        } else {
            Row(
                Modifier.fillMaxWidth().padding(Spacing.md),
                horizontalArrangement = Arrangement.spacedBy(Spacing.md),
            ) {
                PowerMetric(stringResource(R.string.ftp_estimate), ftp, true, Modifier.weight(1f))
                PowerMetric(stringResource(R.string.ftp_power_average), average, false, Modifier.weight(1f))
            }
        }
    }
}

@Composable
private fun PowerMetric(label: String, watts: Int, highlight: Boolean, modifier: Modifier) {
    val color = if (highlight) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface
    Column(modifier, verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
        Text(label, style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Text(
            text = styledMetricSuffixes("$watts W", color, "W"),
            style = MaterialTheme.typography.headlineSmall,
            color = color,
        )
    }
}

@Preview(locale = "it", widthDp = 360)
@Composable
private fun FtpAssessmentCardPreview() {
    MyWorkoutAssistantTheme(darkTheme = true) {
        Column(Modifier.statusBarsPadding().padding(Spacing.md)) {
            FtpAssessmentCard(FtpAssessment(160.528))
        }
    }
}
