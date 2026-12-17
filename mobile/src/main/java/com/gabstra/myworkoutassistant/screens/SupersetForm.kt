package com.gabstra.myworkoutassistant.screens // Or your appropriate package

import com.gabstra.myworkoutassistant.shared.workoutcomponents.formatReps
import com.gabstra.myworkoutassistant.ui.theme.errorContent
import com.gabstra.myworkoutassistant.composables.BreadcrumbScaffold

import androidx.compose.foundation.basicMarquee
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.ArrowDownward
import androidx.compose.material.icons.filled.ArrowUpward
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Edit
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CheckboxDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.Spacing
import com.gabstra.myworkoutassistant.composables.AppPrimaryButton
import com.gabstra.myworkoutassistant.composables.AppPrimaryOutlinedButton
import com.gabstra.myworkoutassistant.composables.AppSecondaryButton
import com.gabstra.myworkoutassistant.composables.CollapsibleSection
import com.gabstra.myworkoutassistant.composables.CustomTimePicker
import com.gabstra.myworkoutassistant.composables.FormSectionTitle
import com.gabstra.myworkoutassistant.composables.LoadingOverlay
import com.gabstra.myworkoutassistant.composables.SetTable
import com.gabstra.myworkoutassistant.composables.SetTablePresentation
import com.gabstra.myworkoutassistant.composables.SetTableRowUiModel
import com.gabstra.myworkoutassistant.composables.StyledCard
import com.gabstra.myworkoutassistant.composables.StandardDialog
import com.gabstra.myworkoutassistant.composables.TimeConverter
import com.gabstra.myworkoutassistant.composables.rememberDebouncedSavingVisible
import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.workout.assembly.WorkoutSupersetAssemblyService
import com.gabstra.myworkoutassistant.shared.workout.display.SetDisplayCounterKind
import com.gabstra.myworkoutassistant.shared.workout.display.buildSetDisplayIdentifier
import com.gabstra.myworkoutassistant.shared.workout.display.buildUnilateralSideLabel
import com.gabstra.myworkoutassistant.shared.workout.display.buildWorkoutRestRowLabel
import com.gabstra.myworkoutassistant.shared.workout.display.displayCounterKindForSetState
import com.gabstra.myworkoutassistant.shared.workout.display.formatWorkoutDurationSecondsForDisplay
import com.gabstra.myworkoutassistant.shared.workout.display.toSupersetLetter
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import java.util.UUID

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SupersetForm(
    viewModel: AppViewModel,
    onSupersetUpsert: (Superset) -> Unit,
    onCancel: () -> Unit,
    availableExercises: List<Exercise>,
    superset: Superset? = null,
    onExerciseSettingsClick: ((Exercise) -> Unit)? = null,
    isSaving: Boolean = false
) {

    var selectedExercises by remember { mutableStateOf(superset?.exercises ?: emptyList()) }

    var restBetweenExercisesHms by remember(superset) {
        mutableStateOf(
            TimeConverter.secondsToHms(
                superset?.exercises
                    ?.dropLast(1)
                    ?.firstNotNullOfOrNull { superset.restSecondsByExercise[it.id] }
                    ?: 0
            )
        )
    }
    var restBetweenRoundsHms by remember(superset) {
        mutableStateOf(
            TimeConverter.secondsToHms(
                superset?.exercises?.lastOrNull()?.let { superset.restSecondsByExercise[it.id] }
                    ?: 0
            )
        )
    }
    var selectedExerciseId by remember { mutableStateOf<UUID?>(null) }
    var showAddExerciseDialog by remember { mutableStateOf(false) }
    var pendingExerciseIds by remember { mutableStateOf<Set<UUID>>(emptySet()) }
    val exercisesToShow = remember(availableExercises, superset) {
        (availableExercises + (superset?.exercises ?: emptyList())).distinctBy { it.id }
    }

    // Check for a mismatch in the number of sets among selected exercises.
    val areSetCountsMismatched = if (selectedExercises.size > 1) {
        selectedExercises.map { it.sets.size }.toSet().size > 1
    } else {
        false
    }

    val outlineVariant = MaterialTheme.colorScheme.outlineVariant
    Box(modifier = Modifier.fillMaxSize()) {
        BreadcrumbScaffold(
        topBar = {
            TopAppBar(
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = Color.Transparent,
                    navigationIconContentColor = MaterialTheme.colorScheme.onBackground,
                    actionIconContentColor = MaterialTheme.colorScheme.onBackground
                ),
                title = {
                    Text(
                        modifier = Modifier
                            .fillMaxWidth()
                            .basicMarquee(iterations = Int.MAX_VALUE),
                        textAlign = TextAlign.Center,
                        text = if (superset == null) {
                            stringResource(R.string.workout_superset_add_title)
                        } else {
                            stringResource(R.string.workout_superset_edit_title)
                        },
                        color = MaterialTheme.colorScheme.onBackground
                    )
                },
                navigationIcon = {
                    IconButton(
                        onClick = {
                            if (selectedExerciseId != null) selectedExerciseId = null else onCancel()
                        },
                        enabled = !isSaving
                    ) {
                        Icon(
                            imageVector = Icons.AutoMirrored.Filled.ArrowBack,
                            contentDescription = stringResource(R.string.workout_back_cd)
                        )
                    }
                },
                actions = {
                    val selectedIndex = selectedExercises.indexOfFirst { it.id == selectedExerciseId }
                    if (selectedIndex >= 0) {
                        IconButton(
                            enabled = selectedIndex > 0,
                            onClick = {
                                selectedExercises = selectedExercises.toMutableList().apply {
                                    val exercise = removeAt(selectedIndex)
                                    add(selectedIndex - 1, exercise)
                                }
                            }
                        ) {
                            Icon(Icons.Filled.ArrowUpward, contentDescription = stringResource(R.string.workout_move_up_cd))
                        }
                        IconButton(
                            enabled = selectedIndex < selectedExercises.lastIndex,
                            onClick = {
                                selectedExercises = selectedExercises.toMutableList().apply {
                                    val exercise = removeAt(selectedIndex)
                                    add(selectedIndex + 1, exercise)
                                }
                            }
                        ) {
                            Icon(Icons.Filled.ArrowDownward, contentDescription = stringResource(R.string.workout_move_down_cd))
                        }
                        IconButton(
                            enabled = selectedExercises.size > 2,
                            onClick = {
                                selectedExercises = selectedExercises.filterNot { it.id == selectedExerciseId }
                                selectedExerciseId = null
                            }
                        ) {
                            Icon(Icons.Filled.Delete, contentDescription = stringResource(R.string.workout_remove_exercise_cd))
                        }
                    } else {
                        // Balance the navigation icon so the normal title remains centered.
                        IconButton(modifier = Modifier.alpha(0f), onClick = {}) {
                            Icon(
                                imageVector = Icons.AutoMirrored.Filled.ArrowBack,
                                contentDescription = null
                            )
                        }
                    }
                }
            )
        }
    ) { paddingValues ->
        val scrollState = rememberScrollState()

        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(paddingValues)
                .padding(vertical = Spacing.sm)
                .verticalScroll(scrollState)
                .padding(horizontal = Spacing.md),
        ) {
            FormSectionTitle(text = stringResource(R.string.workout_superset_section_exercises))
            StyledCard(modifier = Modifier.fillMaxWidth()) {
                Column(
                    modifier = Modifier.padding(Spacing.md)
                ) {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth(),
                        verticalArrangement = Arrangement.spacedBy(Spacing.sm)
                    ) {
                        selectedExercises.forEachIndexed { index, exercise ->
                            val isSelected = selectedExerciseId == exercise.id
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth(),
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Box(
                                    modifier = Modifier.width(Spacing.xl),
                                    contentAlignment = Alignment.Center
                                ) {
                                    Text(
                                        text = ('A'.code + index).toChar().toString(),
                                        style = MaterialTheme.typography.titleMedium,
                                        color = MaterialTheme.colorScheme.primary
                                    )
                                }

                                Spacer(modifier = Modifier.width(Spacing.sm))

                                Box(modifier = Modifier.fillMaxWidth()) {
                                    StyledCard(
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .combinedClickable(
                                                onClick = {
                                                    if (onExerciseSettingsClick != null) {
                                                        onExerciseSettingsClick(exercise)
                                                    } else if (selectedExerciseId != null) {
                                                        selectedExerciseId = if (isSelected) null else exercise.id
                                                    }
                                                },
                                                onLongClick = {
                                                    selectedExerciseId = if (isSelected) null else exercise.id
                                                }
                                            ),
                                        borderColor = if (isSelected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.outlineVariant
                                    ) {
                                        Box(
                                            modifier = Modifier
                                                .fillMaxWidth()
                                                .padding(Spacing.md),
                                            contentAlignment = Alignment.Center
                                        ) {
                                            Text(
                                                modifier = Modifier
                                                    .fillMaxWidth()
                                                    .padding(horizontal = if (onExerciseSettingsClick != null) Spacing.xl else 0.dp),
                                                text = exercise.name,
                                                style = MaterialTheme.typography.bodyLarge,
                                                color = if (isSelected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface,
                                                textAlign = TextAlign.Center
                                            )
                                            if (onExerciseSettingsClick != null) {
                                                Icon(
                                                    modifier = Modifier.align(Alignment.CenterEnd),
                                                    imageVector = Icons.Filled.Edit,
                                                    contentDescription = stringResource(R.string.workout_edit_exercise_cd, exercise.name),
                                                    tint = if (isSelected) {
                                                        MaterialTheme.colorScheme.primary
                                                    } else {
                                                        MaterialTheme.colorScheme.onSurfaceVariant
                                                    }
                                                )
                                            }
                                        }
                                    }
                                }
                            }


                        }

                        AppPrimaryOutlinedButton(
                            modifier = Modifier.align(Alignment.CenterHorizontally),
                            text = stringResource(R.string.workout_superset_add_exercise),
                            onClick = {
                                pendingExerciseIds = emptySet()
                                showAddExerciseDialog = true
                            }
                        )
                    }
                }
            }

            if (areSetCountsMismatched) {
                Spacer(modifier = Modifier.height(Spacing.md))
                Text(
                    text = stringResource(R.string.workout_superset_set_count_mismatch),
                    color = MaterialTheme.colorScheme.errorContent,
                    style = MaterialTheme.typography.bodyMedium,
                    modifier = Modifier.fillMaxWidth(),
                    textAlign = TextAlign.Center
                )
            }

            if (selectedExercises.size >= 2) {
                Spacer(Modifier.height(Spacing.md))
                FormSectionTitle(text = stringResource(R.string.workout_superset_section_rest))
                StyledCard(modifier = Modifier.fillMaxWidth()) {
                    Column(
                        modifier = Modifier.padding(Spacing.md),
                        verticalArrangement = Arrangement.spacedBy(Spacing.md)
                    ) {
                        val lastExerciseName = selectedExercises.last().name
                        Text(
                            if (selectedExercises.size == 2) {
                                stringResource(R.string.workout_superset_after_exercise, selectedExercises.first().name)
                            } else {
                                stringResource(R.string.workout_superset_after_each_except, lastExerciseName)
                            },
                            style = MaterialTheme.typography.titleMedium
                        )
                        CustomTimePicker(
                            initialHour = restBetweenExercisesHms.first,
                            initialMinute = restBetweenExercisesHms.second,
                            initialSecond = restBetweenExercisesHms.third,
                            onTimeChange = { h, m, s -> restBetweenExercisesHms = Triple(h, m, s) }
                        )
                        Text(
                            stringResource(R.string.workout_superset_after_last_before_round, lastExerciseName),
                            style = MaterialTheme.typography.titleMedium
                        )
                        CustomTimePicker(
                            initialHour = restBetweenRoundsHms.first,
                            initialMinute = restBetweenRoundsHms.second,
                            initialSecond = restBetweenRoundsHms.third,
                            onTimeChange = { h, m, s -> restBetweenRoundsHms = Triple(h, m, s) }
                        )
                    }
                }

                Spacer(Modifier.height(Spacing.md))
                FormSectionTitle(text = stringResource(R.string.workout_superset_section_preview))
                val previewSuperset = remember(
                    selectedExercises,
                    restBetweenExercisesHms,
                    restBetweenRoundsHms,
                    superset
                ) {
                    val betweenExerciseSeconds = TimeConverter.hmsToTotalSeconds(
                        restBetweenExercisesHms.first,
                        restBetweenExercisesHms.second,
                        restBetweenExercisesHms.third
                    )
                    val betweenRoundSeconds = TimeConverter.hmsToTotalSeconds(
                        restBetweenRoundsHms.first,
                        restBetweenRoundsHms.second,
                        restBetweenRoundsHms.third
                    )
                    Superset(
                        id = superset?.id ?: UUID.randomUUID(),
                        exercises = selectedExercises,
                        restSecondsByExercise = selectedExercises.mapIndexed { index, exercise ->
                            exercise.id to if (index == selectedExercises.lastIndex) {
                                betweenRoundSeconds
                            } else {
                                betweenExerciseSeconds
                            }
                        }.toMap(),
                        enabled = true
                    )
                }
                SupersetExecutionPreview(
                    superset = previewSuperset,
                    viewModel = viewModel,
                )
            }

            val exercisesWithMovements = selectedExercises.filter { it.movementRef != null }
            if (exercisesWithMovements.isNotEmpty()) {
                Spacer(Modifier.height(Spacing.md))
                FormSectionTitle(text = stringResource(R.string.workout_superset_section_movements))
                Column {
                    exercisesWithMovements.forEach { exercise ->
                        ExerciseMovementAction(
                            exercise = exercise,
                            title = exercise.name,
                        )
                    }
                }
            }

            Spacer(Modifier.height(Spacing.xl))

            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(vertical = Spacing.sm),
                horizontalArrangement = Arrangement.spacedBy(Spacing.md),
                verticalAlignment = Alignment.CenterVertically
            ) {
                AppSecondaryButton(
                    text = stringResource(R.string.workout_cancel),
                    onClick = onCancel,
                    modifier = Modifier.weight(1f)
                )

                AppPrimaryButton(
                    onClick = {
                        val betweenExerciseSeconds = TimeConverter.hmsToTotalSeconds(
                            restBetweenExercisesHms.first,
                            restBetweenExercisesHms.second,
                            restBetweenExercisesHms.third
                        )
                        val betweenRoundSeconds = TimeConverter.hmsToTotalSeconds(
                            restBetweenRoundsHms.first,
                            restBetweenRoundsHms.second,
                            restBetweenRoundsHms.third
                        )
                        val restSecondsByExercise = selectedExercises.mapIndexed { index, exercise ->
                            exercise.id to if (index == selectedExercises.lastIndex) {
                                betweenRoundSeconds
                            } else {
                                betweenExerciseSeconds
                            }
                        }.toMap()

                        val newOrUpdatedSuperset = Superset(
                            id = superset?.id ?: UUID.randomUUID(),
                            exercises = selectedExercises,
                            restSecondsByExercise = restSecondsByExercise,
                            enabled = superset?.enabled ?: true,
                            timeCapSeconds = superset?.timeCapSeconds,
                            roundDurationSeconds = superset?.roundDurationSeconds,
                            amrap = superset?.amrap ?: false,
                            cadenceMode = superset?.cadenceMode
                        )
                        onSupersetUpsert(newOrUpdatedSuperset)
                    },
                    text = stringResource(R.string.workout_save),
                    enabled = selectedExercises.size >= 2,
                    modifier = Modifier.weight(1f),
                )
            }

            Spacer(Modifier.height(Spacing.md))
        }
    }
    LoadingOverlay(isVisible = rememberDebouncedSavingVisible(isSaving), text = stringResource(R.string.workout_superset_saving))
    }

    if (showAddExerciseDialog) {
        val unselectedExercises = exercisesToShow.filter { candidate ->
            selectedExercises.none { it.id == candidate.id }
        }
        StandardDialog(
            onDismissRequest = { showAddExerciseDialog = false },
            title = stringResource(R.string.workout_superset_add_exercises),
            body = {
                Column(
                    verticalArrangement = Arrangement.spacedBy(Spacing.sm)
                ) {
                    if (unselectedExercises.isEmpty()) {
                        Text(stringResource(R.string.workout_superset_all_exercises_added))
                    } else {
                        unselectedExercises.forEach { exercise ->
                            val checked = exercise.id in pendingExerciseIds
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clickable {
                                        pendingExerciseIds = if (checked) {
                                            pendingExerciseIds - exercise.id
                                        } else {
                                            pendingExerciseIds + exercise.id
                                        }
                                    },
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Checkbox(
                                    checked = checked,
                                    onCheckedChange = {
                                        pendingExerciseIds = if (checked) {
                                            pendingExerciseIds - exercise.id
                                        } else {
                                            pendingExerciseIds + exercise.id
                                        }
                                    },
                                    colors = CheckboxDefaults.colors().copy(
                                        checkedCheckmarkColor = MaterialTheme.colorScheme.onPrimary,
                                        uncheckedBorderColor = MaterialTheme.colorScheme.primary
                                    )
                                )
                                Spacer(Modifier.width(Spacing.sm))
                                Text(exercise.name)
                            }
                        }
                    }
                }
            },
            confirmText = stringResource(R.string.workout_superset_add),
            confirmEnabled = pendingExerciseIds.isNotEmpty(),
            onConfirm = {
                selectedExercises = selectedExercises + unselectedExercises.filter {
                    it.id in pendingExerciseIds
                }
                showAddExerciseDialog = false
            },
            dismissText = stringResource(R.string.workout_cancel),
            onDismissButton = { showAddExerciseDialog = false },
        )
    }
}

