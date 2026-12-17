package com.gabstra.myworkoutassistant.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.BasicText
import androidx.compose.foundation.text.TextAutoSize
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.data.FormatTime
import com.gabstra.myworkoutassistant.composables.StepControlButton
import com.gabstra.myworkoutassistant.composables.WearPrimaryButton
import com.gabstra.myworkoutassistant.composables.WearTonalButton
import com.gabstra.myworkoutassistant.composables.WorkoutPagerHeaderReservedHeight
import com.gabstra.myworkoutassistant.composables.repCountFormatter
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.preview.WearDevicePreviews
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.formatWeight
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import java.util.UUID

internal fun canEditCompletedSet(row: SetHistory): Boolean =
    !row.skipped && when (val data = row.setData) {
        is WeightSetData -> data.actualReps > 0 && data.subCategory != SetSubCategory.CalibrationPendingSet
        is BodyWeightSetData -> data.actualReps > 0 && data.subCategory != SetSubCategory.CalibrationPendingSet
        is EnduranceSetData -> data.hasBeenExecuted && data.endTimer > 0
        is TimedDurationSetData -> data.hasBeenExecuted && data.endTimer in 0 until data.startTimer
        else -> false
    }

internal fun correctedTimedData(original: SetData, seconds: Int): SetData {
    require(seconds in 1..Int.MAX_VALUE / 1000)
    val elapsed = seconds * 1000
    if (original is EnduranceSetData) return original.copy(endTimer = elapsed)
    require(original is TimedDurationSetData)
    // Keep the countdown target for an early stop. Never encode a negative remainder.
    val start = maxOf(original.startTimer, elapsed)
    return original.copy(startTimer = start, endTimer = start - elapsed)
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
    exercise: Exercise? = null,
    onSave: (SetData) -> Unit,
    onDismiss: () -> Unit
) {
    val original = row.setData
    val body = original as? BodyWeightSetData
    val weight = original as? WeightSetData
    val initialSeconds = when (original) {
        is EnduranceSetData -> original.endTimer / 1000
        is TimedDurationSetData -> (original.startTimer - original.endTimer) / 1000
        else -> null
    }
    var seconds by remember(row.id) { mutableIntStateOf(initialSeconds ?: 0) }
    val initialReps = body?.actualReps ?: weight?.actualReps ?: 0
    val initialLoad = body?.additionalWeight ?: weight?.actualWeight ?: 0.0
    var reps by remember(row.id) { mutableIntStateOf(initialReps) }
    var load by remember(row.id) { mutableDoubleStateOf(initialLoad) }
    // Keep the draft in composition for retry, without covering the review during persistence.
    if (saving) return
    val minimum = -(body?.relativeBodyWeightInKg ?: 0.0)
    Column(
        modifier = Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)
            .verticalScroll(rememberScrollState())
            .padding(top = WorkoutPagerHeaderReservedHeight + 4.dp, bottom = 36.dp)
            .padding(horizontal = 12.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(4.dp)
    ) {
        Text(stringResource(R.string.completed_set_editor_title), modifier = Modifier.fillMaxWidth(0.76f),
            style = MaterialTheme.typography.titleSmall,
            textAlign = TextAlign.Center)
        if (initialSeconds != null) {
            Stepper(
                stringResource(R.string.page_recovery_label_elapsed), AnnotatedString(FormatTime(seconds)),
                seconds > 1, seconds < Int.MAX_VALUE / 1000, { seconds-- }, { seconds++ }
            )
        } else {
            Stepper(
                stringResource(R.string.completed_set_editor_reps), repCountFormatter().format(exercise, reps),
                reps > 1, reps < Int.MAX_VALUE, { reps-- }, { reps++ }
            )
            Stepper(
                stringResource(if (body != null) R.string.completed_set_editor_additional_load else R.string.completed_set_editor_weight),
                AnnotatedString(formatWeight(load)), load - 0.5 >= minimum, true,
                { load -= 0.5 }, { load += 0.5 }
            )
        }
        WearPrimaryButton(
            modifier = Modifier.fillMaxWidth(0.85f).testTag("saveCompletedSet"),
            text = stringResource(R.string.completed_set_editor_save),
            enabled = if (initialSeconds != null) seconds != initialSeconds else load != initialLoad || reps != initialReps,
            onClick = {
                onSave(
                    if (initialSeconds != null) correctedTimedData(original, seconds)
                    else correctedStrengthData(original, reps, load)
                )
            }
        )
        WearTonalButton(
            modifier = Modifier.fillMaxWidth(0.85f), text = stringResource(R.string.completed_set_editor_cancel),
            onClick = onDismiss
        )
    }
}

@Composable
private fun Stepper(
    label: String, value: AnnotatedString, canDecrease: Boolean, canIncrease: Boolean,
    decrease: () -> Unit, increase: () -> Unit
) {
    Column(horizontalAlignment = Alignment.CenterHorizontally) {
        Text(label, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
            textAlign = TextAlign.Center)
        Row(verticalAlignment = Alignment.CenterVertically) {
            StepControlButton(
                increment = false,
                contentDescription = stringResource(R.string.completed_set_editor_decrease) + " " + label,
                enabled = canDecrease,
                onTap = decrease,
            )
            BasicText(
                text = value,
                modifier = Modifier.weight(1f).padding(horizontal = 2.dp),
                style = MaterialTheme.typography.titleMedium.copy(
                    fontWeight = FontWeight.Bold,
                    textAlign = TextAlign.Center,
                    color = MaterialTheme.colorScheme.onSurface,
                ),
                autoSize = TextAutoSize.StepBased(minFontSize = 9.sp, maxFontSize = 20.sp),
                maxLines = 1,
            )
            StepControlButton(
                increment = true,
                contentDescription = stringResource(R.string.completed_set_editor_increase) + " " + label,
                enabled = canIncrease,
                onTap = increase,
            )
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
