package com.gabstra.myworkoutassistant.workout

import com.gabstra.myworkoutassistant.shared.workoutcomponents.formatReps
import android.annotation.SuppressLint
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.HapticsViewModel
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.MIN_ACTUAL_SET_REPS
import com.gabstra.myworkoutassistant.shared.sets.canIncreaseSetReps
import com.gabstra.myworkoutassistant.shared.sets.coerceActualSetReps
import com.gabstra.myworkoutassistant.shared.sets.setRepsAfterDelta
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.viewmodels.WorkoutViewModel
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlin.math.abs

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun WeightSetScreen(
    viewModel: WorkoutViewModel,
    hapticsViewModel: HapticsViewModel,
    modifier: Modifier,
    state: WorkoutState.Set,
    forceStopEditMode: Boolean,
    onEditModeEnabled: () -> Unit,
    onEditModeDisabled: () -> Unit,
    extraInfo: (@Composable (WorkoutState.Set) -> Unit)? = null,
    exerciseTitleComposable: @Composable () -> Unit,
    targetRepRange: String? = null,
    customComponentWrapper: @Composable (@Composable () -> Unit) -> Unit,
) {
    val context = LocalContext.current
    val exercise = remember(state.exerciseId) { viewModel.exercisesById[state.exerciseId]!! }

    val previousSetData = state.previousSetData as WeightSetData
    val historicalSetData = state.historicalSetData as? WeightSetData
    val comparisonSetData = (state.historicalSetData as? WeightSetData) ?: previousSetData
    val initialSetData = state.previousSetData as WeightSetData
    var currentSetData by remember(state.set.id, state.equipmentId) {
        mutableStateOf(state.currentSetData as WeightSetData)
    }

    val equipment = state.equipmentId?.let { viewModel.getEquipmentById(it) }
    val shouldLockCalibrationEdits = remember(state.isCalibrationSet) {
        state.isCalibrationSet
    }
    var availableWeights by remember(state.equipmentId) { mutableStateOf<Set<Double>>(emptySet()) }

    LaunchedEffect(equipment) {
        availableWeights = viewModel.getWeightByEquipment(equipment)
    }

    var closestWeight by remember(state.set.id) { mutableStateOf<Double?>(null) }
    var closestWeightIndex by remember(state.set.id) { mutableStateOf<Int?>(null) }
    var selectedWeightIndex by remember(state.set.id) { mutableStateOf<Int?>(null) }

    val cumulativeWeight = remember(currentSetData, equipment) {
        currentSetData.getWeight()
    }

    LaunchedEffect(availableWeights, cumulativeWeight) {
        withContext(Dispatchers.Default) {
            if (availableWeights.isEmpty()) return@withContext
            closestWeight = availableWeights.minByOrNull { abs(it - cumulativeWeight) }
            closestWeightIndex = availableWeights.indexOf(closestWeight)
            selectedWeightIndex = closestWeightIndex
        }
    }

    var isRepsInEditMode by remember { mutableStateOf(false) }
    var isWeightInEditMode by remember { mutableStateOf(false) }

    var lastInteractionTime by remember { mutableLongStateOf(System.currentTimeMillis()) }

    val updateInteractionTime = {
        lastInteractionTime = System.currentTimeMillis()
    }

    val isInEditMode = isRepsInEditMode || isWeightInEditMode

    val typography = MaterialTheme.typography
    val itemStyle = workoutValueStyle()

    LaunchedEffect(currentSetData) {
        state.currentSetData = currentSetData
    }

    LaunchedEffect(isInEditMode) {
        if (isInEditMode) {
            onEditModeEnabled()
            while (isInEditMode) {
                if (System.currentTimeMillis() - lastInteractionTime >= CONTROL_EDIT_INACTIVITY_TIMEOUT_MILLIS) {
                    isRepsInEditMode = false
                    isWeightInEditMode = false
                }
                delay(1000) // Check every second
            }
        } else {
            // Flush any pending plate recalculation when exiting edit mode
            viewModel.flushPlateRecalculation()
            onEditModeDisabled()
        }
    }

    var openDialogJob by remember { mutableStateOf<Job?>(null) }
    val coroutineScope = rememberCoroutineScope()

    var showWeightInfoDialog by remember { mutableStateOf(false) }

    fun startOpenDialogJob() {
        if( openDialogJob?.isActive == true) return
        openDialogJob?.cancel()
        openDialogJob = coroutineScope.launch {
            showWeightInfoDialog = true
            delay(5000L)
            showWeightInfoDialog = false
        }
    }

    LaunchedEffect(forceStopEditMode) {
        if (forceStopEditMode) {
            isRepsInEditMode = false
            isWeightInEditMode = false
        }
    }

    fun onMinusClick() {
        if (shouldLockCalibrationEdits) return
        updateInteractionTime()
        if (isRepsInEditMode && (currentSetData.actualReps > MIN_ACTUAL_SET_REPS)) {
            val newRep = setRepsAfterDelta(currentSetData.actualReps, -1)

            val newSetData = currentSetData.copy(
                actualReps = newRep
            )

            currentSetData = currentSetData.copy(
                actualReps = newSetData.actualReps,
                volume = newSetData.calculateVolume()
            )

            hapticsViewModel.doGentleVibration()
        }
        if (isWeightInEditMode) {
            selectedWeightIndex?.let {
                if (it > 0) {
                    selectedWeightIndex = it - 1

                    val newSetData = currentSetData.copy(
                        actualWeight = availableWeights.elementAt(selectedWeightIndex!!)
                    )

                    currentSetData = currentSetData.copy(
                        actualWeight = newSetData.actualWeight,
                        volume = newSetData.calculateVolume()
                    )
                    
                    // Schedule debounced plate recalculation
                    viewModel.schedulePlateRecalculation(newSetData.actualWeight)
                }
            }

            hapticsViewModel.doGentleVibration()
        }

    }

    fun onPlusClick() {
        if (shouldLockCalibrationEdits) return
        updateInteractionTime()
        if (isRepsInEditMode) {
            val newRep = setRepsAfterDelta(currentSetData.actualReps, 1)

            val newSetData = currentSetData.copy(
                actualReps = newRep
            )

            currentSetData = currentSetData.copy(
                actualReps = newSetData.actualReps,
                volume = newSetData.calculateVolume()
            )

            hapticsViewModel.doGentleVibration()
        }
        if (isWeightInEditMode) {
            selectedWeightIndex?.let {
                if (it < availableWeights.size - 1) {
                    selectedWeightIndex = it + 1

                    val newSetData = currentSetData.copy(
                        actualWeight = availableWeights.elementAt(selectedWeightIndex!!)
                    )

                    currentSetData = currentSetData.copy(
                        actualWeight = newSetData.actualWeight,
                        volume = newSetData.calculateVolume()
                    )
                    
                    // Schedule debounced plate recalculation
                    viewModel.schedulePlateRecalculation(newSetData.actualWeight)
                }
            }

            hapticsViewModel.doGentleVibration()
        }
    }

    @Composable
    fun RepsRow(modifier: Modifier = Modifier, style: TextStyle) {
        Row(
            modifier = modifier
                .combinedClickable(
                    onClick = {
                    },
                    onLongClick = {
                        if (forceStopEditMode) return@combinedClickable
                        if (shouldLockCalibrationEdits) return@combinedClickable

                        isRepsInEditMode = !isRepsInEditMode
                        updateInteractionTime()
                        isWeightInEditMode = false

                        hapticsViewModel.doGentleVibration()
                    },
                    onDoubleClick = {
                        if (shouldLockCalibrationEdits) return@combinedClickable
                        if (isRepsInEditMode) {
                            val newSetData = currentSetData.copy(
                                actualReps = coerceActualSetReps(comparisonSetData.actualReps),
                            )

                            currentSetData = currentSetData.copy(
                                actualReps = newSetData.actualReps,
                                volume = newSetData.calculateVolume()
                            )

                            hapticsViewModel.doHardVibrationTwice()
                        }
                    }
                ),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            ScalableText(
                modifier = Modifier.height(WorkoutValueHeight),
                text = viewModel.exercisesById[state.exerciseId].formatReps(currentSetData.actualReps),
                style = style,
                color = MaterialTheme.colorScheme.onBackground,
                textAlign = TextAlign.Center
            )
        }
    }

    @Composable
    fun WeightRow(modifier: Modifier = Modifier, style: TextStyle) {
        Row(
            modifier = modifier
                .combinedClickable(
                    onClick = {},
                    onLongClick = {
                        if (forceStopEditMode) return@combinedClickable
                        if (shouldLockCalibrationEdits) return@combinedClickable

                        isWeightInEditMode = !isWeightInEditMode
                        updateInteractionTime()
                        isRepsInEditMode = false

                        hapticsViewModel.doGentleVibration()
                    },
                    onDoubleClick = {
                        if (shouldLockCalibrationEdits) return@combinedClickable
                        if (isWeightInEditMode) {
                            val newSetData = currentSetData.copy(
                                actualWeight = comparisonSetData.actualWeight,
                            )

                            currentSetData = currentSetData.copy(
                                actualWeight = comparisonSetData.actualWeight,
                                volume = newSetData.calculateVolume()
                            )

                            hapticsViewModel.doHardVibrationTwice()
                        }
                    }
                ),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            val weightText = equipment!!.formatWeight(currentSetData.getWeight())

            ScalableText(
                modifier = Modifier.height(WorkoutValueHeight),
                text = weightText,
                style = style,
                color = MaterialTheme.colorScheme.onBackground,
                textAlign = TextAlign.Center
            )
        }
    }

    @SuppressLint("DefaultLocale")
    @Composable
    fun SetScreen(customModifier: Modifier) {
        Column (
            modifier = customModifier,
            verticalArrangement = Arrangement.Center
        ){
            historicalSetData?.let { historical ->
                Text(
                    modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp),
                    textAlign = TextAlign.Center,
                    text = stringResource(
                        R.string.loc_last_used,
                        equipment?.formatWeight(historical.actualWeight) ?: historical.actualWeight.toString(),
                        historical.actualReps
                    ),
                    style = MaterialTheme.typography.bodyLarge,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(
                    SET_VALUE_HORIZONTAL_SPACING,
                    Alignment.CenterHorizontally,
                ),
            ) {
                SetValueSection(
                    modifier = Modifier.weight(1f),
                    label = stringResource(R.string.loc_col_weight_kg),
                ) {
                    WeightRow(style = itemStyle)
                }
                SetValueSection(
                    modifier = Modifier.weight(1f),
                    label = stringResource(R.string.loc_col_reps),
                ) {
                    RepsRow(style = itemStyle)
                }
            }
        }
    }

    customComponentWrapper {
        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center,
            modifier = modifier
        ) {
            if (isRepsInEditMode || isWeightInEditMode) {
                ControlButtonsVertical(
                    modifier = Modifier
                        .fillMaxSize()
                        .clickable(
                            interactionSource = null,
                            indication = null
                        ) {
                            updateInteractionTime()
                        },
                    onMinusTap = { onMinusClick() },
                    onMinusLongPress = { onMinusClick() },
                    onPlusTap = { onPlusClick() },
                    onPlusLongPress = { onPlusClick() },
                    isMinusEnabled = if (isRepsInEditMode) currentSetData.actualReps > MIN_ACTUAL_SET_REPS else selectedWeightIndex?.let { it > 0 } == true,
                    isPlusEnabled = if (isRepsInEditMode) canIncreaseSetReps(currentSetData.actualReps) else selectedWeightIndex?.let { it < availableWeights.size - 1 } == true,
                    isResetEnabled = if (isRepsInEditMode) {
                        currentSetData.actualReps != initialSetData.actualReps
                    } else {
                        currentSetData.actualWeight != initialSetData.actualWeight
                    },
                    onCloseClick = {
                        isRepsInEditMode = false
                        isWeightInEditMode = false
                    },
                    onResetClick = {
                        val resetSetData = currentSetData.copy(
                            actualReps = if (isRepsInEditMode) initialSetData.actualReps else currentSetData.actualReps,
                            actualWeight = if (isWeightInEditMode) initialSetData.actualWeight else currentSetData.actualWeight,
                        )
                        currentSetData = resetSetData.copy(volume = resetSetData.calculateVolume())
                        if (isWeightInEditMode) {
                            viewModel.schedulePlateRecalculation(initialSetData.actualWeight)
                        }
                        updateInteractionTime()
                        hapticsViewModel.doGentleVibration()
                    },
                    content = {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(15.dp, Alignment.CenterHorizontally)
                        ) {
                            if (isWeightInEditMode) {
                                SetValueSection(
                                    modifier = Modifier.weight(1f),
                                    label = stringResource(R.string.loc_col_weight_kg),
                                ) {
                                    WeightRow(style = itemStyle)
                                }
                            }
                            if (isRepsInEditMode) {
                                SetValueSection(
                                    modifier = Modifier.weight(1f),
                                    label = stringResource(R.string.loc_col_reps),
                                ) {
                                    RepsRow(style = itemStyle)
                                }
                            }
                        }
                    }
                )

            } else {
                WorkoutFillColumn(modifier = Modifier.fillMaxSize()) {
                    exerciseTitleComposable()
                    Column(
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(12.dp),
                    ) {
    
                        if (extraInfo != null) {
                            //HorizontalDivider(modifier = Modifier.fillMaxWidth(), thickness = 1.dp)
                            extraInfo(state)
                        }
                        SetScreen(customModifier = Modifier)
                        targetRepRange?.let { TargetRepRangeLabel(it) }
                        ResolvedSetNotes(state.set, exercise)
                    }
                    Spacer(modifier = Modifier.height(0.dp))
                }
            }
        }
    }
}

