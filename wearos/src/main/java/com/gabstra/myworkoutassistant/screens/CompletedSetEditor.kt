package com.gabstra.myworkoutassistant.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.composables.WearPrimaryButton
import com.gabstra.myworkoutassistant.composables.WearTonalButton
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.preview.WearDevicePreviews
import com.gabstra.myworkoutassistant.shared.formatWeight
import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import java.util.UUID

internal fun canEditCompletedSet(row: SetHistory): Boolean =
    !row.skipped && when (val data = row.setData) {
        is WeightSetData -> data.actualReps > 0 && data.subCategory != SetSubCategory.CalibrationPendingSet
        is BodyWeightSetData -> data.actualReps > 0 && data.subCategory != SetSubCategory.CalibrationPendingSet
        else -> false
    }

internal fun correctedStrengthData(original: SetData, reps: Int, load: Double): SetData {
    require(reps > 0 && load.isFinite())
    return when (original) {
        is WeightSetData -> {
            require(load >= 0)
            val result = original.copy(actualReps = reps, actualWeight = load)
            result.copy(volume = result.calculateVolume())
        }
        is BodyWeightSetData -> {
            val result = original.copy(actualReps = reps, additionalWeight = load)
            require(result.getWeight() >= 0)
            result.copy(volume = result.calculateVolume())
        }
        else -> error("Not a manual strength set")
    }
}

@Composable
internal fun CompletedSetEditor(
    row: SetHistory,
    saving: Boolean,
    onSave: (SetData) -> Unit,
    onDismiss: () -> Unit
) {
    val original = row.setData
    val body = original as? BodyWeightSetData
    val weight = original as? WeightSetData
    val initialReps = body?.actualReps ?: requireNotNull(weight).actualReps
    val initialLoad = body?.additionalWeight ?: requireNotNull(weight).actualWeight
    var reps by remember(row.id) { mutableIntStateOf(initialReps) }
    var load by remember(row.id) { mutableDoubleStateOf(initialLoad) }
    val minimum = -(body?.relativeBodyWeightInKg ?: 0.0)
    Column(
        modifier = Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)
            .verticalScroll(rememberScrollState()).padding(horizontal = 18.dp, vertical = 32.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(6.dp)
    ) {
        Text(stringResource(R.string.completed_set_editor_title), style = MaterialTheme.typography.titleSmall,
            textAlign = TextAlign.Center)
        Stepper(
            stringResource(R.string.completed_set_editor_reps), reps.toString(),
            !saving && reps > 1, !saving && reps < Int.MAX_VALUE, { reps-- }, { reps++ }
        )
        Stepper(
            stringResource(if (body != null) R.string.completed_set_editor_additional_load else R.string.completed_set_editor_weight),
            formatWeight(load), !saving && load - 0.5 >= minimum, !saving,
            { load -= 0.5 }, { load += 0.5 }
        )
        WearPrimaryButton(
            modifier = Modifier.fillMaxWidth().testTag("saveCompletedSet"),
            text = stringResource(if (saving) R.string.completed_set_editor_saving else R.string.completed_set_editor_save),
            enabled = !saving && (load != initialLoad || reps != initialReps),
            onClick = { onSave(correctedStrengthData(original, reps, load)) }
        )
        WearTonalButton(
            modifier = Modifier.fillMaxWidth(), text = stringResource(R.string.completed_set_editor_cancel),
            enabled = !saving, onClick = onDismiss
        )
    }
}

@Composable
private fun Stepper(
    label: String, value: String, canDecrease: Boolean, canIncrease: Boolean,
    decrease: () -> Unit, increase: () -> Unit
) {
    @Composable
    fun Control(symbol: String, action: Int, enabled: Boolean, click: () -> Unit) {
        val description = stringResource(action) + " " + label
        Box(
            Modifier.size(42.dp).background(MaterialTheme.colorScheme.surfaceContainer, CircleShape)
                .semantics { contentDescription = description }.clickable(enabled = enabled, onClick = click),
            contentAlignment = Alignment.Center
        ) {
            Text(symbol, style = MaterialTheme.typography.titleLarge,
                color = if (enabled) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
    Column(horizontalAlignment = Alignment.CenterHorizontally) {
        Text(label, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Row(verticalAlignment = Alignment.CenterVertically) {
            Control("\u2212", R.string.completed_set_editor_decrease, canDecrease, decrease)
            Text(value, modifier = Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium,
                fontWeight = FontWeight.Bold, textAlign = TextAlign.Center)
            Control("+", R.string.completed_set_editor_increase, canIncrease, increase)
        }
    }
}

@WearDevicePreviews
@Composable
private fun CompletedSetEditorPreview() {
    MyWorkoutAssistantTheme {
        CompletedSetEditor(
            row = SetHistory(
                id = UUID.randomUUID(), setId = UUID.randomUUID(), order = 1u,
                startTime = null, endTime = null, setData = WeightSetData(8, 42.5, 340.0), skipped = false
            ),
            saving = false, onSave = {}, onDismiss = {}
        )
    }
}
