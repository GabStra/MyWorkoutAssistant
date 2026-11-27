package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.clickable
import com.gabstra.myworkoutassistant.ui.theme.tertiaryContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.Spacing
import com.gabstra.myworkoutassistant.shared.MediumDarkGray
import com.gabstra.myworkoutassistant.shared.equipments.Barbell
import com.gabstra.myworkoutassistant.shared.equipments.WeightLoadedEquipment
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.sets.MAX_SET_REPS
import com.gabstra.myworkoutassistant.shared.sets.Set
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.utils.CalibrationHelper
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.util.UUID

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun WeightSetForm(
    onSetUpsert: (Set) -> Unit,
    onCancel: () -> Unit,
    weightSet: WeightSet? = null,
    equipment: WeightLoadedEquipment,
    exercise: Exercise
) {
    val repsState = remember { mutableStateOf(weightSet?.reps?.toString() ?: "") }
    val weightState = remember { mutableStateOf(weightSet?.weight?.toString() ?: "0") }
    val shouldReapplyHistoryState = remember {
        mutableStateOf(weightSet?.shouldReapplyHistoryToSet ?: true)
    }

    var possibleCombinations by remember { mutableStateOf<kotlin.collections.Set<Pair<Double, String>>>(emptySet()) }
    var isLoadingCombinations by remember { mutableStateOf(true) }

    LaunchedEffect(Unit) {
        withContext(Dispatchers.IO) {
            possibleCombinations = equipment.getWeightsCombinationsWithLabels()
        }
        isLoadingCombinations = false
    }
    val filterState = remember { mutableStateOf("") }

    val filteredCombinations = remember(filterState.value, possibleCombinations) {
        if (filterState.value.isEmpty()) {
            possibleCombinations
        } else {
            possibleCombinations.filter { (_, label) ->
                label.contains(filterState.value, ignoreCase = true)
            }
        }
    }

    val expandedWeights = remember { mutableStateOf(false) }
    val isCalibrationExercise = exercise.requiresLoadCalibration &&
        CalibrationHelper.supportsCalibrationForExercise(exercise)
    val shouldLockWeightSelection = (weightSet?.subCategory in setOf(
        SetSubCategory.CalibrationPendingSet,
        SetSubCategory.CalibrationSet
    )) || (isCalibrationExercise && (weightSet == null || weightSet.subCategory == SetSubCategory.WorkSet))
    val isWeightSelectionReady = !isLoadingCombinations
    val selectedWeight = weightState.value.toDoubleOrNull() ?: 0.0
    val weightLabel = if (equipment is Barbell) {
        stringResource(R.string.form_total_weight_kg)
    } else {
        stringResource(R.string.form_weight_kg)
    }

    Column(
        modifier = Modifier.fillMaxWidth(),
        horizontalAlignment = Alignment.CenterHorizontally
    ) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            modifier = Modifier
                .fillMaxWidth()
                .padding(8.dp)
        ) {
            Text(
                text = stringResource(R.string.form_equipment_name, equipment.name),
                style = MaterialTheme.typography.bodyMedium
            )
        }

        Box {
            Box {
                OutlinedTextField(
                    value = equipment.formatWeight(selectedWeight),
                    readOnly = true,
                    onValueChange = {},
                    label = { Text(weightLabel) },
                    enabled = !shouldLockWeightSelection && isWeightSelectionReady,
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(8.dp)
                        .then(
                            if (shouldLockWeightSelection || !isWeightSelectionReady) {
                                Modifier.alpha(0.6f)
                            } else {
                                Modifier
                            }
                        )
                )
                if (!shouldLockWeightSelection && isWeightSelectionReady) {
                    Box(
                        modifier = Modifier
                            .matchParentSize()
                            .clickable { expandedWeights.value = true }
                    )
                }
            }

            if (isLoadingCombinations) {
                CircularProgressIndicator(
                    modifier = Modifier
                        .align(Alignment.CenterEnd)
                        .padding(end = 24.dp)
                        .size(20.dp),
                    color = MaterialTheme.colorScheme.primary,
                    trackColor = MediumDarkGray
                )
            }
        }

        if (shouldLockWeightSelection) {
            Text(
                text = stringResource(R.string.form_waiting_calibration),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.tertiaryContent,
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 8.dp, vertical = 4.dp)
            )
        }

        if (!shouldLockWeightSelection && isWeightSelectionReady) {
            EquipmentWeightCalculationInfo(
                equipment = equipment,
                totalWeight = selectedWeight
            )
        }

        if (expandedWeights.value) {
            val sortedFilteredCombinations = filteredCombinations
                .toList()
                .sortedBy { it.first }

            WeightPickerDialog(
                combinations = sortedFilteredCombinations,
                filter = filterState.value,
                selectedWeight = selectedWeight,
                onFilterChange = { input -> filterState.value = input },
                onDismissRequest = { expandedWeights.value = false },
                onSelect = { selectedWeight ->
                    weightState.value = selectedWeight.toString()
                }
            )
        }

        OutlinedTextField(
            value = repsState.value,
            onValueChange = { input ->
                val parsed = input.toIntOrNull()
                if (input.isEmpty() || (parsed != null && parsed in 0..MAX_SET_REPS)) {
                    repsState.value = input
                }
            },
            label = { Text(stringResource(R.string.form_repetitions)) },
            keyboardOptions = KeyboardOptions.Default.copy(keyboardType = KeyboardType.Number),
            modifier = Modifier
                .fillMaxWidth()
                .padding(8.dp)
        )
        SetHistoryReapplySetting(
            checked = shouldReapplyHistoryState.value,
            onCheckedChange = { shouldReapplyHistoryState.value = it },
            subtitle = stringResource(R.string.form_reapply_history_subtitle)
        )
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(8.dp),
            horizontalArrangement = Arrangement.spacedBy(Spacing.md),
            verticalAlignment = Alignment.CenterVertically
        ) {
            AppSecondaryButton(
                text = stringResource(R.string.common_cancel),
                onClick = onCancel,
                modifier = Modifier.weight(1f)
            )

            AppPrimaryButton(
                text = stringResource(R.string.common_save),
                onClick = {
                    // Existing values above the cap are preserved; the input filter limits new
                    // entries without migrating stored legacy data.
                    val reps = repsState.value.toIntOrNull() ?: 0
                    val weight = weightState.value.toDoubleOrNull() ?: 0.0
                    val newWeightSet = WeightSet(
                        id = weightSet?.id ?: UUID.randomUUID(),
                        reps = if (reps >= 0) reps else 0,
                        weight = if (shouldLockWeightSelection) {
                            0.0
                        } else if (weight >= 0.0) {
                            weight
                        } else {
                            0.0
                        },
                        subCategory = weightSet?.subCategory ?: if (
                            exercise.requiresLoadCalibration &&
                            CalibrationHelper.supportsCalibrationForExercise(exercise)
                        ) {
                            SetSubCategory.CalibrationPendingSet
                        } else {
                            SetSubCategory.WorkSet
                        },
                        shouldReapplyHistoryToSet = shouldReapplyHistoryState.value
                    )

                    onSetUpsert(newWeightSet)
                },
                modifier = Modifier.weight(1f)
            )
        }
    }
}

