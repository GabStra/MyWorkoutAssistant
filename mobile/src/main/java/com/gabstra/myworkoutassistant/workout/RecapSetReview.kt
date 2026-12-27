package com.gabstra.myworkoutassistant.workout

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.formatWeight
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.viewmodels.WorkoutViewModel
import com.gabstra.myworkoutassistant.shared.workout.history.CompletedSetCorrection

/** The recorded sets of the finished session, grouped by exercise. Tap one to correct it. */
@Composable
internal fun RecapSetReview(
    viewModel: WorkoutViewModel,
    sets: List<SetHistory>,
    onEdit: (SetHistory) -> Unit,
) {
    Column(
        modifier = Modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        sets.groupBy { it.exerciseId }.forEach { (exerciseId, rows) ->
            Text(
                viewModel.exercisesById[exerciseId]?.name.orEmpty(),
                style = MaterialTheme.typography.headlineSmall,
                textAlign = TextAlign.Center,
                modifier = Modifier.fillMaxWidth().padding(top = 8.dp),
            )
            val columns = if (rows.any { it.setData is WeightSetData || it.setData is BodyWeightSetData }) {
                listOf(R.string.recap_column_set, R.string.loc_col_weight_kg, R.string.workout_edit_reps)
            } else {
                listOf(R.string.recap_column_set, R.string.loc_col_time_only)
            }
            Row(Modifier.fillMaxWidth()) {
                columns.forEach {
                    Text(
                        stringResource(it).uppercase(),
                        style = MaterialTheme.typography.labelMedium,
                        textAlign = TextAlign.Center,
                        modifier = Modifier.weight(1f),
                    )
                }
            }
            rows.forEachIndexed { index, row ->
                val data = row.setData
                val cells = when (data) {
                    is WeightSetData -> listOf(formatWeight(data.actualWeight), data.actualReps.toString())
                    is BodyWeightSetData -> listOf(
                        if (data.additionalWeight == 0.0) stringResource(R.string.loc_body_weight_short)
                        else formatWeight(data.additionalWeight),
                        data.actualReps.toString(),
                    )
                    else -> listOf(describe(data))
                }
                Surface(
                    onClick = { onEdit(row) },
                    enabled = CompletedSetCorrection.canEdit(row),
                    shape = RoundedCornerShape(50),
                    color = Color.Transparent,
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.onBackground),
                ) {
                    Row(Modifier.fillMaxWidth().padding(vertical = 10.dp)) {
                        (listOf((index + 1).toString()) + cells).forEach {
                            Text(
                                it,
                                style = MaterialTheme.typography.titleLarge,
                                textAlign = TextAlign.Center,
                                modifier = Modifier.weight(1f),
                            )
                        }
                    }
                }
            }
        }
    }
    Text(
        stringResource(R.string.recap_edit_hint),
        style = MaterialTheme.typography.bodyMedium,
        color = MaterialTheme.colorScheme.onSurfaceVariant,
        textAlign = TextAlign.Center,
        modifier = Modifier.fillMaxWidth().padding(top = 16.dp),
    )
}
