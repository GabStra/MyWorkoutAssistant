package com.gabstra.myworkoutassistant.screens.equipments

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.KeyboardType
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.Spacing
import com.gabstra.myworkoutassistant.composables.AppAddButton
import com.gabstra.myworkoutassistant.composables.AppPrimaryButton
import com.gabstra.myworkoutassistant.composables.AppSecondaryButton
import com.gabstra.myworkoutassistant.shared.equipments.MAX_INDIVIDUAL_EQUIPMENT_WEIGHT_KG
import com.gabstra.myworkoutassistant.shared.equipments.isValidNewEquipmentWeight

@Composable
internal fun EquipmentFormSection(
    title: String,
    content: @Composable () -> Unit,
) {
    Column(
        modifier = Modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(Spacing.sm),
    ) {
        Text(
            text = title,
            style = MaterialTheme.typography.titleMedium,
            color = MaterialTheme.colorScheme.primary,
        )
        content()
    }
}

@Composable
internal fun EquipmentAddButton(
    onClick: () -> Unit,
) {
    AppAddButton(
        onClick = onClick,
    )
}

/**
 * Accepts only decimal digits and dots, rejecting a leading dot, matching the numeric keyboards used
 * by the equipment forms. Kept here so every form filters input identically; numeric parsing still
 * decides whether the typed value is usable.
 */
internal fun isEquipmentDecimalInputCandidate(candidate: String): Boolean =
    candidate.isEmpty() ||
        (candidate.all { it.isDigit() || it == '.' } && !candidate.startsWith("."))

/**
 * Shared numeric field for equipment dimensions and weights. Callers decide whether the current
 * value is in error and which supporting text to show.
 */
@Composable
internal fun EquipmentDecimalInput(
    value: String,
    onValueChange: (String) -> Unit,
    label: String,
    modifier: Modifier = Modifier,
    isError: Boolean = false,
    supportingText: String? = null,
) {
    OutlinedTextField(
        value = value,
        onValueChange = { candidate ->
            val normalized = candidate.replace(',', '.')
            if (isEquipmentDecimalInputCandidate(normalized)) {
                onValueChange(normalized)
            }
        },
        label = { Text(label, style = MaterialTheme.typography.labelLarge) },
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
        isError = isError,
        supportingText = if (supportingText != null) {
            { Text(supportingText) }
        } else {
            null
        },
        modifier = modifier.fillMaxWidth(),
    )
}

/**
 * Weight field for a new individual equipment entry, enforcing the shared 1000 kg practical cap.
 *
 * Blank input is not marked as an error so each form can decide whether an empty value means
 * "no value" or "zero"; only non-blank invalid values are rejected for confirmation.
 */
@Composable
internal fun EquipmentWeightInput(
    value: String,
    onValueChange: (String) -> Unit,
    label: String,
    modifier: Modifier = Modifier,
) {
    val isInvalid = value.isNotBlank() && !isValidNewEquipmentWeight(value.toDoubleOrNull())
    EquipmentDecimalInput(
        value = value,
        onValueChange = onValueChange,
        label = label,
        modifier = modifier,
        isError = isInvalid,
        supportingText = if (isInvalid) {
            stringResource(R.string.equipment_weight_out_of_range, MAX_INDIVIDUAL_EQUIPMENT_WEIGHT_KG)
        } else {
            null
        },
    )
}

@Composable
internal fun EquipmentFormActions(
    saveEnabled: Boolean,
    onCancel: () -> Unit,
    onSave: () -> Unit,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(bottom = Spacing.sm),
        horizontalArrangement = Arrangement.spacedBy(Spacing.md),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        AppSecondaryButton(
            text = stringResource(R.string.common_cancel),
            onClick = onCancel,
            modifier = Modifier.weight(1f),
        )
        AppPrimaryButton(
            text = stringResource(R.string.common_save),
            onClick = onSave,
            enabled = saveEnabled,
            modifier = Modifier.weight(1f),
        )
    }
}
