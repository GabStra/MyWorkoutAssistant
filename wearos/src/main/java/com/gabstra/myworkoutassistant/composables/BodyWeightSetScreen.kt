package com.gabstra.myworkoutassistant.composables

import android.annotation.SuppressLint
import android.util.Log
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.Warning
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.onClick
import androidx.compose.ui.semantics.onLongClick
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import com.gabstra.myworkoutassistant.shared.sets.coerceActualSetReps
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.wear.compose.material3.Icon
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.shared.Red
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.utils.PlateauReasonFormatter
import com.gabstra.myworkoutassistant.shared.utils.SimpleSet
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import java.time.Duration
import java.time.LocalDateTime
import java.time.temporal.ChronoUnit

private const val TAG = "BodyWeightSetScreen"
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun BodyWeightSetScreen(
    viewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
    modifier: Modifier,
    state: WorkoutState.Set,
    forceStopEditMode: Boolean,
    onEditModeEnabled : () -> Unit,
    onEditModeDisabled: () -> Unit,
    extraInfo: (@Composable (WorkoutState.Set) -> Unit)? = null,
    exerciseTitleComposable:  @Composable () -> Unit,
    targetRepRange: String? = null,
    reserveCueSpace: Boolean = false,
    customComponentWrapper: @Composable (@Composable () -> Unit) -> Unit,
) {
    val context = LocalContext.current
    val resources = LocalResources.current
    val bodyWeightSetScreenDescription = stringResource(R.string.components_semantics_body_weight_set_screen)

    val previousSetData = state.previousSetData as BodyWeightSetData
    val historicalSetData = state.historicalSetData as? BodyWeightSetData
    val comparisonSetData = historicalSetData ?: previousSetData
    val initialSetData = state.previousSetData as BodyWeightSetData
    var currentSetData by remember(state.set.id, state.equipmentId) {
        mutableStateOf(state.currentSetData as BodyWeightSetData)
    }
    val exercise = remember(state.exerciseId) {
        viewModel.exercisesById[state.exerciseId]!!
    }
    
    val plateauReason = remember(state.exerciseId) {
        viewModel.plateauReasonByExerciseId[state.exerciseId]
    }
    val isPlateauDetected = plateauReason != null
    val plateauReasonText = remember(plateauReason) {
        plateauReason?.let { PlateauReasonFormatter.format(context, it) }
    }

    var showPlateauDialog by remember { mutableStateOf(false) }

    var showRed by remember { mutableStateOf(true) }

    LaunchedEffect(isPlateauDetected) {
        if (isPlateauDetected) {
            while (true) {
                val now = LocalDateTime.now()
                val truncated = now.truncatedTo(ChronoUnit.SECONDS)
                val nanoOfSecond = now.nano
                val nextHalfSecond = if (nanoOfSecond < 500_000_000) {
                    truncated.plusNanos(500_000_000)
                } else {
                    truncated.plusSeconds(1)
                }
                delay(Duration.between(now, nextHalfSecond).toMillis())
                showRed = !showRed
            }
        }
    }

    val equipment = state.equipmentId?.let { viewModel.getEquipmentById(it) }
    val plannedNextSet = remember(state.exerciseId, state.set.id, viewModel.exerciseProgressionByExerciseId) {
        val workSetIndex = exercise.sets
            .filterIsInstance<BodyWeightSet>()
            .filter { it.subCategory == SetSubCategory.WorkSet }
            .indexOfFirst { it.id == state.set.id }
        viewModel.exerciseProgressionByExerciseId[state.exerciseId]
            ?.first
            ?.sets
            ?.getOrNull(workSetIndex)
            ?.let { SimpleSet(it.weight, it.reps) }
    }
    val shouldShowHistoricalDeltaBadge = remember(state.set.id) {
        val setSubCategory = (state.set as? BodyWeightSet)?.subCategory
        setSubCategory == SetSubCategory.WorkSet || setSubCategory == SetSubCategory.WarmupSet
    }
    val historicalSetDifference by remember(
        shouldShowHistoricalDeltaBadge,
        comparisonSetData,
        currentSetData,
        equipment,
    ) {
        derivedStateOf {
            if (!shouldShowHistoricalDeltaBadge) {
                SetDifference()
            } else {
                calculateSetDifference(
                    beforeSetData = historicalSetData,
                    afterSetData = currentSetData,
                    equipment = equipment,
                    plannedNextSet = plannedNextSet,
                )
            }
        }
    }
    LaunchedEffect(
        state.exerciseId,
        state.set.id,
        shouldShowHistoricalDeltaBadge,
        historicalSetData?.additionalWeight,
        historicalSetData?.actualReps,
        currentSetData.additionalWeight,
        currentSetData.actualReps
    ) {
        Log.d(
            TAG,
            "BodyWeightSetScreen badge state exercise=${state.exerciseId}, set=${state.set.id}, " +
                "showBadge=$shouldShowHistoricalDeltaBadge, " +
                "historicalAdditionalWeight=${historicalSetData?.additionalWeight}, historicalReps=${historicalSetData?.actualReps}, " +
                "currentAdditionalWeight=${currentSetData.additionalWeight}, currentReps=${currentSetData.actualReps}"
        )
    }
    val shouldLockCalibrationEdits = remember(state.isCalibrationSet, equipment) {
        state.isCalibrationSet && equipment != null
    }
    var availableWeights by remember(state.equipmentId) { mutableStateOf<Set<Double>>(emptySet()) }

    var closestWeight by remember(state.set.id, state.equipmentId) { mutableStateOf<Double?>(null) }
    var closestWeightIndex by remember(state.set.id, state.equipmentId) { mutableStateOf<Int?>(null) }
    var selectedWeightIndex by remember(state.set.id, state.equipmentId) { mutableStateOf<Int?>(null) }

    LaunchedEffect(equipment) {
        availableWeights = if (equipment == null) {
            emptySet()
        }else{
            (viewModel.getWeightByEquipment(equipment) + setOf(0.0)).sorted().toSet()
        }
    }

    val cumulativeWeight = remember(currentSetData,equipment){
        currentSetData.getWeight() - currentSetData.relativeBodyWeightInKg
    }

   LaunchedEffect(availableWeights,cumulativeWeight) {
        withContext(Dispatchers.Default) {
            if(availableWeights.isEmpty()) return@withContext
            closestWeight = availableWeights.minByOrNull { kotlin.math.abs(it - cumulativeWeight) }
            closestWeightIndex = availableWeights.indexOf(closestWeight)
            selectedWeightIndex = closestWeightIndex
        }

    }

    var lastInteractionTime by remember { mutableLongStateOf(System.currentTimeMillis()) }

    val updateInteractionTime = {
        lastInteractionTime = System.currentTimeMillis()
    }

    var isRepsInEditMode by remember { mutableStateOf(false) }
    var isWeightInEditMode by remember { mutableStateOf(false) }

    val isInEditMode = isRepsInEditMode || isWeightInEditMode
    val canDecrease = when {
        isRepsInEditMode -> currentSetData.actualReps > 1
        isWeightInEditMode -> selectedWeightIndex?.let { it > 0 } == true
        else -> false
    }
    val canIncrease = when {
        isRepsInEditMode -> canIncreaseActualReps(currentSetData.actualReps)
        isWeightInEditMode -> selectedWeightIndex?.let { it < availableWeights.size - 1 } == true
        else -> false
    }

    val headerStyle = MaterialTheme.typography.bodyExtraSmall
    val (contentScroll, compactLevel) = rememberAdaptiveStrengthLayout(state.set.id, reserveCueSpace)
    val itemStyle = strengthValueStyle(compactLevel)

    LaunchedEffect(currentSetData) {
        state.currentSetData = currentSetData
    }

    LaunchedEffect(forceStopEditMode) {
        if(forceStopEditMode){
            isRepsInEditMode = false
            isWeightInEditMode = false
        }
    }


    LaunchedEffect(isInEditMode) {
        if (isInEditMode) {
            onEditModeEnabled()
            while (isInEditMode) {
                if (System.currentTimeMillis() - lastInteractionTime > WEAR_CONTROL_EDIT_INACTIVITY_TIMEOUT_MILLIS) {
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

    fun changeBy(delta: Int) {
        if (shouldLockCalibrationEdits) return
        updateInteractionTime()
        if (isRepsInEditMode) {
            val newRep = actualRepsAfterDelta(currentSetData.actualReps, delta)
            if (newRep != currentSetData.actualReps) {
                val newSetData = currentSetData.copy(actualReps = newRep)
                currentSetData = currentSetData.copy(
                    actualReps = newSetData.actualReps,
                    volume = newSetData.calculateVolume()
                )
                hapticsViewModel.doGentleVibration()
            }
        } else if (isWeightInEditMode) {
            val index = selectedWeightIndex ?: return
            val target = (index + delta).coerceIn(0, availableWeights.size - 1)
            if (target != index) {
                selectedWeightIndex = target
                val newSetData = currentSetData.copy(
                    additionalWeight = availableWeights.elementAt(target)
                )
                currentSetData = currentSetData.copy(
                    additionalWeight = newSetData.additionalWeight,
                    volume = newSetData.calculateVolume()
                )
                // For BodyWeightSet, total weight = relativeBodyWeight + additionalWeight
                viewModel.schedulePlateRecalculation(newSetData.getWeight())
                hapticsViewModel.doGentleVibration()
            }
        }
    }

    fun onMinusClick() = changeBy(-1)

    fun onPlusClick() = changeBy(1)

    // Sustained holds jump further: 5 reps, or 4 weight combinations.
    val coarseStep = if (isWeightInEditMode) 4 else 5

    @Composable
    fun RepsRow(modifier: Modifier = Modifier, style: TextStyle, text: String? = null) {
        val repsText = text ?: "${currentSetData.actualReps}"
        val repsDeltaText = historicalSetDifference.repsText
        val repsValueDescription = stringResource(R.string.components_semantics_reps_value)
        val focusRepsLabel = stringResource(R.string.set_action_focus_reps)
        val editRepsLabel = stringResource(R.string.set_action_edit_reps)
        fun toggleRepsEditMode() {
            if (forceStopEditMode) return
            if (shouldLockCalibrationEdits) return
            isRepsInEditMode = !isRepsInEditMode
            updateInteractionTime()
            isWeightInEditMode = false

            hapticsViewModel.doGentleVibration()
        }

        Column(
            modifier = modifier
                .combinedClickable(
                    onClick = {
                        updateInteractionTime()
                    },
                    onLongClick = {
                        toggleRepsEditMode()
                    },
                    onDoubleClick = {
                        if (shouldLockCalibrationEdits) return@combinedClickable
                        if (isRepsInEditMode) {
                            val newSetData = currentSetData.copy(
                                actualReps = coerceActualSetReps(previousSetData.actualReps),
                            )

                            currentSetData = currentSetData.copy(
                                actualReps = newSetData.actualReps,
                                volume = newSetData.calculateVolume()
                            )

                            hapticsViewModel.doHardVibrationTwice()
                        }
                    }
                )
                .semantics(mergeDescendants = true) {
                    contentDescription = buildString {
                        append("$repsValueDescription: $repsText")
                        if (repsDeltaText != null) {
                            append(resources.getString(R.string.set_delta_suffix, repsDeltaText))
                        }
                    }
                    role = Role.Button
                    onClick(
                        label = focusRepsLabel
                    ) {
                        updateInteractionTime()
                        true
                    }
                    onLongClick(
                        label = editRepsLabel
                    ) {
                        toggleRepsEditMode()
                        true
                    }
                },
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            // Match WeightRow's text component so both values share the same line metrics and
            // sit on the same baseline under their headers.
            ScalableFadingText(
                modifier = Modifier,
                text = repsText,
                style = style,
                color = MaterialTheme.colorScheme.onBackground,
            )
        }
    }

    @Composable
    fun WeightRow(modifier: Modifier = Modifier, style: TextStyle, text: String? = null) {
        val weightValueDescription = stringResource(R.string.components_semantics_weight_value)
        val weightText = text ?: if (currentSetData.additionalWeight != 0.0) {
            strengthWeightLabel(equipment!!.formatWeight(currentSetData.additionalWeight), isEditing = isInEditMode)
        } else {
            stringResource(R.string.set_body_weight_abbrev)
        }
        val weightDeltaText = historicalSetDifference.weightText
        val focusWeightLabel = stringResource(R.string.set_action_focus_weight)
        val editWeightLabel = stringResource(R.string.set_action_edit_weight)
        fun toggleWeightEditMode() {
            if (forceStopEditMode) return
            if (shouldLockCalibrationEdits) return
            isWeightInEditMode = !isWeightInEditMode
            updateInteractionTime()
            isRepsInEditMode = false

            hapticsViewModel.doGentleVibration()
        }

        Column(
            modifier = modifier
                .combinedClickable(
                    onClick = {
                        updateInteractionTime()
                    },
                    onLongClick = {
                        toggleWeightEditMode()
                    },
                    onDoubleClick = {
                        if (shouldLockCalibrationEdits) return@combinedClickable
                        if (isWeightInEditMode) {
                            val newSetData = currentSetData.copy(
                                additionalWeight = previousSetData.additionalWeight,
                            )

                            currentSetData = currentSetData.copy(
                                additionalWeight = previousSetData.additionalWeight,
                                volume = newSetData.calculateVolume()
                            )

                            hapticsViewModel.doHardVibrationTwice()
                        }
                    }
                )
                .semantics(mergeDescendants = true) {
                    contentDescription = buildString {
                        append("$weightValueDescription: $weightText")
                        if (weightDeltaText != null) {
                            append(resources.getString(R.string.set_delta_suffix, weightDeltaText))
                        }
                    }
                    role = Role.Button
                    onClick(
                        label = focusWeightLabel
                    ) {
                        updateInteractionTime()
                        true
                    }
                    onLongClick(
                        label = editWeightLabel
                    ) {
                        toggleWeightEditMode()
                        true
                    }
                },
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            ScalableFadingText(
                modifier = Modifier,
                text = weightText,
                style = style,
                color = MaterialTheme.colorScheme.onBackground,
            )
        }
    }

    @SuppressLint("DefaultLocale")
    @Composable
    fun SetScreen(customModifier: Modifier) {
        val compactScreen = LocalConfiguration.current.screenWidthDp <= 200
        val shouldShowWeights = currentSetData.additionalWeight == 0.0 || availableWeights.isNotEmpty()
        val weightHeader = stringResource(R.string.set_label_weight_kg)
        val repsHeader = stringResource(R.string.set_label_reps)
        val bodyWeightAbbrev = stringResource(R.string.set_body_weight_abbrev)
        val weightText = if (shouldShowWeights && currentSetData.additionalWeight != 0.0) {
            strengthWeightLabel(equipment!!.formatWeight(currentSetData.additionalWeight), isEditing = isInEditMode)
        } else {
            bodyWeightAbbrev
        }
        val repsText = "${currentSetData.actualReps}"
        val columnSpacing = if (compactScreen) 12.dp else 16.dp

        Column (
            modifier = customModifier,
            verticalArrangement = Arrangement.Top
        ){
            // Size both values together so a longer formatted weight cannot shrink independently.
            BoxWithConstraints(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = if (compactScreen) 8.dp else 14.dp),
                contentAlignment = Alignment.Center
            ) {
                val measurer = rememberTextMeasurer()
                val density = LocalDensity.current
                val headerTexts = remember(shouldShowWeights, weightHeader, repsHeader) {
                    if (shouldShowWeights) listOf(weightHeader, repsHeader) else listOf(repsHeader)
                }
                val valueTexts = remember(shouldShowWeights, weightText, repsText) {
                    if (shouldShowWeights) listOf(weightText, repsText) else listOf(repsText)
                }
                val rowWidthPx = with(density) { maxWidth.toPx() }
                val spacingPx = with(density) { columnSpacing.toPx() }
                val sharedLayout = remember(
                    headerTexts,
                    valueTexts,
                    rowWidthPx,
                    spacingPx,
                    itemStyle,
                    headerStyle,
                    density,
                ) {
                    measureSharedValueTextLayout(
                        measurer = measurer,
                        texts = valueTexts,
                        minimumColumnWidthsPx = headerTexts.map { header ->
                            measurer.measure(
                                text = header,
                                style = headerStyle,
                                maxLines = 1,
                                softWrap = false,
                            ).size.width.toFloat()
                        },
                        maxWidthPx = rowWidthPx,
                        spacingPx = spacingPx,
                        baseStyle = itemStyle,
                        minTextSize = 12.sp,
                        density = density,
                    )
                }
                val sharedValueStyle = remember(itemStyle, sharedLayout.fontSize) {
                    itemStyle.copy(fontSize = sharedLayout.fontSize)
                }
                val weightColumnWeight = sharedLayout.columnWidths[0].value.coerceAtLeast(1f)
                val repsColumnWeight = sharedLayout.columnWidths[sharedLayout.columnWidths.lastIndex]
                    .value.coerceAtLeast(1f)
                Row(
                    verticalAlignment = Alignment.Top,
                    horizontalArrangement = Arrangement.spacedBy(columnSpacing, Alignment.CenterHorizontally)
                ) {
                    if(shouldShowWeights) {
                        SetValueSection(label = weightHeader, headerStyle = headerStyle, headerToValueSpacing = 0.dp, modifier = Modifier.weight(weightColumnWeight, fill = false)) {
                            WeightRow(style = sharedValueStyle, text = weightText)
                        }
                    }
                    SetValueSection(label = repsHeader, headerStyle = headerStyle, headerToValueSpacing = 0.dp, modifier = Modifier.weight(repsColumnWeight, fill = false)) {
                        RepsRow(style = sharedValueStyle, text = repsText)
                    }
                }
            }
        }
    }

    // CalibrationLoadSelection and CalibrationRIRSelection are handled in WorkoutScreen
    // This screen only handles normal Set states (including calibration set execution with isCalibrationSet == true)

    customComponentWrapper {
        Box(
            modifier = modifier
                .fillMaxSize()
                .semantics {
                contentDescription = bodyWeightSetScreenDescription
            }
        ) {
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .alpha(if (isInEditMode) 0f else 1f)
                    .verticalScroll(contentScroll, enabled = !isInEditMode)
                    .testTag("strength-content-scroll"),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Top
            ) {
                Column(
                    verticalArrangement = Arrangement.spacedBy(5.dp)
                ) {
                    exerciseTitleComposable()
                    if (extraInfo != null) {
                        //HorizontalDivider(modifier = Modifier.fillMaxWidth(), thickness = 1.dp)
                        extraInfo(state)
                    }
                    if (isPlateauDetected) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable {
                                    showPlateauDialog = true
                                    hapticsViewModel.doGentleVibration()
                                },
                            horizontalArrangement = Arrangement.Center,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Icon(
                                imageVector = Icons.Filled.Warning,
                                contentDescription = stringResource(R.string.set_cd_warning),
                                tint = if (showRed) Red else MaterialTheme.colorScheme.surfaceContainerHigh,
                                modifier = Modifier.size(16.dp)
                            )
                            Spacer(modifier = Modifier.width(4.dp))
                            Text(
                                text = stringResource(R.string.set_plateau_detected),
                                style = MaterialTheme.typography.bodySmall.copy(
                                    fontWeight = FontWeight.Bold
                                ),
                                color = MaterialTheme.colorScheme.onBackground,
                                textAlign = TextAlign.Center
                            )
                            Spacer(modifier = Modifier.width(5.dp))
                            Icon(
                                imageVector = Icons.Filled.Info,
                                contentDescription = stringResource(R.string.set_cd_info),
                                tint = MaterialTheme.colorScheme.onBackground,
                                modifier = Modifier.size(16.dp)
                            )
                        }
                    }
                }
                Spacer(modifier = Modifier.height(5.dp))
                SetScreen(
                    customModifier = Modifier
                )
                targetRepRange?.let {
                    Spacer(modifier = Modifier.height(2.dp))
                    TargetRepRangeLabel(targetRepRange = it)
                }
            }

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
                    onMinusCoarse = { changeBy(-coarseStep) },
                    onPlusTap = { onPlusClick() },
                    onPlusLongPress = { onPlusClick() },
                    onPlusCoarse = { changeBy(coarseStep) },
                    isMinusEnabled = canDecrease,
                    isPlusEnabled = canIncrease,
                    // Only the field the active edit mode owns counts as "changed".
                    isResetEnabled =
                        if (isWeightInEditMode) {
                            currentSetData.additionalWeight != initialSetData.additionalWeight
                        } else {
                            currentSetData.actualReps != initialSetData.actualReps
                        },
                    onCloseClick = {
                        isRepsInEditMode = false
                        isWeightInEditMode = false
                    },
                    onResetClick = {
                        currentSetData = initialSetData
                        if (isWeightInEditMode) {
                            viewModel.schedulePlateRecalculation(initialSetData.additionalWeight)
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
                                SetValueSection(label = stringResource(R.string.set_label_weight_kg), headerStyle = headerStyle, headerToValueSpacing = 0.dp, modifier = Modifier.weight(1f, fill = false)) {
                                    WeightRow(style = itemStyle)
                                }
                            }
                            if (isRepsInEditMode) {
                                SetValueSection(label = stringResource(R.string.set_label_reps), headerStyle = headerStyle, headerToValueSpacing = 0.dp, modifier = Modifier.weight(1f, fill = false)) {
                                    RepsRow(style = itemStyle)
                                }
                            }
                        }
                    }
                )
            }
        }
    }

    PlateauInfoDialog(
        show = showPlateauDialog,
        reason = plateauReasonText ?: "",
        onDismiss = { showPlateauDialog = false },
        hapticsViewModel = hapticsViewModel,
        onVisibilityChange = { isVisible ->
            if (isVisible) {
                viewModel.setDimming(false)
            } else {
                viewModel.reEvaluateDimmingForCurrentState()
            }
        }
    )
}
