package com.gabstra.myworkoutassistant.composables

import android.content.Context
import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowDownward
import androidx.compose.material.icons.automirrored.filled.ArrowForward
import androidx.compose.material.icons.filled.ArrowUpward
import androidx.compose.material.icons.filled.Block
import androidx.compose.material.icons.filled.CheckBox
import androidx.compose.material.icons.filled.CheckBoxOutlineBlank
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.ChevronLeft
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.ContentCopy
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Edit
import androidx.compose.material3.BottomAppBar
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.IconButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.VerticalDivider
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.ConfirmationDialog
import com.gabstra.myworkoutassistant.shared.DisabledContentGray
import com.gabstra.myworkoutassistant.shared.Red
import com.gabstra.myworkoutassistant.shared.SetHistoryDao
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.workout.presentation.sessionDisplayName
import com.gabstra.myworkoutassistant.screens.recurringPrescriptionDisplayLabel
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryDao
import java.time.LocalDate
import com.gabstra.myworkoutassistant.shared.equipments.AccessoryEquipment
import com.gabstra.myworkoutassistant.shared.equipments.Barbell
import com.gabstra.myworkoutassistant.shared.equipments.CardioMachine
import com.gabstra.myworkoutassistant.shared.equipments.Dumbbells
import com.gabstra.myworkoutassistant.shared.equipments.EquipmentType
import com.gabstra.myworkoutassistant.shared.equipments.WeightLoadedEquipment
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import java.util.UUID

