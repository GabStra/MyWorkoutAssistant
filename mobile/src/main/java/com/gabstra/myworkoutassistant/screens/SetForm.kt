package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.composables.BreadcrumbScaffold

import android.widget.Toast
import androidx.compose.foundation.basicMarquee
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Checkbox
import androidx.compose.material3.Button
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.labelRes
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.Spacing
import com.gabstra.myworkoutassistant.composables.BodyWeightSetForm
import com.gabstra.myworkoutassistant.composables.EnduranceSetForm
import com.gabstra.myworkoutassistant.composables.LoadingOverlay
import com.gabstra.myworkoutassistant.composables.TimedDurationSetForm
import com.gabstra.myworkoutassistant.composables.WeightSetForm
import com.gabstra.myworkoutassistant.composables.rememberDebouncedSavingVisible
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.SetType
import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.shared.sets.Set
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.RunningSet
import com.gabstra.myworkoutassistant.shared.sets.WeightedEffortSet
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise

@Composable
fun SetType.toReadableString(): String = stringResource(labelRes())

fun getSetTypeFromExerciseType(exerciseType: ExerciseType): SetType {
    return when (exerciseType) {
        ExerciseType.WEIGHT -> SetType.WEIGHT_SET
        ExerciseType.BODY_WEIGHT -> SetType.BODY_WEIGHT_SET
        ExerciseType.COUNTUP -> SetType.COUNTUP_SET
        ExerciseType.COUNTDOWN -> SetType.COUNTDOWN_SET
        ExerciseType.RUNNING -> SetType.RUNNING_SET
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SetForm(
    viewModel: AppViewModel,
    onSetUpsert: (Set) -> Unit,
    onCancel: () -> Unit,
    set: Set? = null,
    exerciseType: ExerciseType,
    exercise: Exercise,
    isSaving: Boolean = false,
    scrollState: ScrollState = rememberScrollState(),
) {
    val selectedSetType = remember { mutableStateOf(getSetTypeFromExerciseType(exerciseType)) }
    var cueInherits by rememberSaveable(set?.id) { mutableStateOf(set?.shortCue == null && set?.note == null) }
    var cueText by rememberSaveable(set?.id) { mutableStateOf(set?.shortCue ?: set?.note.orEmpty()) }
    var noteInherits by rememberSaveable(set?.id) { mutableStateOf(set?.fullNote == null) }
    var fullNoteText by rememberSaveable(set?.id) { mutableStateOf(set?.fullNote.orEmpty()) }
    val saveSet: (Set) -> Unit = { edited ->
        val cueOverride = if (cueInherits) null else cueText
        val noteOverride = if (noteInherits) null else fullNoteText
        val legacyNote = if (cueInherits) null else set?.note ?: edited.note
        val withNotes = when (edited) {
            is WeightSet -> edited.copy(note = legacyNote, shortCue = cueOverride, fullNote = noteOverride)
            is BodyWeightSet -> edited.copy(note = legacyNote, shortCue = cueOverride, fullNote = noteOverride)
            is EnduranceSet -> edited.copy(note = legacyNote, shortCue = cueOverride, fullNote = noteOverride)
            is TimedDurationSet -> edited.copy(note = legacyNote, shortCue = cueOverride, fullNote = noteOverride)
            is RestSet -> edited.copy(note = legacyNote, shortCue = cueOverride, fullNote = noteOverride)
            is RunningSet -> edited.copy(note = legacyNote, shortCue = cueOverride, fullNote = noteOverride)
            is WeightedEffortSet -> edited.copy(note = legacyNote, shortCue = cueOverride, fullNote = noteOverride)
        }
        onSetUpsert(withNotes)
    }
    val equipment = exercise.equipmentId?.let { viewModel.getEquipmentById(it) }

    val outlineVariant = MaterialTheme.colorScheme.outlineVariant
    Box(modifier = Modifier.fillMaxSize()) {
        BreadcrumbScaffold(
            topBar = {
                TopAppBar(
                    colors = TopAppBarDefaults.topAppBarColors(
                        containerColor = Color.Transparent,
                        navigationIconContentColor = MaterialTheme.colorScheme.onBackground,
                        actionIconContentColor = MaterialTheme.colorScheme.onBackground,
                    ),
                    title = {
                        Text(
                            modifier = Modifier
                                .fillMaxWidth()
                                .basicMarquee(iterations = Int.MAX_VALUE),
                            color = MaterialTheme.colorScheme.onBackground,
                            textAlign = TextAlign.Center,
                            text = stringResource(if (set == null) R.string.loc_scr_insert_set else R.string.loc_scr_edit_set),
                        )
                    },
                    navigationIcon = {
                        IconButton(onClick = onCancel, enabled = !isSaving) {
                            Icon(
                                imageVector = Icons.AutoMirrored.Filled.ArrowBack,
                                contentDescription = stringResource(R.string.common_back),
                            )
                        }
                    },
                    actions = {
                        IconButton(modifier = Modifier.alpha(0f), onClick = { onCancel() }) {
                            Icon(
                                imageVector = Icons.AutoMirrored.Filled.ArrowBack,
                                contentDescription = stringResource(R.string.common_back),
                            )
                        }
                    },
                )
            },
        ) { paddingValues ->
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(paddingValues)
                    .padding(vertical = Spacing.sm)
                    .verticalScroll(scrollState)
                    .padding(horizontal = Spacing.md)
            ) {
                if (set == null) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(8.dp),
                    ) {
                        Text(text = stringResource(R.string.loc_scr_set_type))
                        Text(
                            text = stringResource(selectedSetType.value.labelRes()),
                            modifier = Modifier.weight(1f).padding(start = Spacing.sm),
                        )
                    }
                    Spacer(modifier = Modifier.height(Spacing.sm))
                }

                Column(modifier = Modifier.fillMaxWidth().padding(horizontal = Spacing.sm)) {
                    Text(stringResource(R.string.exercise_short_cue_label), style = MaterialTheme.typography.titleSmall)
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Checkbox(checked = cueInherits, onCheckedChange = { cueInherits = it })
                        Text(stringResource(R.string.set_inherit_exercise_cue))
                    }
                    if (!cueInherits) {
                        OutlinedTextField(
                            value = cueText,
                            onValueChange = { cueText = it },
                            label = { Text(stringResource(R.string.exercise_short_cue_label)) },
                            modifier = Modifier.fillMaxWidth(),
                        )
                    }
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Checkbox(checked = noteInherits, onCheckedChange = { noteInherits = it })
                        Text(stringResource(R.string.set_inherit_exercise_note))
                    }
                    if (!noteInherits) {
                        OutlinedTextField(
                            value = fullNoteText,
                            onValueChange = { fullNoteText = it },
                            label = { Text(stringResource(R.string.set_full_note_label)) },
                            modifier = Modifier.fillMaxWidth(),
                            minLines = 2,
                        )
                    }
                }

                if (set is RunningSet || set is WeightedEffortSet) {
                    Button(onClick = { saveSet(set) }, enabled = !isSaving) {
                        Text(stringResource(R.string.common_save))
                    }
                } else when (selectedSetType.value) {
                    SetType.WEIGHT_SET -> {
                        if (equipment == null) {
                            val context = LocalContext.current
                            val resources = LocalResources.current
                            Toast.makeText(
                                context,
                                resources.getString(R.string.loc_scr_add_equipment_before_weight_set),
                                Toast.LENGTH_LONG,
                            ).show()
                            onCancel()
                            return@BreadcrumbScaffold
                        }

                        WeightSetForm(
                            onSetUpsert = saveSet,
                            onCancel = onCancel,
                            weightSet = set as WeightSet?,
                            equipment = equipment,
                            exercise = exercise,
                        )
                    }

                    SetType.BODY_WEIGHT_SET -> {
                        BodyWeightSetForm(
                            onSetUpsert = saveSet,
                            onCancel = onCancel,
                            bodyWeightSet = set as BodyWeightSet?,
                            equipment = equipment,
                            exercise = exercise,
                        )
                    }

                    SetType.COUNTUP_SET -> {
                        EnduranceSetForm(
                            onSetUpsert = saveSet,
                            onCancel = onCancel,
                            enduranceSet = set as EnduranceSet?,
                            equipment = equipment,
                        )
                    }

                    SetType.COUNTDOWN_SET -> {
                        TimedDurationSetForm(
                            onSetUpsert = saveSet,
                            onCancel = onCancel,
                            timedDurationSet = set as TimedDurationSet?,
                            equipment = equipment,
                        )
                    }

                    SetType.RUNNING_SET -> {
                        // Running sets are created from the exercise's running
                        // prescription, not hand-edited here.
                        val context = LocalContext.current
                        val resources = LocalResources.current
                        Toast.makeText(
                            context,
                            resources.getString(R.string.loc_scr_running_sets_managed),
                            Toast.LENGTH_LONG,
                        ).show()
                        onCancel()
                    }
                }
            }
        }

        LoadingOverlay(
            isVisible = rememberDebouncedSavingVisible(
                isSaving = isSaving,
                minVisibleMs = 1_000L,
            ),
            text = stringResource(R.string.common_saving)
        )
    }
}
