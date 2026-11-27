package com.gabstra.myworkoutassistant.composables.workout.pages

import com.gabstra.myworkoutassistant.composables.*

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.composables.TightNumericText
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.workout.rir.withRIR
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import kotlinx.coroutines.delay

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun CalibrationRirPage(
    modifier: Modifier = Modifier,
    viewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
    state: WorkoutState.CalibrationRIRSelection,
    onRIRConfirmed: (Double, Boolean) -> Unit,
    exerciseTitleComposable: @Composable () -> Unit,
    extraInfo: (@Composable (WorkoutState.CalibrationRIRSelection) -> Unit)? = null,
    backHandlerEnabled: Boolean = true,
) {
    val initialRIR = remember(state.currentSetData) {
        when (val setData = state.currentSetData) {
            is WeightSetData -> setData.calibrationRIR?.toInt() ?: 2
            is BodyWeightSetData -> setData.calibrationRIR?.toInt() ?: 2
            else -> 2
        }
    }
    var rirValue by remember { mutableIntStateOf(initialRIR) }
    var showPicker by remember { mutableStateOf(false) }
    var showConfirmDialog by remember { mutableStateOf(false) }
    var lastInteractionTime by remember { mutableLongStateOf(System.currentTimeMillis()) }
    
    val typography = MaterialTheme.typography
    val itemStyle = remember(typography) {
        typography.numeralSmall.copy(fontWeight = FontWeight.Medium)
    }
    val headerStyle = MaterialTheme.typography.bodyExtraSmall
    val rirValueDescription = stringResource(R.string.page_calibration_cd_rir_value)
    val confirmRirTitle = stringResource(R.string.page_calibration_confirm_rir_title)
    val confirmRirMessage = stringResource(R.string.page_calibration_confirm_rir_message)

    fun updateInteractionTime() {
        lastInteractionTime = System.currentTimeMillis()
    }
    
    fun onOpenPicker() {
        showPicker = true
        updateInteractionTime()
        hapticsViewModel.doGentleVibration()
    }
    
    fun onClosePicker() {
        showPicker = false
        updateInteractionTime()
    }
    
    fun onMinusClick() {
        updateInteractionTime()
        if (rirValue > 0) {
            rirValue--
            hapticsViewModel.doGentleVibration()
        }
    }
    
    fun onPlusClick() {
        updateInteractionTime()
        if (rirValue < 5) {
            rirValue++
            hapticsViewModel.doGentleVibration()
        }
    }
    
    fun onConfirmClick() {
        // RIR 0 can mean either 0 RIR or form breaks
        val formBreaks = rirValue == 0
        
        // Update set data with RIR
        val newSetData = when (val currentData = state.currentSetData) {
            is WeightSetData -> currentData.copy(calibrationRIR = rirValue.toDouble())
            is BodyWeightSetData -> currentData.copy(calibrationRIR = rirValue.toDouble())
            else -> currentData
        }
        state.currentSetData = newSetData
        
        onRIRConfirmed(rirValue.toDouble(), formBreaks)
        hapticsViewModel.doGentleVibration()
    }
    
    val rirText = if (rirValue >= 5) {
        "$rirValue+"
    } else {
        rirValue.toString()
    }
    
    // Auto-close picker after 5 seconds of inactivity
    LaunchedEffect(showPicker) {
        if (showPicker) {
            while (showPicker) {
                delay(1000) // Check every second
                if (System.currentTimeMillis() - lastInteractionTime > WEAR_CONTROL_EDIT_INACTIVITY_TIMEOUT_MILLIS) {
                    showPicker = false
                }
            }
        }
    }

    // Back button handler: single press opens dialog, closes picker if open
    CustomBackHandler(
        enabled = backHandlerEnabled,
        onPress = {
            hapticsViewModel.doGentleVibration()
        },
        onSinglePress = {
            if (showPicker) {
                onClosePicker()
            } else {
                showConfirmDialog = true
            }
        },
        onDoublePress = {
            // Double-press no longer used for confirmation
        }
    )
    
    @Composable
    fun RIRRow(modifier: Modifier = Modifier, style: TextStyle) {
        Row(
            modifier = modifier
                .heightIn(min = 40.dp)
                .semantics { contentDescription = rirValueDescription }
                .combinedClickable(
                    onClick = {
                        updateInteractionTime()
                    },
                    onLongClick = { onOpenPicker() }
                ),
            verticalAlignment = Alignment.Top,
        ) {
            Box(Modifier.fillMaxWidth().heightIn(min = 32.dp), contentAlignment = Alignment.Center) {
                TightNumericText(
                    modifier = Modifier.fillMaxWidth(),
                    text = rirText,
                    style = style,
                    color = MaterialTheme.colorScheme.onBackground,
                    textAlign = TextAlign.Center,
                )
            }
        }
    }
    
    Box(
        modifier = modifier.fillMaxSize(),
        contentAlignment = Alignment.TopCenter
    ) {
        if (showPicker) {
            // Picker state: only show ControlButtonsVertical
            ControlButtonsVertical(
                modifier = Modifier.fillMaxSize(),
                onMinusTap = { onMinusClick() },
                onMinusLongPress = { onMinusClick() },
                onPlusTap = { onPlusClick() },
                onPlusLongPress = { onPlusClick() },
                isResetEnabled = rirValue != initialRIR,
                onCloseClick = { onClosePicker() },
                onResetClick = {
                    rirValue = initialRIR
                    updateInteractionTime()
                    hapticsViewModel.doGentleVibration()
                },
            ) {
                SetValueSection(label = stringResource(R.string.page_calibration_label_rir), headerStyle = headerStyle) {
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .heightIn(min = 32.dp)
                            .combinedClickable(
                                onClick = {
                                    updateInteractionTime()
                                },
                                onLongClick = {
                                    onClosePicker()
                                },
                                onDoubleClick = {
                                }
                            ),
                        contentAlignment = Alignment.Center,
                    ) {
                        TightNumericText(
                            modifier = Modifier.fillMaxWidth(),
                            text = rirText,
                            style = itemStyle,
                            color = MaterialTheme.colorScheme.onBackground,
                            textAlign = TextAlign.Center,
                        )
                    }
                }
            }
        } else {
            // Initial state: show exercise info, header, and RIR value
            Column(
                modifier = Modifier
                    .fillMaxWidth(),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(5.dp, Alignment.Top)
            ) {
                exerciseTitleComposable()

                if (extraInfo != null) {
                    extraInfo(state)
                }

                // Header and RIR value matching Load's layout
                Box(
                    modifier = Modifier.fillMaxWidth(),
                    contentAlignment = Alignment.Center
                ) {
                    Column(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(2.5.dp, Alignment.Top)
                    ) {
                        Text(
                            text = stringResource(R.string.page_calibration_label_rir),
                            style = headerStyle,
                            textAlign = TextAlign.Center,
                            color = MaterialTheme.colorScheme.onBackground,
                        )
                        RIRRow(modifier = Modifier.fillMaxWidth(), style = itemStyle)
                    }
                }

                CalibrationInstructionText(text = stringResource(R.string.page_calibration_form_breaks))
            }
        }
    }

    CustomDialogYesOnLongPress(
        show = showConfirmDialog,
        title = confirmRirTitle,
        message = confirmRirMessage,
        handleYesClick = {
            hapticsViewModel.doGentleVibration()
            onConfirmClick()
            showConfirmDialog = false
        },
        handleNoClick = {
            hapticsViewModel.doGentleVibration()
            showConfirmDialog = false
        },
        closeTimerInMillis = 5000,
        handleOnAutomaticClose = {
            showConfirmDialog = false
        },
        onVisibilityChange = { isVisible ->
            if (isVisible) {
                viewModel.setDimming(false)
            } else {
                viewModel.reEvaluateDimmingForCurrentState()
            }
        }
    )
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun CalibrationRirPage(
    modifier: Modifier = Modifier,
    viewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
    state: WorkoutState.AutoRegulationRIRSelection,
    onRIRConfirmed: (Double, Boolean) -> Unit,
    exerciseTitleComposable: @Composable () -> Unit,
    backHandlerEnabled: Boolean = true,
) {
    val initialRIR = remember(state.currentSetData) {
        when (val setData = state.currentSetData) {
            is WeightSetData -> setData.autoRegulationRIR?.toInt() ?: 2
            is BodyWeightSetData -> setData.autoRegulationRIR?.toInt() ?: 2
            else -> 2
        }
    }
    var rirValue by remember { mutableIntStateOf(initialRIR) }
    var showPicker by remember { mutableStateOf(false) }
    var showConfirmDialog by remember { mutableStateOf(false) }
    var lastInteractionTime by remember { mutableLongStateOf(System.currentTimeMillis()) }

    val typography = MaterialTheme.typography
    val itemStyle = remember(typography) {
        typography.numeralSmall.copy(fontWeight = FontWeight.Medium)
    }
    val headerStyle = MaterialTheme.typography.bodyExtraSmall
    val rirValueDescription = stringResource(R.string.page_calibration_cd_rir_value)
    val confirmRirTitle = stringResource(R.string.page_calibration_confirm_rir_title)
    val confirmRirMessage = stringResource(R.string.page_calibration_confirm_rir_message)

    fun updateInteractionTime() {
        lastInteractionTime = System.currentTimeMillis()
    }

    fun onOpenPicker() {
        showPicker = true
        updateInteractionTime()
        hapticsViewModel.doGentleVibration()
    }

    fun onClosePicker() {
        showPicker = false
        updateInteractionTime()
    }

    fun onMinusClick() {
        updateInteractionTime()
        if (rirValue > 0) {
            rirValue--
            hapticsViewModel.doGentleVibration()
        }
    }

    fun onPlusClick() {
        updateInteractionTime()
        if (rirValue < 10) {
            rirValue++
            hapticsViewModel.doGentleVibration()
        }
    }

    fun onConfirmClick() {
        val formBreaks = rirValue == 0
        state.currentSetData = state.currentSetData.withRIR(rirValue.toDouble(), forAutoRegulation = true)
        onRIRConfirmed(rirValue.toDouble(), formBreaks)
        hapticsViewModel.doGentleVibration()
    }

    val rirText = if (rirValue >= 5) "$rirValue+" else rirValue.toString()

    LaunchedEffect(showPicker) {
        if (showPicker) {
            while (showPicker) {
                delay(1000)
                if (System.currentTimeMillis() - lastInteractionTime > WEAR_CONTROL_EDIT_INACTIVITY_TIMEOUT_MILLIS) {
                    showPicker = false
                }
            }
        }
    }

    CustomBackHandler(
        enabled = backHandlerEnabled,
        onPress = { hapticsViewModel.doGentleVibration() },
        onSinglePress = {
            if (showPicker) onClosePicker() else showConfirmDialog = true
        },
        onDoublePress = { }
    )

    @Composable
    fun RIRRow(modifier: Modifier = Modifier, style: TextStyle) {
        Row(
            modifier = modifier
                .heightIn(min = 40.dp)
                .semantics { contentDescription = rirValueDescription }
                .combinedClickable(
                    onClick = { updateInteractionTime() },
                    onLongClick = { onOpenPicker() }
                ),
            verticalAlignment = Alignment.Top,
        ) {
            Box(Modifier.fillMaxWidth().heightIn(min = 32.dp), contentAlignment = Alignment.Center) {
                TightNumericText(
                    modifier = Modifier.fillMaxWidth(),
                    text = rirText,
                    style = style,
                    color = MaterialTheme.colorScheme.onBackground,
                    textAlign = TextAlign.Center,
                )
            }
        }
    }

    Box(
        modifier = modifier.fillMaxSize(),
        contentAlignment = Alignment.TopCenter
    ) {
        if (showPicker) {
            ControlButtonsVertical(
                modifier = Modifier.fillMaxSize(),
                onMinusTap = { onMinusClick() },
                onMinusLongPress = { onMinusClick() },
                onPlusTap = { onPlusClick() },
                onPlusLongPress = { onPlusClick() },
                isResetEnabled = rirValue != initialRIR,
                onCloseClick = { onClosePicker() },
                onResetClick = {
                    rirValue = initialRIR
                    updateInteractionTime()
                    hapticsViewModel.doGentleVibration()
                },
            ) {
                SetValueSection(label = stringResource(R.string.page_calibration_label_rir_ar), headerStyle = headerStyle) {
                    Box(
                        modifier = Modifier.fillMaxWidth().heightIn(min = 32.dp).combinedClickable(
                            onClick = { updateInteractionTime() },
                            onLongClick = { onClosePicker() },
                            onDoubleClick = { }
                        ),
                        contentAlignment = Alignment.Center,
                    ) {
                        TightNumericText(
                            modifier = Modifier.fillMaxWidth(),
                            text = rirText,
                            style = itemStyle,
                            color = MaterialTheme.colorScheme.onBackground,
                            textAlign = TextAlign.Center,
                        )
                    }
                }
            }
        } else {
            Column(
                modifier = Modifier.fillMaxWidth(),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(5.dp, Alignment.Top)
            ) {
                exerciseTitleComposable()
                Box(
                    modifier = Modifier.fillMaxWidth(),
                    contentAlignment = Alignment.Center
                ) {
                    Column(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(2.5.dp, Alignment.Top)
                    ) {
                            Text(
                                text = stringResource(R.string.page_calibration_label_rir_ar),
                                style = headerStyle,
                                textAlign = TextAlign.Center,
                                color = MaterialTheme.colorScheme.onBackground,
                            )
                            RIRRow(modifier = Modifier.fillMaxWidth(), style = itemStyle)
                        }
                }
                CalibrationInstructionText(text = stringResource(R.string.page_calibration_form_breaks))
            }
        }
    }

    CustomDialogYesOnLongPress(
        show = showConfirmDialog,
        title = confirmRirTitle,
        message = confirmRirMessage,
        handleYesClick = {
            hapticsViewModel.doGentleVibration()
            onConfirmClick()
            showConfirmDialog = false
        },
        handleNoClick = {
            hapticsViewModel.doGentleVibration()
            showConfirmDialog = false
        },
        closeTimerInMillis = 5000,
        handleOnAutomaticClose = { showConfirmDialog = false },
        onVisibilityChange = { isVisible ->
            if (isVisible) {
                viewModel.setDimming(false)
            } else {
                viewModel.reEvaluateDimmingForCurrentState()
            }
        }
    )
}