@Composable
fun WorkoutsBottomBar(
    selectedWorkouts: List<Workout>,
    activeWorkouts: List<Workout>,
    appViewModel: AppViewModel,
    workoutHistoryDao: WorkoutHistoryDao,
    setHistoryDao: SetHistoryDao,
    scope: CoroutineScope,
    context: Context,
    onSelectionChange: (List<Workout>) -> Unit,
    onSelectionModeChange: (Boolean) -> Unit,
    onShowMoveWorkoutDialogChange: (Boolean) -> Unit,
    onUpdateWorkoutsEnabledState: (Boolean) -> Unit,
    onGroupedWorkoutsHistoriesChange: (Map<java.time.LocalDate, List<WorkoutHistory>>?) -> Unit,
    onMoveWorkoutUp: () -> Unit,
    onMoveWorkoutDown: () -> Unit,
    isSelectionModeActive: Boolean,
    canManageRecurringSession: Boolean = false,
    onManageRecurringSession: () -> Unit = {},
) {
    val closeLabel = stringResource(R.string.common_close)
    val selectAllLabel = stringResource(R.string.loc_select_all)
    val deselectAllLabel = stringResource(R.string.loc_deselect_all)
    val deleteLabel = stringResource(R.string.common_delete)
    val cancelLabel = stringResource(R.string.common_cancel)
    val moveUpLabel = stringResource(R.string.workout_move_up_cd)
    val moveDownLabel = stringResource(R.string.workout_move_down_cd)
    if (isSelectionModeActive) {
        var showDeleteConfirmation by remember(selectedWorkouts) { mutableStateOf(false) }
        Column {
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
            BottomAppBar(
                contentPadding = PaddingValues(0.dp),
                containerColor = Color.Transparent,
                actions = {
                    val scrollState = rememberScrollState()
                    val canScrollForward by remember {
                        derivedStateOf { scrollState.canScrollForward }
                    }
                    val canScrollBackward by remember {
                        derivedStateOf { scrollState.canScrollBackward }
                    }
                    val density = LocalDensity.current

                    Box(modifier = Modifier.fillMaxSize()) {
                        Row(
                            modifier = Modifier
                                .fillMaxSize()
                                .horizontalScroll(scrollState),
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            verticalAlignment = Alignment.Top
                        ) {
                                Column(
                                    horizontalAlignment = Alignment.CenterHorizontally,
                                    modifier = Modifier.width(56.dp)
                                ) {
                                    IconButton(onClick = {
                                        onSelectionChange(emptyList())
                                        onSelectionModeChange(false)
                                    }) {
                                        Icon(
                                            imageVector = Icons.Default.Close,
                                            contentDescription = closeLabel,
                                            tint = Red
                                        )
                                    }
                                    Text(
                                        closeLabel,
                                        style = MaterialTheme.typography.labelSmall,
                                        textAlign = TextAlign.Center,
                                        maxLines = 2,
                                        modifier = Modifier.heightIn(min = 0.dp)
                                    )
                                }
                                Column(
                                    horizontalAlignment = Alignment.CenterHorizontally,
                                    modifier = Modifier.width(56.dp)
                                ) {
                                    IconButton(onClick = {
                                        onSelectionChange(activeWorkouts)
                                    }) {
                                        Icon(
                                            imageVector = Icons.Filled.CheckBox,
                                            contentDescription = selectAllLabel,
                                            tint = MaterialTheme.colorScheme.onBackground
                                        )
                                    }
                                    Text(
                                        selectAllLabel,
                                        style = MaterialTheme.typography.labelSmall,
                                        textAlign = TextAlign.Center,
                                        maxLines = 2,
                                        modifier = Modifier.heightIn(min = 0.dp)
                                    )
                                }
                                Column(
                                    horizontalAlignment = Alignment.CenterHorizontally,
                                    modifier = Modifier.width(56.dp)
                                ) {
                                    IconButton(onClick = {
                                        onSelectionChange(emptyList())
                                    }) {
                                        Icon(
                                            imageVector = Icons.Filled.CheckBoxOutlineBlank,
                                            contentDescription = deselectAllLabel,
                                            tint = MaterialTheme.colorScheme.onBackground
                                        )
                                    }
                                    Text(
                                        deselectAllLabel,
                                        style = MaterialTheme.typography.labelSmall,
                                        textAlign = TextAlign.Center,
                                        maxLines = 2,
                                        modifier = Modifier.heightIn(min = 0.dp)
                                    )
                                }
                                if (canManageRecurringSession) {
                                    Column(
                                        horizontalAlignment = Alignment.CenterHorizontally,
                                        modifier = Modifier.width(76.dp)
                                    ) {
                                        IconButton(
                                            onClick = onManageRecurringSession,
                                            modifier = Modifier.testTag("manage_recurring_session"),
                                        ) {
                                            Icon(
                                                imageVector = Icons.Default.Edit,
                                                contentDescription = stringResource(R.string.loc_manage_prescriptions),
                                                tint = MaterialTheme.colorScheme.onBackground,
                                            )
                                        }
                                        Text(
                                            stringResource(R.string.loc_manage_prescriptions),
                                            style = MaterialTheme.typography.labelSmall,
                                            textAlign = TextAlign.Center,
                                            maxLines = 2,
                                            modifier = Modifier.heightIn(min = 0.dp),
                                        )
                                    }
                                }
                                val selectedIndexInActive = if (selectedWorkouts.size == 1 && activeWorkouts.isNotEmpty()) {
                                    activeWorkouts.indexOfFirst { it.id == selectedWorkouts.first().id }
                                } else -1
                                Column(
                                    horizontalAlignment = Alignment.CenterHorizontally,
                                    modifier = Modifier.width(56.dp)
                                ) {
                                    IconButton(
                                        enabled = selectedWorkouts.size == 1 && selectedIndexInActive > 0,
                                        onClick = onMoveWorkoutUp,
                                        colors = IconButtonDefaults.iconButtonColors(
                                            contentColor = MaterialTheme.colorScheme.onBackground,
                                            disabledContentColor = DisabledContentGray
                                        )
                                    ) {
                                        Icon(
                                            imageVector = Icons.Filled.ArrowUpward,
                                            contentDescription = moveUpLabel,
                                            tint = MaterialTheme.colorScheme.onBackground
                                        )
                                    }
                                    Text(
                                        moveUpLabel,
                                        style = MaterialTheme.typography.labelSmall,
                                        textAlign = TextAlign.Center,
                                        maxLines = 2,
                                        modifier = Modifier.heightIn(min = 0.dp)
                                    )
                                }
                                Column(
                                    horizontalAlignment = Alignment.CenterHorizontally,
                                    modifier = Modifier.width(56.dp)
                                ) {
                                    IconButton(
                                        enabled = selectedWorkouts.size == 1 && selectedIndexInActive in 0 until activeWorkouts.size - 1,
                                        onClick = onMoveWorkoutDown,
                                        colors = IconButtonDefaults.iconButtonColors(
                                            contentColor = MaterialTheme.colorScheme.onBackground,
                                            disabledContentColor = DisabledContentGray
                                        )
                                    ) {
                                        Icon(
                                            imageVector = Icons.Filled.ArrowDownward,
                                            contentDescription = moveDownLabel,
                                            tint = MaterialTheme.colorScheme.onBackground
                                        )
                                    }
                                    Text(
                                        moveDownLabel,
                                        style = MaterialTheme.typography.labelSmall,
                                        textAlign = TextAlign.Center,
                                        maxLines = 2,
                                        modifier = Modifier.heightIn(min = 0.dp)
                                    )
                                }
                                Box(
                                    modifier = Modifier.fillMaxHeight(),
                                    contentAlignment = Alignment.Center
                                ) {
                                    VerticalDivider(
                                        modifier = Modifier.height(48.dp),
                                        color = MaterialTheme.colorScheme.outlineVariant
                                    )
                                }
                                Column(
                                    horizontalAlignment = Alignment.CenterHorizontally,
                                    modifier = Modifier.width(56.dp)
                                ) {
                                    IconButton(
                                        onClick = {
                                            showDeleteConfirmation = true
                                        }
                                    ) {
                                        Icon(
                                            imageVector = Icons.Default.Delete,
                                            contentDescription = deleteLabel,
                                            tint = MaterialTheme.colorScheme.onBackground
                                        )
                                    }
                                    Text(
                                        deleteLabel,
                                        style = MaterialTheme.typography.labelSmall,
                                        textAlign = TextAlign.Center,
                                        maxLines = 2,
                                        modifier = Modifier.heightIn(min = 0.dp)
                                    )
                                }
                                Column(
                                    horizontalAlignment = Alignment.CenterHorizontally,
                                    modifier = Modifier.width(56.dp)
                                ) {
                                    IconButton(
                                        onClick = {
                                            onUpdateWorkoutsEnabledState(true)
                                        },
                                        colors = IconButtonDefaults.iconButtonColors(
                                            contentColor = MaterialTheme.colorScheme.onBackground,
                                            disabledContentColor = DisabledContentGray
                                        )
                                    ) {
                                        Icon(
                                            imageVector = Icons.Filled.CheckCircle,
                                            contentDescription = stringResource(R.string.loc_enable),
                                        )
                                    }
                                    Text(
                                        stringResource(R.string.loc_enable),
                                        style = MaterialTheme.typography.labelSmall,
                                        textAlign = TextAlign.Center,
                                        maxLines = 2,
                                        modifier = Modifier.heightIn(min = 0.dp)
                                    )
                                }
                                Column(
                                    horizontalAlignment = Alignment.CenterHorizontally,
                                    modifier = Modifier.width(56.dp)
                                ) {
                                    IconButton(
                                        onClick = {
                                            onUpdateWorkoutsEnabledState(false)
                                        },
                                        colors = IconButtonDefaults.iconButtonColors(
                                            contentColor = MaterialTheme.colorScheme.onBackground,
                                            disabledContentColor = DisabledContentGray
                                        )
                                    ) {
                                        Icon(
                                            imageVector = Icons.Filled.Block,
                                            contentDescription = stringResource(R.string.loc_disable),
                                        )
                                    }
                                    Text(
                                        stringResource(R.string.loc_disable),
                                        style = MaterialTheme.typography.labelSmall,
                                        textAlign = TextAlign.Center,
                                        maxLines = 2,
                                        modifier = Modifier.heightIn(min = 0.dp)
                                    )
                                }
                                Column(
                                    horizontalAlignment = Alignment.CenterHorizontally,
                                    modifier = Modifier.width(56.dp)
                                ) {
                                    IconButton(
                                        onClick = {
                                            onShowMoveWorkoutDialogChange(true)
                                        }
                                    ) {
                                        Icon(
                                            imageVector = Icons.AutoMirrored.Filled.ArrowForward,
                                            contentDescription = stringResource(R.string.loc_move),
                                            tint = MaterialTheme.colorScheme.onBackground
                                        )
                                    }
                                    Text(
                                        stringResource(R.string.loc_move),
                                        style = MaterialTheme.typography.labelSmall,
                                        textAlign = TextAlign.Center,
                                        maxLines = 2,
                                        modifier = Modifier.heightIn(min = 0.dp)
                                    )
                                }
                        }

                        // Right side chevron
                        if (canScrollForward) {
                                Box(
                                    modifier = Modifier
                                        .fillMaxHeight()
                                        .background(
                                            brush = Brush.horizontalGradient(
                                                colors = listOf(Color.Transparent, Color.Black),
                                                startX = 0f,
                                                endX = with(density) { 32.dp.toPx() }
                                            )
                                        )
                                        .padding(horizontal = 4.dp)
                                        .align(Alignment.CenterEnd),
                                    contentAlignment = Alignment.Center
                                ) {
                                    Icon(
                                        imageVector = Icons.Filled.ChevronRight,
                                        contentDescription = stringResource(R.string.loc_scroll_right),
                                        tint = MaterialTheme.colorScheme.onBackground
                                    )
                                }
                        }

                        // Left side chevron
                        if (canScrollBackward) {
                                Box(
                                    modifier = Modifier
                                        .fillMaxHeight()
                                        .background(
                                            brush = Brush.horizontalGradient(
                                                colors = listOf(Color.Black, Color.Transparent),
                                                startX = 0f,
                                                endX = with(density) { 32.dp.toPx() }
                                            )
                                        )
                                        .padding(horizontal = 4.dp)
                                        .align(Alignment.CenterStart),
                                    contentAlignment = Alignment.Center
                                ) {
                                    Icon(
                                        imageVector = Icons.Filled.ChevronLeft,
                                        contentDescription = stringResource(R.string.loc_scroll_left),
                                        tint = MaterialTheme.colorScheme.onBackground
                                    )
                                }
                        }
                    }
                }
            )
            ConfirmationDialog(
                show = showDeleteConfirmation,
                title = if (selectedWorkouts.size == 1) {
                    val selected = selectedWorkouts.single()
                    val label = if (selected.recurringSessionId == null) selected.name else {
                        val prescription = recurringPrescriptionDisplayLabel(selected, stringResource(R.string.prescription))
                        stringResource(R.string.history_prescription_line, selected.sessionDisplayName(), prescription)
                    }
                    stringResource(R.string.loc_delete_named, label)
                } else if (selectedWorkouts.all { it.recurringSessionId != null }) {
                    stringResource(R.string.delete_prescription_count, selectedWorkouts.size)
                } else {
                    stringResource(R.string.loc_delete_workouts, selectedWorkouts.size)
                },
                message = if (selectedWorkouts.all { it.recurringSessionId != null }) {
                    stringResource(R.string.remove_prescriptions_keep_history)
                } else if (selectedWorkouts.any { it.recurringSessionId != null }) {
                    stringResource(R.string.delete_prescriptions_message)
                } else if (selectedWorkouts.size == 1) {
                    stringResource(R.string.loc_delete_workout_message)
                } else {
                    stringResource(R.string.loc_delete_workouts_message)
                },
                confirmText = deleteLabel,
                isDestructive = true,
                onConfirm = {
                    val deleting = selectedWorkouts.toList()
                    val recurringGlobals = appViewModel.workouts.filter { it.recurringSessionId != null }
                        .mapTo(mutableSetOf()) { it.globalId }
                    appViewModel.deleteWorkouts(deleting.map { it.id }.toSet())
                    appViewModel.scheduleWorkoutSave(context)
                    scope.launch(Dispatchers.IO) {
                        for (workout in deleting.filterNot { it.globalId in recurringGlobals }) {
                            val workoutHistories =
                                workoutHistoryDao.getWorkoutsByWorkoutId(workout.id)
                            for (workoutHistory in workoutHistories) {
                                setHistoryDao.deleteByWorkoutHistoryId(workoutHistory.id)
                            }
                            workoutHistoryDao.deleteWorkoutHistoriesForWorkoutsWithTombstones(listOf(workout.id))
                        }
                        appViewModel.scheduleHistorySync(context)
                        val groupedHistories =
                            workoutHistoryDao.getAllWorkoutHistories()
                                .groupBy { it.date }
                        onGroupedWorkoutsHistoriesChange(groupedHistories)
                    }
                    onSelectionChange(emptyList())
                    onSelectionModeChange(false)
                    showDeleteConfirmation = false
                },
                onDismiss = { showDeleteConfirmation = false }
            )
        }
    }
}

