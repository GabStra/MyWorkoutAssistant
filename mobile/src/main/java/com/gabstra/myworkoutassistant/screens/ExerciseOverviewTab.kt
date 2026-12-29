package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.shared.workoutcomponents.formatRepTarget
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.ScreenData
import com.gabstra.myworkoutassistant.Spacing
import com.gabstra.myworkoutassistant.composables.AppPrimaryButton
import com.gabstra.myworkoutassistant.composables.AppPrimaryOutlinedButton
import com.gabstra.myworkoutassistant.composables.AppListFilterToggle
import com.gabstra.myworkoutassistant.composables.ExerciseVariationInfo
import com.gabstra.myworkoutassistant.composables.GenericButtonWithMenu
import com.gabstra.myworkoutassistant.composables.GenericSelectableList
import com.gabstra.myworkoutassistant.composables.MenuItem
import com.gabstra.myworkoutassistant.composables.SetPreviewItemCard
import com.gabstra.myworkoutassistant.composables.SetTableHeaderRow
import com.gabstra.myworkoutassistant.composables.buildExerciseTemplatePreviewItems
import com.gabstra.myworkoutassistant.composables.formatTargetRepRange
import com.gabstra.myworkoutassistant.composables.inferSetTableHeader
import com.gabstra.myworkoutassistant.ensureRestSeparatedBySets
import com.gabstra.myworkoutassistant.shared.equipments.WeightLoadedEquipment
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.RunningSet
import com.gabstra.myworkoutassistant.shared.sets.Set
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import java.util.UUID