@Composable
private fun SupersetExecutionPreview(
    superset: Superset,
    viewModel: AppViewModel,
) {
    val weightUnit = stringResource(R.string.loc_scr_unit_kg)
    val emptyValue = stringResource(R.string.loc_scr_none_dash)
    val restRowLabelFormat = stringResource(R.string.loc_scr_rest_row)
    val previewStates = remember(superset, viewModel.workoutStore) {
        WorkoutSupersetAssemblyService().assemblePreparedPreviewChildStates(
            superset = superset,
            bodyWeightKg = viewModel.workoutStore.weightKg,
            getEquipmentById = viewModel::getEquipmentById,
            getAvailableTotals = { equipment -> equipment.getWeightsCombinations() },
        )
    }
    val exerciseIndexById = remember(superset.exercises) {
        superset.exercises.mapIndexed { index, exercise -> exercise.id to index }.toMap()
    }
    val rows = remember(previewStates, exerciseIndexById, restRowLabelFormat) {
        val counters = mutableMapOf<Pair<UUID, SetDisplayCounterKind>, Int>()
        previewStates.mapNotNull { state ->
            when (state) {
                is WorkoutState.Rest -> SetTableRowUiModel.Rest(
                    buildWorkoutRestRowLabel(
                        restState = state,
                        labelFormat = restRowLabelFormat,
                    )
                )
                is WorkoutState.Set -> {
                    val exerciseIndex = exerciseIndexById[state.exerciseId] ?: return@mapNotNull null
                    val counterKind = displayCounterKindForSetState(state) ?: return@mapNotNull null
                    val counterKey = state.exerciseId to counterKind
                    val shouldAdvanceCounter = !state.isUnilateral || state.intraSetCounter == 1u
                    if (shouldAdvanceCounter) {
                        counters[counterKey] = (counters[counterKey] ?: 0) + 1
                    }
                    val counter = counters[counterKey] ?: 1
                    val prefix = toSupersetLetter(exerciseIndex)
                    val baseIdentifier = buildSetDisplayIdentifier(
                        current = counter,
                        supersetPrefix = prefix,
                        counterKind = counterKind,
                    )
                    val identifier = baseIdentifier + (buildUnilateralSideLabel(
                        state.intraSetCounter,
                        state.intraSetTotal
                    ) ?: "")
                    when (val set = state.set) {
                        is WeightSet -> SetTableRowUiModel.Data(
                            identifier = identifier,
                            primaryValue = "${set.weight} $weightUnit",
                            secondaryValue = superset.exercises[exerciseIndex].formatReps(set.reps)
                        )
                        is BodyWeightSet -> SetTableRowUiModel.Data(
                            identifier = identifier,
                            primaryValue = if (set.additionalWeight > 0) "${set.additionalWeight} $weightUnit" else emptyValue,
                            secondaryValue = superset.exercises[exerciseIndex].formatReps(set.reps)
                        )
                        is TimedDurationSet -> SetTableRowUiModel.Data(
                            identifier = identifier,
                            primaryValue = formatWorkoutDurationSecondsForDisplay(set.timeInMillis / 1000),
                            monospacePrimary = true
                        )
                        is EnduranceSet -> SetTableRowUiModel.Data(
                            identifier = identifier,
                            primaryValue = formatWorkoutDurationSecondsForDisplay(set.timeInMillis / 1000),
                            monospacePrimary = true
                        )
                        else -> null
                    }
                }
                else -> null
            }
        }
    }

    StyledCard(modifier = Modifier.fillMaxWidth()) {
        if (rows.isEmpty()) {
            Text(
                text = stringResource(R.string.workout_superset_preview_empty),
                modifier = Modifier.padding(Spacing.md),
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        } else {
            SetTable(
                rows = rows,
                enabled = true,
                modifier = Modifier.padding(Spacing.md),
                presentation = SetTablePresentation.REVIEW,
            )
        }
    }
}