@Composable
fun AccessoriesBottomBar(
    selectedAccessories: List<AccessoryEquipment>,
    accessories: List<AccessoryEquipment>,
    appViewModel: AppViewModel,
    context: Context,
    onSelectionChange: (List<AccessoryEquipment>) -> Unit,
    onSelectionModeChange: (Boolean) -> Unit,
    isSelectionModeActive: Boolean
) {
    val cancelSelectionLabel = stringResource(R.string.loc_cancel_selection)
    val selectAllLabel = stringResource(R.string.loc_select_all)
    val deselectAllLabel = stringResource(R.string.loc_deselect_all)
    val deleteLabel = stringResource(R.string.common_delete)
    val cancelLabel = stringResource(R.string.common_cancel)
    if (isSelectionModeActive) {
        var showDeleteConfirmation by remember { mutableStateOf(false) }
        val accessoryToDelete = selectedAccessories.singleOrNull()
        val deleteMessage = buildAccessoryDeleteConfirmationMessage(
            selectedAccessories = selectedAccessories,
            workouts = appViewModel.workouts
        )
        Column {
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
            BottomAppBar(
                contentPadding = PaddingValues(0.dp),
                containerColor = Color.Transparent,
                actions = {
                    Row(
                        modifier = Modifier.fillMaxSize(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalAlignment = Alignment.Top
                    ) {
                        Column(
                            horizontalAlignment = Alignment.CenterHorizontally,
                            modifier = Modifier.width(56.dp)
                        ) {
                            IconButton(onClick = {
                                onSelectionChange(emptyList())
                                onSelectionModeChange(false)
                            }) {
                                Icon(
                                    imageVector = Icons.Default.Close,
                                    contentDescription = cancelSelectionLabel,
                                    tint = MaterialTheme.colorScheme.onBackground
                                )
                            }
                            Text(
                                cancelSelectionLabel,
                                style = MaterialTheme.typography.labelSmall,
                                textAlign = TextAlign.Center
                            )
                        }
                        Column(
                            horizontalAlignment = Alignment.CenterHorizontally,
                            modifier = Modifier.width(56.dp)
                        ) {
                            IconButton(onClick = {
                                onSelectionChange(accessories)
                            }) {
                                Icon(
                                    imageVector = Icons.Filled.CheckBox,
                                    contentDescription = selectAllLabel,
                                    tint = MaterialTheme.colorScheme.onBackground
                                )
                            }
                            Text(
                                selectAllLabel,
                                style = MaterialTheme.typography.labelSmall,
                                textAlign = TextAlign.Center
                            )
                        }
                        Column(
                            horizontalAlignment = Alignment.CenterHorizontally,
                            modifier = Modifier.width(56.dp)
                        ) {
                            IconButton(onClick = {
                                onSelectionChange(emptyList())
                            }) {
                                Icon(
                                    imageVector = Icons.Filled.CheckBoxOutlineBlank,
                                    contentDescription = deselectAllLabel,
                                    tint = MaterialTheme.colorScheme.onBackground
                                )
                            }
                            Text(
                                deselectAllLabel,
                                style = MaterialTheme.typography.labelSmall,
                                textAlign = TextAlign.Center
                            )
                        }
                        Box(
                            modifier = Modifier.fillMaxHeight(),
                            contentAlignment = Alignment.Center
                        ) {
                            VerticalDivider(
                                modifier = Modifier.height(48.dp),
                                color = MaterialTheme.colorScheme.outlineVariant
                            )
                        }
                        Column(
                            horizontalAlignment = Alignment.CenterHorizontally,
                            modifier = Modifier.width(56.dp)
                        ) {
                            IconButton(
                                enabled = accessoryToDelete != null,
                                onClick = {
                                showDeleteConfirmation = true
                            }) {
                                Icon(
                                    imageVector = Icons.Default.Delete,
                                    contentDescription = deleteLabel,
                                    tint = MaterialTheme.colorScheme.onBackground
                                )
                            }
                            Text(
                                deleteLabel,
                                style = MaterialTheme.typography.labelSmall,
                                textAlign = TextAlign.Center
                            )
                        }
                    }
                }
            )
            if (showDeleteConfirmation) {
                StandardDialog(
                    onDismissRequest = { showDeleteConfirmation = false },
                    title = accessoryToDelete?.let {
                        stringResource(R.string.loc_delete_accessory_named, it.name)
                    } ?: stringResource(R.string.loc_delete_accessory),
                    body = {
                        Text(
                            text = deleteMessage,
                            style = MaterialTheme.typography.bodyMedium
                        )
                    },
                    confirmText = deleteLabel,
                    onConfirm = {
                        val selectedAccessory = accessoryToDelete ?: return@StandardDialog
                        val newAccessories = accessories.filter { item ->
                            item.id != selectedAccessory.id
                        }
                        appViewModel.updateAccessoryEquipments(newAccessories)
                        onSelectionChange(emptyList())
                        onSelectionModeChange(false)
                        showDeleteConfirmation = false
                    },
                    dismissText = cancelLabel,
                    onDismissButton = {
                        showDeleteConfirmation = false
                    }
                )
            }
        }
    }
}

@Composable
fun EquipmentsBottomBar(
    selectedEquipments: List<WeightLoadedEquipment>,
    equipments: List<WeightLoadedEquipment>,
    appViewModel: AppViewModel,
    context: Context,
    onSelectionChange: (List<WeightLoadedEquipment>) -> Unit,
    onSelectionModeChange: (Boolean) -> Unit,
    isSelectionModeActive: Boolean
) {
    val closeLabel = stringResource(R.string.common_close)
    val selectAllLabel = stringResource(R.string.loc_select_all)
    val deselectAllLabel = stringResource(R.string.loc_deselect_all)
    val deleteLabel = stringResource(R.string.common_delete)
    val cancelLabel = stringResource(R.string.common_cancel)
    val copyLabel = stringResource(R.string.loc_copy)
    val copySuffix = stringResource(R.string.loc_copy_suffix)
    if (isSelectionModeActive) {
        var showDeleteConfirmation by remember { mutableStateOf(false) }
        val equipmentToDelete = selectedEquipments.singleOrNull()
        val deleteMessage = buildEquipmentDeleteConfirmationMessage(
            selectedEquipments = selectedEquipments,
            workouts = appViewModel.workouts
        )
        Column {
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
            BottomAppBar(
                contentPadding = PaddingValues(0.dp),
                containerColor = Color.Transparent,
                actions = {
                    Row(
                        modifier = Modifier.fillMaxSize(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalAlignment = Alignment.Top
                    ) {
                        Column(
                            horizontalAlignment = Alignment.CenterHorizontally,
                            modifier = Modifier.width(56.dp)
                        ) {
                            IconButton(onClick = {
                                onSelectionChange(emptyList())
                                onSelectionModeChange(false)
                            }) {
                                Icon(
                                    imageVector = Icons.Default.Close,
                                    contentDescription = closeLabel,
                                    tint = Red
                                )
                            }
                            Text(
                                closeLabel,
                                style = MaterialTheme.typography.labelSmall,
                                textAlign = TextAlign.Center
                            )
                        }
                        Column(
                            horizontalAlignment = Alignment.CenterHorizontally,
                            modifier = Modifier.width(56.dp)
                        ) {
                            IconButton(onClick = {
                                onSelectionChange(equipments)
                            }) {
                                Icon(
                                    imageVector = Icons.Filled.CheckBox,
                                    contentDescription = selectAllLabel,
                                    tint = MaterialTheme.colorScheme.onBackground
                                )
                            }
                            Text(
                                selectAllLabel,
                                style = MaterialTheme.typography.labelSmall,
                                textAlign = TextAlign.Center
                            )
                        }
                        Column(
                            horizontalAlignment = Alignment.CenterHorizontally,
                            modifier = Modifier.width(56.dp)
                        ) {
                            IconButton(onClick = {
                                onSelectionChange(emptyList())
                            }) {
                                Icon(
                                    imageVector = Icons.Filled.CheckBoxOutlineBlank,
                                    contentDescription = deselectAllLabel,
                                    tint = MaterialTheme.colorScheme.onBackground
                                )
                            }
                            Text(
                                deselectAllLabel,
                                style = MaterialTheme.typography.labelSmall,
                                textAlign = TextAlign.Center
                            )
                        }
                        Box(
                            modifier = Modifier.fillMaxHeight(),
                            contentAlignment = Alignment.Center
                        ) {
                            VerticalDivider(
                                modifier = Modifier.height(48.dp),
                                color = MaterialTheme.colorScheme.outlineVariant
                            )
                        }
                        Column(
                            horizontalAlignment = Alignment.CenterHorizontally,
                            modifier = Modifier.width(56.dp)
                        ) {
                            IconButton(onClick = {
                                val newEquipments = selectedEquipments.map { it ->
                                    when (it.type) {
                                        EquipmentType.GENERIC -> throw NotImplementedError()
                                        EquipmentType.BARBELL -> Barbell(
                                            id = UUID.randomUUID(),
                                            name = it.name + copySuffix,
                                            availablePlates = (it as Barbell).availablePlates,
                                            sleeveLength = it.sleeveLength,
                                            barWeight = it.barWeight
                                        )
                                        EquipmentType.DUMBBELLS -> Dumbbells(
                                            UUID.randomUUID(),
                                            it.name + copySuffix,
                                            (it as Dumbbells).availableDumbbells,
                                            it.extraWeights,
                                            it.maxExtraWeightsPerLoadingPoint
                                        )
                                        EquipmentType.DUMBBELL -> throw NotImplementedError("Dumbbell equipment copying not yet implemented")
                                        EquipmentType.PLATELOADEDCABLE -> throw NotImplementedError("PlateLoadedCable equipment copying not yet implemented")
                                        EquipmentType.WEIGHTVEST -> throw NotImplementedError("WeightVest equipment copying not yet implemented")
                                        EquipmentType.MACHINE -> throw NotImplementedError("Machine equipment copying not yet implemented")
                                        EquipmentType.CARDIO_MACHINE -> CardioMachine(
                                            id = UUID.randomUUID(),
                                            name = it.name + copySuffix
                                        )
                                        EquipmentType.IRONNECK -> throw NotImplementedError("IronNeck equipment copying not yet implemented")
                                        EquipmentType.ACCESSORY -> throw IllegalArgumentException("Accessories cannot be copied here")
                                    }
                                }

                                val newTotalEquipments = equipments + newEquipments

                                appViewModel.updateEquipments(newTotalEquipments)
                                onSelectionModeChange(false)
                            }) {
                                Icon(
                                    imageVector = Icons.Default.ContentCopy,
                                    contentDescription = copyLabel,
                                    tint = MaterialTheme.colorScheme.onBackground
                                )
                            }
                            Text(
                                copyLabel,
                                style = MaterialTheme.typography.labelSmall,
                                textAlign = TextAlign.Center
                            )
                        }
                        Column(
                            horizontalAlignment = Alignment.CenterHorizontally,
                            modifier = Modifier.width(56.dp)
                        ) {
                            IconButton(
                                enabled = equipmentToDelete != null,
                                onClick = {
                                showDeleteConfirmation = true
                            }) {
                                Icon(
                                    imageVector = Icons.Default.Delete,
                                    contentDescription = deleteLabel,
                                    tint = MaterialTheme.colorScheme.onBackground
                                )
                            }
                            Text(
                                deleteLabel,
                                style = MaterialTheme.typography.labelSmall,
                                textAlign = TextAlign.Center
                            )
                        }
                    }
                }
            )
            if (showDeleteConfirmation) {
                StandardDialog(
                    onDismissRequest = { showDeleteConfirmation = false },
                    title = equipmentToDelete?.let {
                        stringResource(R.string.loc_delete_equipment_named, it.name)
                    } ?: stringResource(R.string.loc_delete_equipment),
                    body = {
                        Text(
                            text = deleteMessage,
                            style = MaterialTheme.typography.bodyMedium
                        )
                    },
                    confirmText = deleteLabel,
                    onConfirm = {
                        val selectedEquipment = equipmentToDelete ?: return@StandardDialog
                        val newEquipments = equipments.filter { item ->
                            item.id != selectedEquipment.id
                        }
                        appViewModel.updateEquipments(newEquipments)
                        onSelectionChange(emptyList())
                        onSelectionModeChange(false)
                        showDeleteConfirmation = false
                    },
                    dismissText = cancelLabel,
                    onDismissButton = {
                        showDeleteConfirmation = false
                    }
                )
            }
        }
    }
}

private data class ExerciseUsage(
    val workoutName: String,
    val exerciseName: String
)

@Composable
private fun buildAccessoryDeleteConfirmationMessage(
    selectedAccessories: List<AccessoryEquipment>,
    workouts: List<Workout>
): String {
    val usageLines = selectedAccessories.mapNotNull { accessory ->
        val usages = findAccessoryUsages(workouts, accessory.id)
            .distinct()
            .sortedWith(compareBy({ it.workoutName }, { it.exerciseName }))
        if (usages.isEmpty()) {
            null
        } else {
            formatUsageLine(usages)
        }
    }

    val usageText = if (usageLines.isEmpty()) {
        stringResource(R.string.loc_not_used_in_any_workout)
    } else {
        stringResource(R.string.loc_used_by, usageLines.joinToString("\n"))
    }

    return usageText
}

@Composable
private fun buildEquipmentDeleteConfirmationMessage(
    selectedEquipments: List<WeightLoadedEquipment>,
    workouts: List<Workout>
): String {
    val usageLines = selectedEquipments.mapNotNull { equipment ->
        val usages = findEquipmentUsages(workouts, equipment.id)
            .distinct()
            .sortedWith(compareBy({ it.workoutName }, { it.exerciseName }))
        if (usages.isEmpty()) {
            null
        } else {
            formatUsageLine(usages)
        }
    }

    val usageText = if (usageLines.isEmpty()) {
        stringResource(R.string.loc_not_used_in_any_workout)
    } else {
        stringResource(R.string.loc_used_by, usageLines.joinToString("\n"))
    }

    return usageText
}

private fun formatUsageLine(usages: List<ExerciseUsage>): String {
    val usageEntries = usages.joinToString("\n") { usage ->
        "    - ${usage.workoutName} > ${usage.exerciseName}"
    }
    return usageEntries
}

private fun findEquipmentUsages(workouts: List<Workout>, equipmentId: UUID): List<ExerciseUsage> {
    return workouts.flatMap { workout ->
        workout.workoutComponents.flatMap { component ->
            when (component) {
                is Exercise -> {
                    if (component.equipmentId == equipmentId) {
                        listOf(ExerciseUsage(workout.name, component.name))
                    } else {
                        emptyList()
                    }
                }
                is Superset -> {
                    component.exercises.filter { it.equipmentId == equipmentId }
                        .map { ExerciseUsage(workout.name, it.name) }
                }
                else -> emptyList()
            }
        }
    }
}

private fun findAccessoryUsages(workouts: List<Workout>, accessoryId: UUID): List<ExerciseUsage> {
    return workouts.flatMap { workout ->
        workout.workoutComponents.flatMap { component ->
            when (component) {
                is Exercise -> {
                    if (component.requiredAccessoryEquipmentIds?.contains(accessoryId) == true) {
                        listOf(ExerciseUsage(workout.name, component.name))
                    } else {
                        emptyList()
                    }
                }
                is Superset -> {
                    component.exercises.filter {
                        it.requiredAccessoryEquipmentIds?.contains(accessoryId) == true
                    }.map { ExerciseUsage(workout.name, it.name) }
                }
                else -> emptyList()
            }
        }
    }
}