@Composable
fun ExerciseOverviewTab(
    appViewModel: AppViewModel,
    workoutId: UUID,
    exercise: Exercise,
    sets: List<Set>,
    equipments: List<WeightLoadedEquipment>,
    selectedEquipmentId: UUID?,
    showRest: Boolean,
    onShowRestChange: (Boolean) -> Unit,
    selectedSets: List<Set>,
    isSelectionModeActive: Boolean,
    onEnableSelection: () -> Unit,
    onDisableSelection: () -> Unit,
    onSelectedSetIdsChange: (kotlin.collections.Set<UUID>) -> Unit,
    onSetsReordered: (List<Set>) -> Unit,
    pendingSetBringIntoViewId: UUID?,
    onPendingSetBringIntoViewConsumed: () -> Unit,
    modifier: Modifier = Modifier
) {
    val scrollState = rememberScrollState()

    Column(
        modifier = modifier
            .fillMaxSize()
            .padding(vertical = Spacing.md)
            .verticalScroll(scrollState)
            .padding(horizontal = Spacing.md)
    ) {
        ExerciseMovementAction(exercise = exercise)
        if (exercise.movementRef != null) {
            Spacer(modifier = Modifier.height(Spacing.md))
        }

        val selectedEquipment = selectedEquipmentId
            ?.let { id -> equipments.find { it.id == id } ?: appViewModel.getEquipmentById(id) }
        val accessoryNames = (exercise.requiredAccessoryEquipmentIds ?: emptyList())
            .mapNotNull { id -> appViewModel.getLinkedSupportName(id) }
        val linkedDefinitionName = exercise.exerciseDefinitionId
            ?.let { definitionId ->
                appViewModel.workoutStore.exerciseDefinitions
                    .firstOrNull { it.id == definitionId }
                    ?.name
            }
        ExerciseVariationInfo(
            modifier = Modifier.padding(bottom = Spacing.md),
            exerciseType = exercise.exerciseType,
            targetRepRange = formatTargetRepRange(exercise.minReps, exercise.maxReps)?.let { exercise.formatRepTarget(it) },
            equipmentName = selectedEquipment?.name,
            accessoryNames = accessoryNames,
            definitionName = linkedDefinitionName,
            displayName = exercise.name,
        )

        val setOptions = SetFormCapabilities(exercise, null, selectedEquipment)
        if (sets.isEmpty() && setOptions.unavailableReason != null) {
            Text(
                text = stringResource(setOptions.unavailableReason),
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        } else if (sets.isEmpty()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(vertical = Spacing.xs),
                horizontalArrangement = Arrangement.Center,
                verticalAlignment = Alignment.CenterVertically
            ) {
                AppPrimaryButton(
                    text = stringResource(R.string.loc_ex_add_set),
                    onClick = {
                        appViewModel.setScreenData(ScreenData.NewSet(workoutId, exercise.id))
                    },
                )
            }
        } else {
            if (setOptions.canAddRest || sets.any { it is RestSet }) {
                AppListFilterToggle(
                    label = stringResource(R.string.loc_scr_show_rests),
                    checked = showRest,
                    onCheckedChange = onShowRestChange,
                )
            }
            if (setOptions.calibration) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(vertical = 8.dp),
                    horizontalArrangement = Arrangement.Center,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        text = stringResource(R.string.loc_ex_waiting_for_calibration),
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
            }

            val displaySets = if (!showRest) sets.filter { it !is RestSet } else sets
            val tbdText = stringResource(R.string.loc_calibration_tbd)
            val restRowFormat = stringResource(R.string.loc_scr_rest_row)
            val distanceUnit = appViewModel.workoutStore.distanceUnit
            val previewItems = remember(
                displaySets,
                distanceUnit,
                exercise.runningPrescription,
                exercise.id,
                selectedEquipment?.id,
                tbdText,
                restRowFormat,
            ) {
                buildExerciseTemplatePreviewItems(
                    distanceUnit = distanceUnit,
                    sets = displaySets,
                    exercise = exercise,
                    equipment = selectedEquipment,
                    tbdText = tbdText,
                    restRowFormat = restRowFormat,
                )
            }
            val previewItemBySetId = remember(previewItems) { previewItems.associateBy { it.setId } }
            val tableHeader = remember(previewItems) {
                inferSetTableHeader(previewItems.flatMap { it.rows })
            }
            val headerColor = MaterialTheme.colorScheme.onSurfaceVariant

            if (displaySets.isNotEmpty()) {
                SetTableHeaderRow(header = tableHeader, headerColor = headerColor)
            }

            GenericSelectableList(
                it = null,
                items = displaySets,
                selectedItems = selectedSets,
                isSelectionModeActive = isSelectionModeActive,
                onItemClick = {
                    if (it is RestSet) {
                        appViewModel.setScreenData(
                            ScreenData.EditRestSet(workoutId, it, exercise.id)
                        )
                    } else if (it is RunningSet) {
                        appViewModel.setScreenData(ScreenData.EditExercise(workoutId, exercise.id))
                    } else {
                        appViewModel.setScreenData(
                            ScreenData.EditSet(workoutId, it, exercise.id)
                        )
                    }
                },
                onEnableSelection = onEnableSelection,
                onDisableSelection = onDisableSelection,
                onSelectionChange = { newSelection ->
                    onSelectedSetIdsChange(newSelection.map { it.id }.toSet())
                },
                onOrderChange = { newComponents ->
                    if (!showRest) return@GenericSelectableList
                    val adjustedComponents = ensureRestSeparatedBySets(newComponents)
                    onSetsReordered(adjustedComponents)
                },
                isDragDisabled = true,
                itemContent = { set, onItemClick, onItemLongClick ->
                    val bringIntoViewRequester = remember { BringIntoViewRequester() }
                    LaunchedEffect(pendingSetBringIntoViewId == set.id) {
                        if (pendingSetBringIntoViewId == set.id) {
                            bringIntoViewRequester.bringIntoView()
                            onPendingSetBringIntoViewConsumed()
                        }
                    }
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .bringIntoViewRequester(bringIntoViewRequester)
                    ) {
                        Column(
                            modifier = Modifier.fillMaxWidth(),
                            verticalArrangement = Arrangement.spacedBy(Spacing.sm),
                            horizontalAlignment = Alignment.CenterHorizontally
                        ) {
                            val previewItem = previewItemBySetId[set.id] ?: return@Column
                            SetPreviewItemCard(
                                item = previewItem,
                                header = tableHeader,
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .combinedClickable(
                                        onClick = onItemClick,
                                        onLongClick = onItemLongClick
                                    ),
                                enabled = exercise.enabled,
                            )
                            if (showRest && !isSelectionModeActive && set !is RestSet) {
                                val currentIndex = sets.indexOfFirst { it.id == set.id }
                                val isNotLast = currentIndex >= 0 && currentIndex < sets.size - 1
                                val nextItem = if (isNotLast) sets[currentIndex + 1] else null
                                val shouldShowButton = isNotLast && nextItem != null && nextItem !is RestSet

                                if (shouldShowButton) {
                                    Box(
                                        modifier = Modifier.fillMaxWidth(),
                                        contentAlignment = Alignment.Center
                                    ) {
                                        AppPrimaryOutlinedButton(
                                            text = stringResource(R.string.loc_ex_add_rest),
                                            onClick = {
                                                appViewModel.setScreenData(
                                                    ScreenData.InsertRestSetAfter(workoutId, exercise.id, set.id)
                                                )
                                            }
                                        )
                                    }
                                }
                            }
                        }
                    }
                },
                keySelector = { it.id }
            )

            Spacer(Modifier.height(Spacing.md))

            if (setOptions.unavailableReason != null) {
                Text(
                    text = stringResource(setOptions.unavailableReason),
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                if (setOptions.canAddRest) Spacer(Modifier.height(Spacing.md))
            }
            if (setOptions.canAddSet || setOptions.canAddRest) Row(
                modifier = Modifier.fillMaxSize(),
                horizontalArrangement = Arrangement.Center,
                verticalAlignment = Alignment.CenterVertically
            ) {
                GenericButtonWithMenu(
                    menuItems = buildList {
                        if (setOptions.canAddSet) add(MenuItem(stringResource(R.string.loc_ex_add_set)) {
                            appViewModel.setScreenData(ScreenData.NewSet(workoutId, exercise.id))
                        })
                        if (setOptions.canAddRest) add(MenuItem(
                            label = stringResource(R.string.loc_scr_rest_between_all_sets),
                            description = stringResource(R.string.loc_scr_rest_between_all_sets_hint)
                        ) {
                            appViewModel.setScreenData(ScreenData.NewRestSet(workoutId, exercise.id))
                        })
                    },
                    content = {
                        Icon(
                            imageVector = Icons.Filled.Add,
                            contentDescription = stringResource(R.string.loc_add_cd),
                            tint = MaterialTheme.colorScheme.background,
                        )
                    }
                )
            }
        }
    }
}
