package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.shared.PlanUpdateField
import com.gabstra.myworkoutassistant.shared.PlanUpdateRow
import com.gabstra.myworkoutassistant.shared.PlanUpdateStatus

/** One line per change of a plan update, so it can be checked before applying. */
@Composable
fun PlanUpdateSummary(rows: List<PlanUpdateRow>, definitionNames: Map<String, String>) {
    LazyColumn(
        modifier = Modifier.heightIn(max = 360.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        items(rows) { row ->
            val field = stringResource(
                when (row.change.field) {
                    PlanUpdateField.EXERCISE_DEFINITION -> R.string.plan_update_field_exercise
                    PlanUpdateField.REP_COUNTING_MODE -> R.string.plan_update_field_rep_counting
                    PlanUpdateField.SHORT_CUE -> R.string.plan_update_field_cue
                    PlanUpdateField.AUTO_START -> R.string.plan_update_field_auto_start
                    PlanUpdateField.AUTO_STOP -> R.string.plan_update_field_auto_stop
                }
            )
            val status = stringResource(
                when (row.status) {
                    PlanUpdateStatus.APPLY -> R.string.plan_update_status_apply
                    PlanUpdateStatus.ALREADY_APPLIED -> R.string.plan_update_status_already
                    PlanUpdateStatus.CHANGED_SINCE -> R.string.plan_update_status_changed
                    PlanUpdateStatus.NOT_FOUND -> R.string.plan_update_status_missing
                    PlanUpdateStatus.INCOMPATIBLE -> R.string.plan_update_status_incompatible
                }
            )
            val unset = stringResource(R.string.plan_update_value_unset)
            fun shown(value: String?): String = value?.let { definitionNames[it] ?: it } ?: unset
            Column {
                Text(
                    text = listOfNotNull(row.workoutName, row.exerciseName).joinToString(" · "),
                    style = MaterialTheme.typography.bodyMedium,
                )
                Text(
                    text = "$field: ${shown(row.change.from)} → ${shown(row.change.to)} ($status)",
                    style = MaterialTheme.typography.bodySmall,
                )
            }
        }
    }
}
