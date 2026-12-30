package com.gabstra.myworkoutassistant.composables

import androidx.compose.material3.rememberDatePickerState
import androidx.compose.material3.TextButton
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.DatePickerDialog
import androidx.compose.material3.DatePicker
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.rememberScrollState
import java.time.ZoneOffset
import java.time.Instant
import com.gabstra.myworkoutassistant.shared.PlanGoal
import com.gabstra.myworkoutassistant.ui.theme.errorContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.R

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun EditPlanNameDialog(
    show: Boolean,
    currentName: String,
    suggestNextPrescription: Boolean = true,
    errorMessage: String? = null,
    goal: PlanGoal = PlanGoal(),
    onDismiss: () -> Unit,
    onConfirm: (String, Boolean, PlanGoal) -> Unit
) {
    if (show) {
        var planName by remember(currentName) { mutableStateOf(currentName) }
        var suggestNext by remember(currentName, suggestNextPrescription) { mutableStateOf(suggestNextPrescription) }
        val isReservedName = isReservedPlanNameInput(planName)
        var goalText by remember(goal) { mutableStateOf(goal.goal.orEmpty()) }
        var limitations by remember(goal) { mutableStateOf(goal.limitations.orEmpty()) }
        var targetDate by remember(goal) { mutableStateOf(goal.targetDate) }
        var pickingDate by remember { mutableStateOf(false) }
        
        StandardDialog(
            onDismissRequest = onDismiss,
            title = stringResource(R.string.dialog_plan_settings_title),
            body = {
                Column(
                    modifier = Modifier.fillMaxWidth().verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    OutlinedTextField(
                        value = planName,
                        onValueChange = { planName = it },
                        label = { Text(stringResource(R.string.dialog_plan_name_label)) },
                        modifier = Modifier.fillMaxWidth(),
                        singleLine = true,
                        isError = isReservedName,
                        supportingText = if (isReservedName) {
                            { Text(stringResource(R.string.loc_plan_name_reserved), color = MaterialTheme.colorScheme.errorContent) }
                        } else {
                            null
                        },
                    )
                    if (errorMessage != null) {
                        Text(
                            text = errorMessage,
                            color = MaterialTheme.colorScheme.errorContent,
                            style = MaterialTheme.typography.bodySmall,
                        )
                    }
                    OutlinedTextField(
                        value = goalText,
                        onValueChange = { goalText = it },
                        label = { Text(stringResource(R.string.dialog_plan_goal_label)) },
                        modifier = Modifier.fillMaxWidth(),
                        maxLines = 4,
                    )
                    OutlinedTextField(
                        value = limitations,
                        onValueChange = { limitations = it },
                        label = { Text(stringResource(R.string.dialog_plan_limitations_label)) },
                        modifier = Modifier.fillMaxWidth(),
                        maxLines = 4,
                    )
                    Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        TextButton(onClick = { pickingDate = true }, modifier = Modifier.weight(1f)) {
                            Text(
                                targetDate?.let { stringResource(R.string.dialog_plan_target_date_value, it.toString()) }
                                    ?: stringResource(R.string.dialog_plan_target_date_label)
                            )
                        }
                        if (targetDate != null) {
                            TextButton(onClick = { targetDate = null }) {
                                Text(stringResource(R.string.dialog_plan_target_date_clear))
                            }
                        }
                    }
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = androidx.compose.ui.Alignment.CenterVertically,
                    ) {
                        Text(
                            text = stringResource(R.string.dialog_suggest_next_prescription),
                            modifier = Modifier.weight(1f),
                        )
                        Switch(
                            modifier = Modifier.testTag("suggest_next_prescription_toggle"),
                            checked = suggestNext,
                            onCheckedChange = { suggestNext = it },
                        )
                    }
                }
            },
            confirmText = stringResource(R.string.common_save),
            onConfirm = {
                if (planName.isNotBlank() && !isReservedName) {
                    onConfirm(
                        planName.trim(),
                        suggestNext,
                        PlanGoal(
                            goal = goalText.trim().ifEmpty { null },
                            limitations = limitations.trim().ifEmpty { null },
                            targetDate = targetDate,
                        ),
                    )
                }
            },
            dismissText = stringResource(R.string.common_cancel),
            onDismissButton = onDismiss,
            confirmEnabled = planName.isNotBlank() && !isReservedName,
        )

        if (pickingDate) {
            // The picker works in UTC midnights.
            val pickerState = rememberDatePickerState(
                initialSelectedDateMillis = targetDate?.atStartOfDay(ZoneOffset.UTC)?.toInstant()?.toEpochMilli(),
            )
            DatePickerDialog(
                onDismissRequest = { pickingDate = false },
                confirmButton = {
                    TextButton(onClick = {
                        pickerState.selectedDateMillis?.let {
                            targetDate = Instant.ofEpochMilli(it).atZone(ZoneOffset.UTC).toLocalDate()
                        }
                        pickingDate = false
                    }) { Text(stringResource(R.string.common_save)) }
                },
                dismissButton = {
                    TextButton(onClick = { pickingDate = false }) { Text(stringResource(R.string.common_cancel)) }
                },
            ) { DatePicker(state = pickerState) }
        }
    }
}

