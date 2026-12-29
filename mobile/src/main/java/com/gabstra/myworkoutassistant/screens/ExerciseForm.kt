package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.shared.workoutcomponents.RepCountingMode
import com.gabstra.myworkoutassistant.ui.theme.errorContent
import com.gabstra.myworkoutassistant.composables.BreadcrumbScaffold
import com.gabstra.myworkoutassistant.ui.theme.tertiaryContent

import androidx.compose.foundation.basicMarquee
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.ExpandLess
import androidx.compose.material.icons.filled.ExpandMore
import androidx.compose.material3.Button
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.shared.cycling.CyclingFtpTarget
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerPreferences
import com.gabstra.myworkoutassistant.Spacing
import com.gabstra.myworkoutassistant.composables.ZoomableMuscleHeatMap
import com.gabstra.myworkoutassistant.composables.CustomTimePicker
import com.gabstra.myworkoutassistant.composables.AppPrimaryButton
import com.gabstra.myworkoutassistant.composables.AppPrimaryOutlinedButton
import com.gabstra.myworkoutassistant.composables.AppSecondaryButton
import com.gabstra.myworkoutassistant.composables.CollapsibleSection
import com.gabstra.myworkoutassistant.composables.ContentSubtitle
import com.gabstra.myworkoutassistant.composables.FormSectionTitle
import com.gabstra.myworkoutassistant.composables.LoadingOverlay
import com.gabstra.myworkoutassistant.composables.MinMaxStepperRow
import com.gabstra.myworkoutassistant.composables.SingleValueStepperRow
import com.gabstra.myworkoutassistant.composables.StandardFilterDropdown
import com.gabstra.myworkoutassistant.composables.StandardFilterDropdownItem
import com.gabstra.myworkoutassistant.composables.rememberDebouncedSavingVisible
import com.gabstra.myworkoutassistant.composables.StyledCard
import com.gabstra.myworkoutassistant.composables.TimeConverter
import com.gabstra.myworkoutassistant.round
import com.gabstra.myworkoutassistant.shared.ExerciseCategory
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.equipments.isCompatibleWith
import com.gabstra.myworkoutassistant.shared.MuscleGroup
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.workout.progression.DurationProgressionConfig
import com.gabstra.myworkoutassistant.shared.ProgressionMode
import com.gabstra.myworkoutassistant.shared.resolveDeloadConfig
import com.gabstra.myworkoutassistant.shared.RecurringWorkoutAuthoring
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.shared.sets.RunningSet
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.LoadHistoryPolicy
import com.gabstra.myworkoutassistant.shared.running.DistanceUnit
import com.gabstra.myworkoutassistant.shared.running.RunningEnvironment
import com.gabstra.myworkoutassistant.shared.running.RunningPrescription
import com.gabstra.myworkoutassistant.shared.running.RunningTargetType
import com.gabstra.myworkoutassistant.shared.running.formatRunningPace
import com.gabstra.myworkoutassistant.shared.running.parseRunningPace
import com.gabstra.myworkoutassistant.shared.zoneRanges
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.UUID

private data class TimedCueDraft(val time: String, val text: String) : java.io.Serializable


private fun parseTimedCueTime(value: String): Int? {
    val parts = value.trim().split(':')
    if (parts.size != 2 || parts.any { it.isEmpty() || !it.all(Char::isDigit) }) return null
    val minutes = parts[0].toLongOrNull() ?: return null
    val seconds = parts[1].toIntOrNull() ?: return null
    if (seconds !in 0..59 || minutes > 35_791L) return null
    return (minutes * 60L + seconds).takeIf { it <= Int.MAX_VALUE / 1000 }?.toInt()
}

private fun formatPercentage(value: Double): String {
    val roundedValue = value.round(2)
    return if (roundedValue % 1.0 == 0.0) {
        roundedValue.toInt().toString()
    } else {
        roundedValue.toString()
    }
}

internal fun bodyWeightPercentageForSave(
    originalValue: Double?,
    input: String,
    preserveOriginal: Boolean,
): Double? {
    val parsed = input.toDoubleOrNull()
    return if (preserveOriginal && parsed == originalValue) originalValue else parsed?.round(2) ?: 0.0
}

internal fun <T> nullableSelectionForSave(
    originalValue: T?,
    selectedValue: T,
    emptySelection: T,
): T? = if (selectedValue == (originalValue ?: emptySelection)) {
    originalValue
} else {
    selectedValue.takeUnless { it == emptySelection }
}

internal fun exerciseTypeSupportsPairedSideExecution(exerciseType: ExerciseType): Boolean =
    exerciseType.supportsPairedSides

/**
 * Returns the intra-set rest to persist for paired-side execution, or null when
 * the exercise is bilateral or its type does not support paired sides. A
 * non-negative value, including zero (no rest between sides), is intentional.
 */
internal fun pairedSideRestForSave(
    exerciseType: ExerciseType,
    isUnilateral: Boolean,
    intraSetRestSeconds: Int,
): Int? = intraSetRestSeconds.takeIf {
    isUnilateral &&
        exerciseTypeSupportsPairedSideExecution(exerciseType) &&
        intraSetRestSeconds >= 0
}

@Composable
private fun SwitchSettingRow(
    title: String,
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
    modifier: Modifier = Modifier,
    subtitle: String? = null,
    enabled: Boolean = true
) {
    Row(
        modifier = modifier
            .fillMaxWidth()
            .padding(vertical = Spacing.xs),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(
            modifier = Modifier.weight(1f),
            verticalArrangement = Arrangement.spacedBy(Spacing.xs)
        ) {
            Text(text = title, style = MaterialTheme.typography.bodyLarge)
            if (subtitle != null) {
                Text(
                    text = subtitle,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.tertiaryContent
                )
            }
        }
        Switch(
            checked = checked,
            onCheckedChange = onCheckedChange,
            enabled = enabled
        )
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ExerciseForm(
    viewModel: AppViewModel,
    onExerciseUpsert: (Exercise, RecurringExerciseEdit?) -> Unit,
    onCancel: () -> Unit,
    exercise: Exercise? = null,
    isNewPrescription: Boolean = false,
    workout: Workout? = null,
    recurringFamily: List<Workout> = emptyList(),
    isSaving: Boolean = false
) {
    val context = LocalContext.current
    val resources = LocalResources.current
    var timedCueDrafts by rememberSaveable(exercise?.id) {
        mutableStateOf(ArrayList(exercise?.timedCues.orEmpty().map { cue ->
                TimedCueDraft("${cue.elapsedSeconds / 60}:${(cue.elapsedSeconds % 60).toString().padStart(2, '0')}", cue.text)
            }))
    }
    val scope = rememberCoroutineScope()
    val linkedDefinition = exercise?.exerciseDefinitionId?.let { definitionId ->
        viewModel.workoutStore.exerciseDefinitions.firstOrNull { it.id == definitionId }
    }
    // ----- state -----
    val nameState = rememberSaveable { mutableStateOf(exercise?.name ?: "") }
    val notesState = rememberSaveable {
        mutableStateOf(
            if (exercise?.exerciseDefinitionId != null) exercise.placementNotes.orEmpty()
            else exercise?.notes.orEmpty()
        )
    }
    val shortCueState = rememberSaveable(exercise?.id) {
        mutableStateOf(exercise?.shortCue.orEmpty())
    }

    val hms = rememberSaveable {
        mutableStateOf(TimeConverter.secondsToHms(exercise?.intraSetRestInSeconds ?: 0))
    }
    val (hours, minutes, seconds) = hms.value

    val currentLocales = LocalConfiguration.current.locales
    val exerciseTypeLabels = remember(currentLocales, context) {
        ExerciseType.entries.associateWith { type -> type.localizedLabel(context) }
    }
    val selectedExerciseType = rememberSaveable { mutableStateOf(exercise?.exerciseType ?: ExerciseType.WEIGHT) }
    val recurringContext = workout?.takeIf { it.recurringSessionId != null }
    val recurringStateKey = listOf(
        workout?.id?.toString(),
        exercise?.id?.toString(),
        recurringContext?.recurringSessionId?.toString(),
        exercise?.recurringExerciseId?.toString(),
        exercise?.loadHistoryPolicy?.name,
    ).joinToString("|")
    val initialTrackSelection = initialRecurringTrackSelection(exercise, isNewPrescription)
    val recurringTrackMode = rememberSaveable(recurringStateKey) {
        mutableStateOf(initialTrackSelection.mode)
    }
    val recurringTrackId = rememberSaveable(recurringStateKey) {
        mutableStateOf(initialTrackSelection.trackId?.toString())
    }
    val recurringLoadPolicy = rememberSaveable(recurringStateKey) {
        mutableStateOf(
            initialRecurringLoadPolicy(
                existingPolicy = exercise?.loadHistoryPolicy,
                isNewPrescription = isNewPrescription,
                isRecurringWorkout = recurringContext != null,
                exerciseType = selectedExerciseType.value,
            )
        )
    }
    val runningEnvironment = rememberSaveable {
        mutableStateOf(exercise?.runningPrescription?.environment ?: RunningEnvironment.OUTDOOR)
    }
    val runningTargetType = rememberSaveable {
        mutableStateOf(exercise?.runningPrescription?.targetType ?: RunningTargetType.TIME)
    }
    val runningTargetInput = rememberSaveable {
        mutableStateOf(
            exercise?.runningPrescription?.let { prescription ->
                when (prescription.targetType) {
                    RunningTargetType.TIME -> (prescription.targetValue / 60.0).toString()
                    RunningTargetType.DISTANCE -> when (viewModel.workoutStore.distanceUnit) {
                        DistanceUnit.KILOMETERS -> (prescription.targetValue / 1000.0).toString()
                        DistanceUnit.MILES -> (prescription.targetValue / 1609.344).toString()
                    }
                }
            } ?: "30"
        )
    }
    val paceUnit = viewModel.workoutStore.distanceUnit
    val originalPace = exercise?.runningPrescription?.targetPaceSecondsPerKilometer
    val originalPaceText = originalPace?.let { formatRunningPace(it, paceUnit) }.orEmpty()
    val paceInput = rememberSaveable(paceUnit) { mutableStateOf(originalPaceText) }
    // Preserve fractional seconds (notably min/mi conversions) when editing other fields.
    val targetPace = if (paceInput.value == originalPaceText) originalPace else parseRunningPace(paceInput.value, paceUnit)
    val invalidPace = paceInput.value.isNotBlank() && targetPace == null
    val exerciseTypeItems = remember(exerciseTypeLabels) {
        ExerciseType.entries.map { type ->
            StandardFilterDropdownItem(
                value = type,
                label = exerciseTypeLabels.getValue(type)
            )
        }
    }

    val minReps = rememberSaveable { mutableFloatStateOf(exercise?.minReps?.toFloat() ?: 6f) }
    val maxReps = rememberSaveable { mutableFloatStateOf(exercise?.maxReps?.toFloat() ?: 12f) }

    val generateWarmupSets = rememberSaveable { mutableStateOf(exercise?.generateWarmUpSets ?: false) }
    val selectedExerciseCategory = rememberSaveable { mutableStateOf(exercise?.exerciseCategory) }
    val progressionMode = rememberSaveable(recurringStateKey) {
        val allowed = recurringContext == null ||
            (exercise != null && RecurringWorkoutAuthoring.supportsNativeProgression(recurringContext, exercise))
        mutableStateOf(if (allowed) exercise?.progressionMode ?: ProgressionMode.OFF else ProgressionMode.OFF)
    }
    val durationProgressionEnabled = rememberSaveable(recurringContext?.recurringSessionId) {
        mutableStateOf(recurringContext == null && exercise?.durationProgression != null)
    }
    val durationIncrement = rememberSaveable { mutableIntStateOf(exercise?.durationProgression?.incrementMinutes ?: 5) }
    val durationMaximum = rememberSaveable { mutableIntStateOf(exercise?.durationProgression?.maximumMinutes ?: 60) }
    val durationSuccesses = rememberSaveable { mutableIntStateOf(exercise?.durationProgression?.successfulSessionsRequired ?: 3) }
    val durationZonePercent = rememberSaveable { mutableIntStateOf(exercise?.durationProgression?.minimumZonePercent ?: 90) }
    val durationCoveragePercent = rememberSaveable { mutableIntStateOf(exercise?.durationProgression?.minimumCoveragePercent ?: 90) }
    val keepScreenOn = rememberSaveable { mutableStateOf(exercise?.keepScreenOn ?: false) }
    val showCountDownTimer = rememberSaveable { mutableStateOf(exercise?.showCountDownTimer ?: false) }
    val requiresLoadCalibration = rememberSaveable { mutableStateOf(exercise?.requiresLoadCalibration ?: false) }
    var expandedMovement by rememberSaveable { mutableStateOf(false) }

    // A non-null nonnegative value selects paired-side execution; zero means no inter-side rest.
    val isUnilateral = rememberSaveable {
        mutableStateOf(exercise?.hasPairedSideExecution ?: false)
    }
    val perSideReps = rememberSaveable(exercise?.id) {
        mutableStateOf(exercise?.repCountingMode == RepCountingMode.PER_SIDE && !exercise.hasPairedSideExecution)
    }

    val bodyWeightPercentage = rememberSaveable { mutableStateOf(exercise?.bodyWeightPercentage?.toString() ?: "") }

    val equipments by viewModel.equipmentsFlowWithGeneric.collectAsState()
    val accessories by viewModel.accessoryEquipmentsFlow.collectAsState()

    val selectedAccessoryIds = rememberSaveable { 
        mutableStateOf(exercise?.requiredAccessoryEquipmentIds ?: emptyList<UUID>())
    }

    val heartRateZones = listOf(
        stringResource(R.string.common_none),
        stringResource(R.string.exercise_hr_zone_2),
        stringResource(R.string.exercise_hr_zone_3),
        stringResource(R.string.exercise_hr_zone_4),
        stringResource(R.string.exercise_hr_zone_5),
        stringResource(R.string.exercise_hr_custom),
    )
    val selectedLowerBoundMaxHRPercent = rememberSaveable { mutableStateOf(exercise?.lowerBoundMaxHRPercent) }
    val selectedUpperBoundMaxHRPercent = rememberSaveable { mutableStateOf(exercise?.upperBoundMaxHRPercent) }
    val meterName = viewModel.workoutStore.cyclingPowerDeviceName
    val hasMeter = !meterName.isNullOrBlank() ||
        CyclingPowerPreferences.deviceForProfile(context, meterName) != null
    val useFtp = rememberSaveable { mutableStateOf(exercise?.cyclingFtpEnabled == true) }
    val ftpMinimum = rememberSaveable { mutableStateOf(exercise?.cyclingFtpTarget?.minimumPercent?.toString().orEmpty()) }
    val ftpMaximum = rememberSaveable { mutableStateOf(exercise?.cyclingFtpTarget?.maximumPercent?.toString().orEmpty()) }
    val wattsMinimum = rememberSaveable { mutableStateOf(exercise?.cyclingPowerTarget?.minimumWatts?.toString() ?: "") }
    val wattsMaximum = rememberSaveable { mutableStateOf(exercise?.cyclingPowerTarget?.maximumWatts?.toString() ?: "") }

    val loadJumpDefaultPctState = rememberSaveable { mutableFloatStateOf(exercise?.loadJumpDefaultPct?.toFloat() ?: 0.025f) }
    val loadJumpMaxPctState = rememberSaveable { mutableFloatStateOf(exercise?.loadJumpMaxPct?.toFloat() ?: 0.1f) }
    val loadJumpOvercapUntilState = rememberSaveable { mutableIntStateOf(exercise?.loadJumpOvercapUntil ?: 2) }
    val useGlobalDeloadFailedThreshold = rememberSaveable {
        mutableStateOf(exercise?.deloadFailedSessionsThreshold == null)
    }
    val deloadFailedSessionsThresholdState = rememberSaveable {
        mutableStateOf(exercise?.deloadFailedSessionsThreshold?.toString() ?: "")
    }
    val useGlobalDeloadCompletedInterval = rememberSaveable {
        mutableStateOf(exercise?.deloadCompletedSessionsInterval == null)
    }
    val deloadCompletedSessionsIntervalState = rememberSaveable {
        mutableStateOf(exercise?.deloadCompletedSessionsInterval?.toString() ?: "")
    }
    val useGlobalDeloadWeightFactor = rememberSaveable {
        mutableStateOf(exercise?.deloadWeightFactor == null)
    }
    val deloadWeightFactorState = rememberSaveable {
        mutableStateOf(exercise?.deloadWeightFactor?.let { formatPercentage(it * 100) } ?: "")
    }
    val useGlobalDeloadRepsDrop = rememberSaveable {
        mutableStateOf(exercise?.deloadRepsDrop == null)
    }
    val deloadRepsDropState = rememberSaveable {
        mutableStateOf(exercise?.deloadRepsDrop?.toString() ?: "")
    }
    val useGlobalDeloadCutSetsTo = rememberSaveable {
        mutableStateOf(exercise?.deloadCutSetsTo == null)
    }
    val deloadCutSetsToState = rememberSaveable {
        mutableStateOf(exercise?.deloadCutSetsTo?.toString() ?: "")
    }

    // Map HR custom/zone selection to menu indices. Derived once from the
    // stored exercise; afterwards the picker owns this state. Do NOT key this
    // on the bounds: re-deriving on every bounds change discards the menu
    // selection and snaps Custom (seeded at 50Ã¢â‚¬â€œ60, identical to Zone 1's
    // range, which the picker does not offer) straight back to None.
    val savedLowerBoundMaxHRPercent = exercise?.lowerBoundMaxHRPercent
    val savedUpperBoundMaxHRPercent = exercise?.upperBoundMaxHRPercent
    val selectedTargetZone = rememberSaveable {
        mutableStateOf(
            when {
                savedLowerBoundMaxHRPercent == null || savedUpperBoundMaxHRPercent == null -> null
                else -> {
                    val index = zoneRanges.indexOfFirst {
                        it.first == savedLowerBoundMaxHRPercent && it.second == savedUpperBoundMaxHRPercent
                    }
                    when {
                        index == -1 -> -1 // custom
                        index <= 1 -> null // 0Ã¢â‚¬â€œ50% / Zone 1: not offered by the picker
                        else -> index - 1 // menu indices 1..4 (Zone 2..5)
                    }
                }
            }
        )
    }

    val heartRateZoneItems = remember(heartRateZones) {
        heartRateZones.mapIndexed { index, label ->
            StandardFilterDropdownItem(value = index, label = label)
        }
    }
    val showCustomTargetZone = selectedTargetZone.value == -1

    val selectedEquipmentId = rememberSaveable { 
        mutableStateOf<UUID?>(
            exercise?.equipmentId ?: (if (selectedExerciseType.value == ExerciseType.WEIGHT) viewModel.GENERIC_ID else null)
        )
    }
    val selectedEquipment = equipments.firstOrNull {
        it.id == selectedEquipmentId.value && it.isCompatibleWith(selectedExerciseType.value)
    }
    val capabilities = ExerciseFormCapabilities(
        type = selectedExerciseType.value,
        hasEquipment = selectedEquipment != null,
        recurring = recurringContext != null,
        nativeWeeklyTrack = recurringContext?.nativeWeeklyProgression == true &&
            recurringTrackMode.value != RecurringTrackMode.UNLINKED && exercise?.hasLoadableWorkingSets() == true,
        cyclingPowerEnabled = workout?.cyclingPowerEnabled == true,
        loadPolicy = recurringLoadPolicy.value,
        progressionMode = progressionMode.value,
        paired = isUnilateral.value,
        fromLibrary = isNewPrescription && linkedDefinition != null,
    )
    val isPairedSideEnabled = capabilities.pairedSides && isUnilateral.value
    val useCalibration = capabilities.calibration && requiresLoadCalibration.value
    val activeCues = if (capabilities.timedCues) timedCueDrafts else emptyList()
    val powerMinimum = if (useFtp.value) ftpMinimum else wattsMinimum
    val powerMaximum = if (useFtp.value) ftpMaximum else wattsMaximum
    val minimumPower = powerMinimum.value.toIntOrNull()
    val maximumPower = powerMaximum.value.toIntOrNull()
    val editPower = capabilities.cyclingPower && hasMeter
    val invalidPower = editPower &&
        (powerMinimum.value.isNotEmpty() || powerMaximum.value.isNotEmpty()) &&
        (minimumPower == null || maximumPower == null || maximumPower < minimumPower ||
            (useFtp.value && maximumPower > 100))

    val genericEquipmentLabel = stringResource(R.string.loc_audit_equipment_generic)
    val equipmentItems: List<StandardFilterDropdownItem<UUID?>> = remember(
        equipments,
        selectedExerciseType.value,
        genericEquipmentLabel,
    ) {
        listOf(StandardFilterDropdownItem<UUID?>(value = null, label = resources.getString(R.string.common_none))) +
            equipments.filter { it.isCompatibleWith(selectedExerciseType.value) }.map { equipment ->
                StandardFilterDropdownItem(
                    value = equipment.id,
                    label = if (equipment.id == viewModel.GENERIC_ID) genericEquipmentLabel else equipment.name,
                )
            }
    }
    val exerciseCategoryOptions: List<StandardFilterDropdownItem<ExerciseCategory?>> = remember {
        listOf(
            StandardFilterDropdownItem<ExerciseCategory?>(null, resources.getString(R.string.common_not_set)),
            StandardFilterDropdownItem(
                ExerciseCategory.HEAVY_COMPOUND,
                resources.getString(R.string.exercise_category_heavy_compound)
            ),
            StandardFilterDropdownItem(
                ExerciseCategory.MODERATE_COMPOUND,
                resources.getString(R.string.exercise_category_moderate_compound)
            ),
            StandardFilterDropdownItem(
                ExerciseCategory.ISOLATION,
                resources.getString(R.string.exercise_category_isolation)
            )
        )
    }
    val progressionModeOptions: List<StandardFilterDropdownItem<ProgressionMode>> = remember {
        listOf(
            StandardFilterDropdownItem(ProgressionMode.OFF, resources.getString(R.string.common_off)),
            StandardFilterDropdownItem(ProgressionMode.DOUBLE_PROGRESSION, resources.getString(R.string.exercise_progression_double)),
            StandardFilterDropdownItem(ProgressionMode.AUTO_REGULATION, resources.getString(R.string.exercise_progression_auto_regulation))
        )
    }
    val globalDeloadConfig = remember(viewModel.workoutStore) { viewModel.workoutStore.deloadConfig }
    val resolvedDeloadConfig = remember(
        exercise,
        viewModel.workoutStore,
        useGlobalDeloadFailedThreshold.value,
        deloadFailedSessionsThresholdState.value,
        useGlobalDeloadCompletedInterval.value,
        deloadCompletedSessionsIntervalState.value,
        useGlobalDeloadWeightFactor.value,
        deloadWeightFactorState.value,
        useGlobalDeloadRepsDrop.value,
        deloadRepsDropState.value,
        useGlobalDeloadCutSetsTo.value,
        deloadCutSetsToState.value
    ) {
        viewModel.workoutStore.resolveDeloadConfig(
            (exercise ?: Exercise(
                id = UUID.randomUUID(),
                enabled = true,
                name = "",
                notes = "",
                sets = emptyList(),
                exerciseType = selectedExerciseType.value,
                minReps = minReps.floatValue.toInt(),
                maxReps = maxReps.floatValue.toInt(),
                lowerBoundMaxHRPercent = null,
                upperBoundMaxHRPercent = null,
                equipmentId = selectedEquipmentId.value,
                bodyWeightPercentage = bodyWeightPercentage.value.toDoubleOrNull(),
                progressionMode = progressionMode.value
            )).copy(
                deloadFailedSessionsThreshold = if (useGlobalDeloadFailedThreshold.value) null else deloadFailedSessionsThresholdState.value.toIntOrNull(),
                deloadCompletedSessionsInterval = if (useGlobalDeloadCompletedInterval.value) null else deloadCompletedSessionsIntervalState.value.toIntOrNull(),
                deloadWeightFactor = if (useGlobalDeloadWeightFactor.value) {
                    null
                } else {
                    deloadWeightFactorState.value.toDoubleOrNull()?.div(100)
                },
                deloadRepsDrop = if (useGlobalDeloadRepsDrop.value) null else deloadRepsDropState.value.toIntOrNull(),
                deloadCutSetsTo = if (useGlobalDeloadCutSetsTo.value) null else deloadCutSetsToState.value.toIntOrNull()
            )
        )
    }

    LaunchedEffect(equipments, exercise?.id, selectedExerciseType.value) {
        if (selectedEquipmentId.value != null && selectedEquipment == null) {
            selectedEquipmentId.value = if (capabilities.equipmentRequired) viewModel.GENERIC_ID else null
        }
    }

    val selectedMuscleGroups = rememberSaveable { 
        mutableStateOf(exercise?.muscleGroups ?: emptySet<MuscleGroup>())
    }
    val selectedSecondaryMuscleGroups = rememberSaveable {
        mutableStateOf(exercise?.secondaryMuscleGroups ?: emptySet<MuscleGroup>())
    }
    var isSelectingSecondary by rememberSaveable { mutableStateOf(false) }
    var resetMuscleMapTrigger by remember { mutableIntStateOf(0) }

    var expandedWarmupProgression by rememberSaveable { mutableStateOf(false) }
    var expandedDeloadOverrides by rememberSaveable { mutableStateOf(false) }
    var expandedCalibration by rememberSaveable { mutableStateOf(false) }
    var expandedEquipment by rememberSaveable { mutableStateOf(false) }
    var expandedTargetMuscles by rememberSaveable { mutableStateOf(false) }

    val scrollState = rememberScrollState()

    val outlineColor = MaterialTheme.colorScheme.outlineVariant
    Box(modifier = Modifier.fillMaxSize()) {
        BreadcrumbScaffold(
        topBar = {
            TopAppBar(
                title = {
                    Text(
                        modifier = Modifier
                            .fillMaxWidth()
                            .basicMarquee(iterations = Int.MAX_VALUE),
                        text = if (exercise == null) {
                            stringResource(R.string.exercise_form_create_title)
                        } else {
                            stringResource(R.string.exercise_form_edit_title)
                        },
                        textAlign = TextAlign.Center,
                        style = MaterialTheme.typography.titleLarge
                    )
                },
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = Color.Transparent,
                    navigationIconContentColor = MaterialTheme.colorScheme.onBackground,
                    actionIconContentColor = MaterialTheme.colorScheme.onBackground
                ),
                navigationIcon = {
                    IconButton(onClick = onCancel, enabled = !isSaving) {
                        Icon(
                            imageVector = Icons.AutoMirrored.Filled.ArrowBack,
                            contentDescription = stringResource(R.string.common_back)
                        )
                    }
                },
                actions = {
                    IconButton(modifier = Modifier.alpha(0f), onClick = { }) {
                        Icon(
                            imageVector = Icons.AutoMirrored.Filled.ArrowBack,
                            contentDescription = stringResource(R.string.common_back)
                        )
                    }
                }
            )
        }
    ) { padding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
                .padding(vertical = Spacing.sm)
                .verticalScroll(scrollState)
                .padding(horizontal = Spacing.md),
        ) {
            // ----- Essentials -----
            FormSectionTitle(text = stringResource(R.string.exercise_essentials))
            StyledCard(modifier = Modifier.fillMaxWidth()) {
                Column(
                    modifier = Modifier.padding(Spacing.md),
                    verticalArrangement = Arrangement.spacedBy(Spacing.md)
                ) {
                    OutlinedTextField(
                        value = shortCueState.value,
                        onValueChange = { shortCueState.value = it },
                        label = { Text(stringResource(R.string.exercise_short_cue_label)) },
                        modifier = Modifier.fillMaxWidth(),
                        singleLine = true
                    )
                    OutlinedTextField(
                        value = nameState.value,
                        onValueChange = { nameState.value = it },
                        label = { Text(stringResource(R.string.exercise_name_label), style = MaterialTheme.typography.labelLarge) },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    if (exercise?.exerciseDefinitionId != null) {
                        ContentSubtitle(stringResource(R.string.exercise_name_override_hint))
                    }
                    if (exercise == null) {
                        StandardFilterDropdown(
                            label = stringResource(R.string.exercise_type_label),
                            selectedText = exerciseTypeLabels.getValue(selectedExerciseType.value),
                            items = exerciseTypeItems,
                            onItemSelected = { type ->
                                if (!type.supportsPairedSides) isUnilateral.value = false
                                selectedExerciseType.value = type
                                selectedEquipmentId.value =
                                    if (type == ExerciseType.WEIGHT) viewModel.GENERIC_ID else null
                            },
                            selectedValue = selectedExerciseType.value,
                            modifier = Modifier.fillMaxWidth(),
                            isItemSelected = { it == selectedExerciseType.value }
                        )
                    }
                    SwitchSettingRow(
                        title = stringResource(R.string.exercise_keep_screen_awake),
                        checked = keepScreenOn.value,
                        onCheckedChange = { keepScreenOn.value = it }
                    )
                    OutlinedTextField(
                        value = notesState.value,
                        onValueChange = { notesState.value = it },
                        label = {
                            Text(
                                if (recurringContext != null) {
                                    stringResource(R.string.exercise_prescription_notes_label)
                                } else {
                                    stringResource(R.string.exercise_notes_label)
                                },
                                style = MaterialTheme.typography.labelLarge,
                            )
                        },
                        modifier = Modifier.fillMaxWidth(),
                        minLines = 3,
                        singleLine = false
                    )
                    if (recurringContext != null) {
                        ContentSubtitle(stringResource(R.string.exercise_prescription_notes_hint))
                    }
                }
            }

            if (capabilities.weightHistory) {
                val pendingEquipmentSets = reconcileSetsForEquipmentChange(
                    sets = exercise?.sets ?: emptyList(),
                    previousEquipmentId = exercise?.equipmentId,
                    selectedEquipment = selectedEquipment,
                )
                val trackCandidate = exercise?.copy(
                    name = nameState.value,
                    exerciseType = selectedExerciseType.value,
                    equipmentId = selectedEquipmentId.value,
                    bodyWeightPercentage = bodyWeightPercentage.value.toDoubleOrNull()
                        ?: exercise.bodyWeightPercentage,
                    sets = pendingEquipmentSets,
                ) ?: Exercise(
                    id = UUID(0L, 0L),
                    enabled = true,
                    name = nameState.value,
                    notes = notesState.value,
                    sets = pendingEquipmentSets,
                    exerciseType = selectedExerciseType.value,
                    minReps = minReps.floatValue.toInt(),
                    maxReps = maxReps.floatValue.toInt(),
                    lowerBoundMaxHRPercent = null,
                    upperBoundMaxHRPercent = null,
                    equipmentId = selectedEquipmentId.value,
                    bodyWeightPercentage = bodyWeightPercentage.value.toDoubleOrNull(),
                )
                RecurringExerciseControls(
                    exercise = trackCandidate,
                    family = recurringFamily,
                    trackSelection = RecurringTrackSelection(
                        recurringTrackMode.value,
                        recurringTrackId.value?.let { runCatching { UUID.fromString(it) }.getOrNull() },
                    ),
                    onTrackSelectionChange = {
                        recurringTrackMode.value = it.mode
                        recurringTrackId.value = it.trackId?.toString()
                    },
                    loadHistoryPolicy = recurringLoadPolicy.value,
                    onLoadHistoryPolicyChange = { recurringLoadPolicy.value = it },
                    requiresLoadCalibration = useCalibration,
                    progressionMode = progressionMode.value,
                    modifier = Modifier.fillMaxWidth(),
                )
            }

            if (capabilities.running) {
                Spacer(Modifier.height(Spacing.md))
                FormSectionTitle(text = stringResource(R.string.exercise_running_target))
                StyledCard(modifier = Modifier.fillMaxWidth()) {
                    Column(
                        modifier = Modifier.padding(Spacing.md),
                        verticalArrangement = Arrangement.spacedBy(Spacing.md)
                    ) {
                        StandardFilterDropdown(
                            label = stringResource(R.string.exercise_environment_label),
                            selectedText = if (runningEnvironment.value == RunningEnvironment.OUTDOOR) {
                                stringResource(R.string.exercise_env_outdoor)
                            } else {
                                stringResource(R.string.exercise_env_treadmill)
                            },
                            items = listOf(
                                StandardFilterDropdownItem(RunningEnvironment.OUTDOOR, stringResource(R.string.exercise_env_outdoor)),
                                StandardFilterDropdownItem(RunningEnvironment.TREADMILL, stringResource(R.string.exercise_env_treadmill))
                            ),
                            onItemSelected = { runningEnvironment.value = it },
                            selectedValue = runningEnvironment.value,
                            modifier = Modifier.fillMaxWidth(),
                            isItemSelected = { it == runningEnvironment.value }
                        )
                        StandardFilterDropdown(
                            label = stringResource(R.string.exercise_target_label),
                            selectedText = if (runningTargetType.value == RunningTargetType.TIME) {
                                stringResource(R.string.exercise_target_time)
                            } else {
                                stringResource(R.string.exercise_target_distance)
                            },
                            items = listOf(
                                StandardFilterDropdownItem(RunningTargetType.TIME, stringResource(R.string.exercise_target_time)),
                                StandardFilterDropdownItem(RunningTargetType.DISTANCE, stringResource(R.string.exercise_target_distance))
                            ),
                            onItemSelected = { runningTargetType.value = it },
                            selectedValue = runningTargetType.value,
                            modifier = Modifier.fillMaxWidth(),
                            isItemSelected = { it == runningTargetType.value }
                        )
                        OutlinedTextField(
                            value = runningTargetInput.value,
                            onValueChange = { input ->
                                val normalized = input.replace(',', '.')
                                if (normalized.matches(Regex("^\\d{0,5}(\\.\\d{0,3})?$"))) runningTargetInput.value = normalized
                            },
                            label = {
                                Text(
                                    if (runningTargetType.value == RunningTargetType.TIME) {
                                        stringResource(R.string.exercise_minutes)
                                    } else if (viewModel.workoutStore.distanceUnit == DistanceUnit.KILOMETERS) {
                                        stringResource(R.string.exercise_kilometers)
                                    } else {
                                        stringResource(R.string.exercise_miles)
                                    }
                                )
                            },
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                            modifier = Modifier.fillMaxWidth(),
                            singleLine = true
                        )
                        OutlinedTextField(
                            value = paceInput.value,
                            onValueChange = { paceInput.value = it },
                            label = {
                                Text(stringResource(R.string.running_target_pace_input,
                                    if (paceUnit == DistanceUnit.MILES) "mi" else "km"))
                            },
                            placeholder = { Text("05:30") },
                            isError = invalidPace,
                            supportingText = if (invalidPace) {
                                { Text(stringResource(R.string.running_invalid_pace)) }
                            } else null,
                            modifier = Modifier.fillMaxWidth(),
                            singleLine = true,
                        )
                        Text(
                            stringResource(R.string.exercise_running_target_hint),
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.tertiaryContent
                        )
                    }
                }
            }
            exercise?.movementRef?.let { movement ->
                Spacer(Modifier.height(Spacing.md))
                CollapsibleSection(
                    title = stringResource(R.string.exercise_movement),
                    summary = stringResource(R.string.exercise_movement_summary_with_id, movement.movementId),
                    expanded = expandedMovement,
                    onToggle = { expandedMovement = !expandedMovement }
                ) {
                    ExerciseMovementPreviewPage(
                        movementRef = movement,
                        modifier = Modifier.fillMaxWidth().height(240.dp),
                    )
                }
            }

            if (nameState.value.isNotBlank()) {
                Spacer(Modifier.height(Spacing.md))

                FormSectionTitle(text = stringResource(R.string.exercise_training_setup))
                if (capabilities.timedCues) {
                    StyledCard(modifier = Modifier.fillMaxWidth()) {
                        Column(modifier = Modifier.padding(Spacing.md), verticalArrangement = Arrangement.spacedBy(Spacing.sm)) {
                            Text(stringResource(R.string.exercise_timed_cues), style = MaterialTheme.typography.titleMedium)
                            Text(stringResource(R.string.exercise_timed_cues_hint), style = MaterialTheme.typography.bodySmall)
                            timedCueDrafts.forEachIndexed { index, cue ->
                                OutlinedTextField(
                                    value = cue.time,
                                    onValueChange = { value -> timedCueDrafts = ArrayList(timedCueDrafts.toMutableList().apply { this[index] = cue.copy(time = value) }) },
                                    label = { Text(stringResource(R.string.exercise_timed_cue_time)) },
                                    isError = parseTimedCueTime(cue.time) == null,
                                    modifier = Modifier.fillMaxWidth(),
                                    singleLine = true,
                                )
                                OutlinedTextField(
                                    value = cue.text,
                                    onValueChange = { value -> timedCueDrafts = ArrayList(timedCueDrafts.toMutableList().apply { this[index] = cue.copy(text = value) }) },
                                    label = { Text(stringResource(R.string.exercise_timed_cue_text)) },
                                    isError = cue.text.isBlank(),
                                    modifier = Modifier.fillMaxWidth(),
                                )
                                Button(onClick = { timedCueDrafts = ArrayList(timedCueDrafts.toMutableList().apply { removeAt(index) }) }) { Text(stringResource(R.string.exercise_timed_cue_remove)) }
                            }
                            Button(onClick = { timedCueDrafts = ArrayList(timedCueDrafts + TimedCueDraft("0:00", "")) }) {
                                Text(stringResource(R.string.exercise_timed_cue_add))
                            }
                        }
                    }
                    Spacer(Modifier.height(Spacing.md))
                }
                if (capabilities.cyclingPower && !hasMeter) {
                    Text(stringResource(R.string.cycling_ftp_needs_meter), style = MaterialTheme.typography.bodySmall)
                }
                if (editPower) {
                    StyledCard(modifier = Modifier.fillMaxWidth()) {
                        Column(modifier = Modifier.padding(Spacing.md), verticalArrangement = Arrangement.spacedBy(Spacing.md)) {
                            SwitchSettingRow(
                                title = stringResource(R.string.cycling_ftp_enable),
                                subtitle = stringResource(R.string.cycling_ftp_enable_hint),
                                checked = useFtp.value,
                                onCheckedChange = { useFtp.value = it },
                            )
                            Text(
                                stringResource(if (useFtp.value) R.string.cycling_ftp_target else R.string.cycling_power_target),
                                style = MaterialTheme.typography.titleMedium,
                            )
                            Text(stringResource(R.string.cycling_power_target_hint), style = MaterialTheme.typography.bodySmall)
                            OutlinedTextField(
                                value = powerMinimum.value,
                                onValueChange = { if (it.all(Char::isDigit)) powerMinimum.value = it },
                                label = { Text(stringResource(if (useFtp.value) R.string.cycling_ftp_target_min else R.string.cycling_power_target_min)) },
                                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                                modifier = Modifier.fillMaxWidth(),
                            )
                            OutlinedTextField(
                                value = powerMaximum.value,
                                onValueChange = { if (it.all(Char::isDigit)) powerMaximum.value = it },
                                label = { Text(stringResource(if (useFtp.value) R.string.cycling_ftp_target_max else R.string.cycling_power_target_max)) },
                                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                                modifier = Modifier.fillMaxWidth(),
                            )
                            if (invalidPower) {
                                Text(stringResource(if (useFtp.value) R.string.cycling_ftp_target_invalid else R.string.cycling_power_target_invalid), color = MaterialTheme.colorScheme.errorContent)
                            }
                        }
                    }
                    Spacer(Modifier.height(Spacing.md))
                }
                // ----- Display -----
                if (capabilities.timer) {
                    StyledCard(modifier = Modifier.fillMaxWidth()) {
                        Column(
                            modifier = Modifier.padding(Spacing.md),
                            verticalArrangement = Arrangement.spacedBy(Spacing.md)
                        ) {
                            if (capabilities.durationProgression) {
                                SwitchSettingRow(
                                    title = stringResource(R.string.exercise_duration_progression),
                                    checked = durationProgressionEnabled.value,
                                    onCheckedChange = { durationProgressionEnabled.value = it }
                                )
                                if (durationProgressionEnabled.value) {
                                    Text(stringResource(R.string.exercise_duration_progression_desc), style = MaterialTheme.typography.bodySmall)
                                    Text(stringResource(R.string.exercise_duration_increase, durationIncrement.intValue))
                                    SingleValueStepperRow(value = durationIncrement.intValue, onValueChange = { durationIncrement.intValue = it }, minBound = 1, maxBound = 60, step = 1)
                                    Text(stringResource(R.string.exercise_duration_max, durationMaximum.intValue))
                                    SingleValueStepperRow(value = durationMaximum.intValue, onValueChange = { durationMaximum.intValue = it }, minBound = 1, maxBound = 1440, step = 5)
                                    Text(stringResource(R.string.exercise_duration_sessions, durationSuccesses.intValue))
                                    SingleValueStepperRow(value = durationSuccesses.intValue, onValueChange = { durationSuccesses.intValue = it }, minBound = 1, maxBound = 20, step = 1)
                                    Text(stringResource(R.string.exercise_duration_zone_min, durationZonePercent.intValue))
                                    SingleValueStepperRow(value = durationZonePercent.intValue, onValueChange = { durationZonePercent.intValue = it }, minBound = 1, maxBound = 100, step = 5)
                                    Text(stringResource(R.string.exercise_duration_coverage_min, durationCoveragePercent.intValue))
                                    SingleValueStepperRow(value = durationCoveragePercent.intValue, onValueChange = { durationCoveragePercent.intValue = it }, minBound = 1, maxBound = 100, step = 5)
                                    if (selectedLowerBoundMaxHRPercent.value == null || selectedUpperBoundMaxHRPercent.value == null) {
                                        Text(stringResource(R.string.exercise_duration_needs_target), color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.bodySmall)
                                    }
                                }
                            }
                            SwitchSettingRow(
                                title = stringResource(R.string.exercise_show_countdown_timer),
                                checked = showCountDownTimer.value,
                                onCheckedChange = { showCountDownTimer.value = it }
                            )
                        }
                    }
                    Spacer(Modifier.height(Spacing.md))
                }

                // ----- Equipment -----
                if (capabilities.editEquipment) {
                    val selectedEquipmentName = remember(equipmentItems, selectedEquipmentId.value) {
                        equipmentItems.firstOrNull { it.value == selectedEquipmentId.value }?.label
                            ?: resources.getString(R.string.common_none)
                    }
                    val equipmentSummary = remember(selectedEquipmentName, selectedAccessoryIds.value, accessories) {
                        val accCount = selectedAccessoryIds.value.size
                        val accessoriesSummary = if (accCount == 0) resources.getString(R.string.common_none) else accCount.toString()
                        resources.getString(R.string.exercise_equipment_summary, selectedEquipmentName, accessoriesSummary)
                    }
                    CollapsibleSection(
                        title = stringResource(R.string.exercise_equipment),
                        summary = equipmentSummary,
                        expanded = expandedEquipment,
                        onToggle = { expandedEquipment = !expandedEquipment }
                    ) {
                        Column(verticalArrangement = Arrangement.spacedBy(Spacing.md)) {
                            StandardFilterDropdown<UUID?>(
                                label = stringResource(R.string.exercise_equipment),
                                selectedText = selectedEquipmentName,
                                items = equipmentItems,
                                onItemSelected = { selectedEquipmentId.value = it },
                                selectedValue = selectedEquipmentId.value,
                                modifier = Modifier.fillMaxWidth(),
                                isItemSelected = { it == selectedEquipmentId.value }
                            )
                            if (accessories.isNotEmpty()) {
                                Text(
                                    text = stringResource(R.string.exercise_accessories),
                                    style = MaterialTheme.typography.titleMedium,
                                    modifier = Modifier.padding(bottom = Spacing.sm)
                                )
                                accessories.forEach { accessory ->
                                    val checked = selectedAccessoryIds.value.contains(accessory.id)
                                    AccessorySelectionRow(accessory.name, checked) { selected ->
                                        selectedAccessoryIds.value = if (selected) {
                                            selectedAccessoryIds.value + accessory.id
                                        } else {
                                            selectedAccessoryIds.value - accessory.id
                                        }
                                    }
                                }
                            }
                        }
                    }
                    Spacer(Modifier.height(Spacing.md))
                }

                if (capabilities.editMuscles) {
                    // ----- Target muscles -----
                    val primaryCount = selectedMuscleGroups.value.size
                    val secondaryCount = selectedSecondaryMuscleGroups.value.size
                    val targetMusclesSummary = when {
                        primaryCount == 0 && secondaryCount == 0 ->
                            stringResource(R.string.exercise_no_target_muscles)
                        secondaryCount == 0 ->
                            stringResource(R.string.exercise_target_muscles_summary, primaryCount, 0)
                        primaryCount == 0 ->
                            stringResource(R.string.exercise_target_muscles_summary, 0, secondaryCount)
                        else ->
                            stringResource(R.string.exercise_target_muscles_summary, primaryCount, secondaryCount)
                    }
                    CollapsibleSection(
                        title = stringResource(R.string.exercise_target_muscles),
                        summary = targetMusclesSummary,
                        expanded = expandedTargetMuscles,
                        onToggle = { expandedTargetMuscles = !expandedTargetMuscles }
                    ) {
                        Column(verticalArrangement = Arrangement.spacedBy(Spacing.md)) {
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.End
                            ) {
                                AppPrimaryOutlinedButton(
                                    text = stringResource(R.string.exercise_reset_zoom),
                                    onClick = { resetMuscleMapTrigger++ },
                                    color = MaterialTheme.colorScheme.onSurface
                                )
                            }

                            ZoomableMuscleHeatMap(
                                selectedMuscles = selectedMuscleGroups.value,
                                selectedSecondaryMuscles = selectedSecondaryMuscleGroups.value,
                                onMuscleToggled = { muscle ->
                                    if (isSelectingSecondary) {
                                        selectedMuscleGroups.value = selectedMuscleGroups.value - muscle
                                        selectedSecondaryMuscleGroups.value = if (selectedSecondaryMuscleGroups.value.contains(muscle)) {
                                            selectedSecondaryMuscleGroups.value - muscle
                                        } else {
                                            selectedSecondaryMuscleGroups.value + muscle
                                        }
                                    } else {
                                        selectedSecondaryMuscleGroups.value = selectedSecondaryMuscleGroups.value - muscle
                                        selectedMuscleGroups.value = if (selectedMuscleGroups.value.contains(muscle)) {
                                            selectedMuscleGroups.value - muscle
                                        } else {
                                            selectedMuscleGroups.value + muscle
                                        }
                                    }
                                },
                                onSecondaryMuscleToggled = if (isSelectingSecondary) {
                                    { muscle ->
                                        selectedMuscleGroups.value = selectedMuscleGroups.value - muscle
                                        selectedSecondaryMuscleGroups.value = if (selectedSecondaryMuscleGroups.value.contains(muscle)) {
                                            selectedSecondaryMuscleGroups.value - muscle
                                        } else {
                                            selectedSecondaryMuscleGroups.value + muscle
                                        }
                                    }
                                } else null,
                                resetTrigger = resetMuscleMapTrigger
                            )

                            Text(
                                text = stringResource(R.string.exercise_map_tap_hint),
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.tertiaryContent
                            )
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.spacedBy(Spacing.md)
                            ) {
                                if (!isSelectingSecondary) AppPrimaryButton(
                                    text = stringResource(R.string.exercise_primary_muscles),
                                    onClick = { isSelectingSecondary = false },
                                    modifier = Modifier.weight(1f),
                                    textAlign = TextAlign.Center,
                                ) else AppSecondaryButton(
                                    text = stringResource(R.string.exercise_primary_muscles),
                                    onClick = { isSelectingSecondary = false },
                                    modifier = Modifier.weight(1f),
                                    textAlign = TextAlign.Center,
                                )
                                if (isSelectingSecondary) AppPrimaryButton(
                                    text = stringResource(R.string.exercise_secondary_muscles),
                                    onClick = { isSelectingSecondary = true },
                                    modifier = Modifier.weight(1f),
                                    textAlign = TextAlign.Center,
                                ) else AppSecondaryButton(
                                    text = stringResource(R.string.exercise_secondary_muscles),
                                    onClick = { isSelectingSecondary = true },
                                    modifier = Modifier.weight(1f),
                                    textAlign = TextAlign.Center,
                                )
                            }
                            Text(
                                text = stringResource(R.string.exercise_muscles_explanation),
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.tertiaryContent
                            )
                        }
                    }

                    Spacer(Modifier.height(Spacing.md))
                }
                // ----- Reps (& bodyweight) -----
                if (capabilities.reps) {
                    StyledCard(modifier = Modifier.fillMaxWidth()) {
                        Column(
                            modifier = Modifier.padding(Spacing.md),
                            verticalArrangement = Arrangement.spacedBy(Spacing.md)
                        ) {
                            Column(verticalArrangement = Arrangement.spacedBy(Spacing.md)) {
                                Text(
                                    text = stringResource(
                                        R.string.exercise_reps_range,
                                        minReps.floatValue.toInt(),
                                        maxReps.floatValue.toInt()
                                    ),
                                    style = MaterialTheme.typography.titleMedium
                                )
                                MinMaxStepperRow(
                                    minValue = minReps.floatValue.toInt(),
                                    maxValue = maxReps.floatValue.toInt(),
                                    onMinChange = { minReps.floatValue = it.toFloat() },
                                    onMaxChange = { maxReps.floatValue = it.toFloat() },
                                    minBound = 1,
                                    maxBound = 50,
                                    step = 1
                                )
                            }

                            if (capabilities.editBodyWeight) {
                                OutlinedTextField(
                                    value = bodyWeightPercentage.value,
                                    onValueChange = { input ->
                                        val normalized = input.replace(',', '.')
                                        if (normalized.isEmpty() || (normalized.all { ch -> ch.isDigit() || ch == '.' } && !normalized.startsWith("."))) {
                                            bodyWeightPercentage.value = normalized
                                        }
                                    },
                                    label = { Text(stringResource(R.string.exercise_bodyweight_load_label), style = MaterialTheme.typography.labelLarge) },
                                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                                    modifier = Modifier.fillMaxWidth()
                                )
                            }
                        }
                    }
                    Spacer(Modifier.height(Spacing.md))
                }

                if (capabilities.warmup || capabilities.progression) {
                    val sectionTitle = when {
                        !capabilities.warmup -> R.string.exercise_progression_mode
                        !capabilities.progression -> R.string.exercise_generate_warmup_sets
                        else -> R.string.exercise_warmup_progression
                    }
                    val summary = buildList {
                        if (capabilities.warmup) {
                            val enabledLabel = if (generateWarmupSets.value) R.string.common_on else R.string.common_off
                            add(resources.getString(R.string.exercise_generate_warmup_sets) + ": " + resources.getString(enabledLabel))
                            if (capabilities.editCategory) {
                                val category = exerciseCategoryOptions.first { it.value == selectedExerciseCategory.value }
                                add(resources.getString(R.string.exercise_exercise_category) + ": " + category.label)
                            }
                        }
                        if (capabilities.progression) {
                            val mode = progressionModeOptions.first { it.value == progressionMode.value }
                            add(resources.getString(R.string.exercise_progression_mode) + ": " + mode.label)
                        }
                    }.joinToString("\n")
                    CollapsibleSection(
                        title = stringResource(sectionTitle),
                        summary = summary,
                        expanded = expandedWarmupProgression,
                        onToggle = { expandedWarmupProgression = !expandedWarmupProgression }
                    ) {
                        Column(verticalArrangement = Arrangement.spacedBy(Spacing.md)) {
                            if (capabilities.warmup) {
                                SwitchSettingRow(
                                    title = stringResource(R.string.exercise_generate_warmup_sets),
                                    checked = generateWarmupSets.value,
                                    onCheckedChange = { generateWarmupSets.value = it }
                                )

                                if (capabilities.editCategory) {
                                    val selectedExerciseCategoryLabel =
                                        remember(exerciseCategoryOptions, selectedExerciseCategory.value) {
                                            exerciseCategoryOptions.firstOrNull {
                                                it.value == selectedExerciseCategory.value
                                            }?.label ?: resources.getString(R.string.common_not_set)
                                        }
                                    StandardFilterDropdown<ExerciseCategory?>(
                                        label = stringResource(R.string.exercise_exercise_category),
                                        selectedText = selectedExerciseCategoryLabel,
                                        items = exerciseCategoryOptions,
                                        onItemSelected = { selectedExerciseCategory.value = it },
                                        selectedValue = selectedExerciseCategory.value,
                                        modifier = Modifier.fillMaxWidth(),
                                        isItemSelected = { it == selectedExerciseCategory.value }
                                    )
                                }
                            }

                            if (capabilities.progression) {
                                val selectedProgressionModeLabel =
                                    remember(progressionModeOptions, progressionMode.value) {
                                        progressionModeOptions.firstOrNull { it.value == progressionMode.value }?.label
                                            ?: resources.getString(R.string.common_off)
                                    }
                                StandardFilterDropdown<ProgressionMode>(
                                    label = stringResource(R.string.exercise_progression_mode),
                                    selectedText = selectedProgressionModeLabel,
                                    items = progressionModeOptions,
                                    onItemSelected = { mode ->
                                        progressionMode.value = mode
                                        if (mode != ProgressionMode.OFF) {
                                            requiresLoadCalibration.value = false
                                        }
                                    },
                                    selectedValue = progressionMode.value,
                                    modifier = Modifier.fillMaxWidth(),
                                    isItemSelected = { it == progressionMode.value }
                                )
                            }

                            if (capabilities.progressionActive) {
                                if (capabilities.loadIncrements) {
                                    Column(verticalArrangement = Arrangement.spacedBy(Spacing.md)) {
                                        Text(
                                            text = stringResource(
                                                R.string.exercise_default_load_increase,
                                                (loadJumpDefaultPctState.floatValue * 100).toInt()
                                            ),
                                            style = MaterialTheme.typography.bodyLarge
                                        )
                                        SingleValueStepperRow(
                                            value = (loadJumpDefaultPctState.floatValue * 100).toInt(),
                                            onValueChange = { loadJumpDefaultPctState.floatValue = (it / 100f).coerceIn(0f, 0.10f) },
                                            minBound = 0,
                                            maxBound = 10,
                                            step = 1
                                        )
                                    }

                                    val maxLower = loadJumpDefaultPctState.floatValue
                                    if (loadJumpMaxPctState.floatValue < maxLower) {
                                        loadJumpMaxPctState.floatValue = maxLower
                                    }

                                    Column(verticalArrangement = Arrangement.spacedBy(Spacing.md)) {
                                        Text(
                                            text = stringResource(
                                                R.string.exercise_max_load_increase,
                                                (loadJumpMaxPctState.floatValue * 100).toInt()
                                            ),
                                            style = MaterialTheme.typography.bodyLarge
                                        )
                                        SingleValueStepperRow(
                                            value = (loadJumpMaxPctState.floatValue * 100).toInt(),
                                            onValueChange = { loadJumpMaxPctState.floatValue = (it / 100f).coerceIn(maxLower, 0.25f) },
                                            minBound = (maxLower * 100).toInt(),
                                            maxBound = 25,
                                            step = 1
                                        )
                                    }
                                }

                                Column(verticalArrangement = Arrangement.spacedBy(Spacing.md)) {
                                    Text(
                                        text = stringResource(R.string.exercise_overcap_reps_threshold),
                                        style = MaterialTheme.typography.bodyLarge
                                    )
                                    SingleValueStepperRow(
                                        value = loadJumpOvercapUntilState.intValue,
                                        onValueChange = { loadJumpOvercapUntilState.intValue = it.coerceIn(0, 5) },
                                        minBound = 0,
                                        maxBound = 5,
                                        step = 1
                                    )
                                }

                            }
                        }
                    }

                    Spacer(Modifier.height(Spacing.md))
                }

                if (capabilities.heartRate) {
                    // ----- Heart rate (cardio) -----
                    val selectedHeartRateZoneIndex = when (selectedTargetZone.value) {
                        null -> 0
                        -1 -> 5
                        else -> selectedTargetZone.value!! + 1 // 1..4 -> Zone 2..5
                    }
                    StyledCard(modifier = Modifier.fillMaxWidth()) {
                        Column(
                            modifier = Modifier.padding(Spacing.md),
                            verticalArrangement = Arrangement.spacedBy(Spacing.md)
                        ) {
                            StandardFilterDropdown(
                                label = stringResource(R.string.exercise_target_hr_zone),
                                selectedText = heartRateZones[selectedHeartRateZoneIndex],
                                items = heartRateZoneItems,
                                onItemSelected = { index ->
                                    when (index) {
                                        0 -> { // None
                                            selectedLowerBoundMaxHRPercent.value = null
                                            selectedUpperBoundMaxHRPercent.value = null
                                            selectedTargetZone.value = null
                                        }
                                        in 1..4 -> { // Zone 2..5
                                            val (lower, upper) = zoneRanges[index + 1]
                                            selectedLowerBoundMaxHRPercent.value = lower
                                            selectedUpperBoundMaxHRPercent.value = upper
                                            selectedTargetZone.value = index
                                        }
                                        5 -> { // Custom
                                            selectedLowerBoundMaxHRPercent.value = 50f
                                            selectedUpperBoundMaxHRPercent.value = 60f
                                            selectedTargetZone.value = -1
                                        }
                                    }
                                },
                                selectedValue = selectedHeartRateZoneIndex,
                                modifier = Modifier.fillMaxWidth(),
                                isItemSelected = { it == selectedHeartRateZoneIndex }
                            )

                            if (showCustomTargetZone) {
                                val lb = selectedLowerBoundMaxHRPercent.value ?: 50f
                                val ub = selectedUpperBoundMaxHRPercent.value ?: 60f
                                Text(
                                    text = stringResource(R.string.exercise_custom_hr_zone, lb.toInt(), ub.toInt()),
                                    style = MaterialTheme.typography.titleMedium
                                )
                                MinMaxStepperRow(
                                    minValue = lb.toInt(),
                                    maxValue = ub.toInt(),
                                    onMinChange = { selectedLowerBoundMaxHRPercent.value = it.toFloat() },
                                    onMaxChange = { selectedUpperBoundMaxHRPercent.value = it.toFloat() },
                                    minBound = 1,
                                    maxBound = 100,
                                    step = 5
                                )
                            }
                        }
                    }
                    Spacer(Modifier.height(Spacing.md))
                }

                if (capabilities.pairedSides) {
                    // ----- Unilateral -----
                    StyledCard(modifier = Modifier.fillMaxWidth()) {
                        Column(
                            modifier = Modifier.padding(Spacing.md),
                            verticalArrangement = Arrangement.spacedBy(Spacing.md)
                        ) {
                            SwitchSettingRow(
                                title = stringResource(R.string.exercise_unilateral_title),
                                subtitle = stringResource(R.string.exercise_unilateral_subtitle),
                                checked = isPairedSideEnabled,
                                onCheckedChange = { isUnilateral.value = it }
                            )

                            if (capabilities.perSideReps) {
                                SwitchSettingRow(
                                    title = stringResource(R.string.exercise_per_side_reps),
                                    subtitle = stringResource(R.string.exercise_per_side_reps_hint),
                                    checked = perSideReps.value,
                                    onCheckedChange = { perSideReps.value = it }
                                )
                            }

                            if (isPairedSideEnabled) {
                                Text(stringResource(R.string.exercise_rest_between_sides), style = MaterialTheme.typography.titleMedium)
                                CustomTimePicker(
                                    initialHour = hours,
                                    initialMinute = minutes,
                                    initialSecond = seconds,
                                    onTimeChange = { h, m, s -> hms.value = Triple(h, m, s) }
                                )
                            }
                        }
                    }

                    Spacer(Modifier.height(Spacing.md))
                }

                if (capabilities.advanced) {
                    FormSectionTitle(text = stringResource(R.string.exercise_advanced))
                    Spacer(Modifier.height(Spacing.xs))
                }

                if (capabilities.deload) {
                    val deloadSummary =
                        stringResource(
                            R.string.exercise_deload_failed_before,
                            resolvedDeloadConfig.failedSessionsThreshold ?: resources.getString(R.string.common_off)
                        ) + "\n" +
                            stringResource(
                                R.string.exercise_deload_completed_between,
                                resolvedDeloadConfig.completedSessionsInterval ?: resources.getString(R.string.common_off)
                            ) + "\n" +
                            (if (capabilities.load) {
                                stringResource(
                                    R.string.exercise_deload_weight_line,
                                    formatPercentage(resolvedDeloadConfig.weightFactor * 100)
                                ) + "\n"
                            } else "") +
                            stringResource(R.string.exercise_deload_reps_removed, resolvedDeloadConfig.repsDrop) + "\n" +
                            stringResource(
                                R.string.exercise_deload_work_sets,
                                resolvedDeloadConfig.cutSetsTo ?: resources.getString(R.string.common_all)
                            )
                    CollapsibleSection(
                        title = stringResource(R.string.exercise_deload_overrides),
                        summary = deloadSummary,
                        expanded = expandedDeloadOverrides,
                        onToggle = { expandedDeloadOverrides = !expandedDeloadOverrides }
                    ) {
                        Column(verticalArrangement = Arrangement.spacedBy(Spacing.md)) {
                            Text(
                                text = stringResource(R.string.exercise_deload_override_hint),
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.tertiaryContent
                            )

                            Text(
                                text = stringResource(R.string.exercise_when_to_deload),
                                style = MaterialTheme.typography.titleMedium
                            )

                            SwitchSettingRow(
                                title = stringResource(R.string.exercise_use_global_default),
                                subtitle = stringResource(
                                    R.string.exercise_deload_failed_before,
                                    globalDeloadConfig.failedSessionsThreshold ?: resources.getString(R.string.common_off)
                                ),
                                checked = useGlobalDeloadFailedThreshold.value,
                                onCheckedChange = { useGlobalDeloadFailedThreshold.value = it }
                            )
                            if (!useGlobalDeloadFailedThreshold.value) {
                                OutlinedTextField(
                                    value = deloadFailedSessionsThresholdState.value,
                                    onValueChange = { input ->
                                        if (input.isEmpty() || input.all { it.isDigit() }) {
                                            deloadFailedSessionsThresholdState.value = input
                                        }
                                    },
                                    label = { Text(stringResource(R.string.exercise_deload_failed_label)) },
                                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                                    modifier = Modifier.fillMaxWidth()
                                )
                            }

                            SwitchSettingRow(
                                title = stringResource(R.string.exercise_use_global_default),
                                subtitle = stringResource(
                                    R.string.exercise_deload_completed_between,
                                    globalDeloadConfig.completedSessionsInterval ?: resources.getString(R.string.common_off)
                                ),
                                checked = useGlobalDeloadCompletedInterval.value,
                                onCheckedChange = { useGlobalDeloadCompletedInterval.value = it }
                            )
                            if (!useGlobalDeloadCompletedInterval.value) {
                                OutlinedTextField(
                                    value = deloadCompletedSessionsIntervalState.value,
                                    onValueChange = { input ->
                                        if (input.isEmpty() || input.all { it.isDigit() }) {
                                            deloadCompletedSessionsIntervalState.value = input
                                        }
                                    },
                                    label = { Text(stringResource(R.string.exercise_deload_completed_label)) },
                                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                                    modifier = Modifier.fillMaxWidth()
                                )
                            }

                            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)

                            Text(
                                text = stringResource(R.string.exercise_deload_adjustments),
                                style = MaterialTheme.typography.titleMedium
                            )

                            if (capabilities.load) {
                                SwitchSettingRow(
                                    title = stringResource(R.string.exercise_use_global_default),
                                    subtitle = stringResource(
                                        R.string.exercise_deload_weight_line,
                                        formatPercentage(globalDeloadConfig.weightFactor * 100)
                                    ),
                                    checked = useGlobalDeloadWeightFactor.value,
                                    onCheckedChange = { useGlobalDeloadWeightFactor.value = it }
                                )
                                if (!useGlobalDeloadWeightFactor.value) {
                                    OutlinedTextField(
                                        value = deloadWeightFactorState.value,
                                        onValueChange = { input ->
                                            val normalized = input.replace(',', '.')
                                            if (
                                                normalized.isEmpty() ||
                                                (normalized.count { it == '.' } <= 1 &&
                                                    normalized.all { it.isDigit() || it == '.' } &&
                                                    !normalized.startsWith(".") &&
                                                    (normalized.toDoubleOrNull() ?: 0.0) <= 100.0)
                                            ) {
                                                deloadWeightFactorState.value = normalized
                                            }
                                        },
                                        label = { Text(stringResource(R.string.exercise_deload_weight_label)) },
                                        supportingText = { Text(stringResource(R.string.exercise_deload_weight_support)) },
                                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                                        modifier = Modifier.fillMaxWidth()
                                    )
                                }
                            }

                            SwitchSettingRow(
                                title = stringResource(R.string.exercise_use_global_default),
                                subtitle = stringResource(R.string.exercise_deload_reps_removed, globalDeloadConfig.repsDrop),
                                checked = useGlobalDeloadRepsDrop.value,
                                onCheckedChange = { useGlobalDeloadRepsDrop.value = it }
                            )
                            if (!useGlobalDeloadRepsDrop.value) {
                                OutlinedTextField(
                                    value = deloadRepsDropState.value,
                                    onValueChange = { input ->
                                        if (input.isEmpty() || input.all { it.isDigit() }) {
                                            deloadRepsDropState.value = input
                                        }
                                    },
                                    label = { Text(stringResource(R.string.exercise_deload_reps_label)) },
                                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                                    modifier = Modifier.fillMaxWidth()
                                )
                            }

                            SwitchSettingRow(
                                title = stringResource(R.string.exercise_use_global_default),
                                subtitle = stringResource(
                                    R.string.exercise_deload_work_sets,
                                    globalDeloadConfig.cutSetsTo ?: resources.getString(R.string.common_all)
                                ),
                                checked = useGlobalDeloadCutSetsTo.value,
                                onCheckedChange = { useGlobalDeloadCutSetsTo.value = it }
                            )
                            if (!useGlobalDeloadCutSetsTo.value) {
                                OutlinedTextField(
                                    value = deloadCutSetsToState.value,
                                    onValueChange = { input ->
                                        if (input.isEmpty() || input.all { it.isDigit() }) {
                                            deloadCutSetsToState.value = input
                                        }
                                    },
                                    label = { Text(stringResource(R.string.exercise_deload_cut_sets_label)) },
                                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                                    modifier = Modifier.fillMaxWidth()
                                )
                            }

                            Text(
                                text = stringResource(R.string.exercise_deload_trigger_hint),
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.tertiaryContent
                            )
                        }
                    }
                    Spacer(Modifier.height(Spacing.md))
                }

                // ----- Calibration -----
                if (capabilities.calibration) {
                    CollapsibleSection(
                        title = stringResource(R.string.exercise_calibration),
                        summary = stringResource(
                            R.string.exercise_calibration_mode_summary,
                            if (requiresLoadCalibration.value) resources.getString(R.string.common_on) else resources.getString(R.string.common_off)
                        ),
                        expanded = expandedCalibration,
                        onToggle = { expandedCalibration = !expandedCalibration }
                    ) {
                        Column(verticalArrangement = Arrangement.spacedBy(Spacing.md)) {
                            Text(
                                text = stringResource(R.string.exercise_calibration_desc),
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.tertiaryContent
                            )
                            SwitchSettingRow(
                                title = stringResource(R.string.exercise_use_calibration),
                                subtitle = stringResource(R.string.exercise_calibration_subtitle),
                                checked = requiresLoadCalibration.value,
                                onCheckedChange = {
                                    requiresLoadCalibration.value = it
                                    if (it) {
                                        progressionMode.value = ProgressionMode.OFF
                                    }
                                }
                            )
                        }
                    }
                    Spacer(Modifier.height(Spacing.md))
                }
            } // end gating: nameState.value.isNotBlank()

            if (nameState.value.isBlank()) {
                Text(
                    text = stringResource(R.string.exercise_name_required_hint),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.tertiaryContent,
                    modifier = Modifier.padding(top = Spacing.md)
                )
            }

            Spacer(Modifier.height(Spacing.xl))

            val intraSetRestSeconds = TimeConverter.hmsToTotalSeconds(hours, minutes, seconds)
            val pairedSideRestSeconds = pairedSideRestForSave(
                exerciseType = selectedExerciseType.value,
                isUnilateral = isUnilateral.value,
                intraSetRestSeconds = intraSetRestSeconds
            )
            val canBeSaved =
                nameState.value.isNotBlank() &&
                    activeCues.all { parseTimedCueTime(it.time) != null && it.text.isNotBlank() } &&
                    !invalidPower &&
                    (!capabilities.equipmentRequired || capabilities.load) &&
                    (!capabilities.running || (!invalidPace && runningTargetInput.value.toDoubleOrNull()?.let { it > 0.0 } == true))

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(Spacing.md),
                verticalAlignment = Alignment.CenterVertically
            ) {
                AppSecondaryButton(
                    text = stringResource(R.string.common_cancel),
                    onClick = onCancel,
                    modifier = Modifier.weight(1f)
                )

                AppPrimaryButton(
                    text = stringResource(R.string.common_save),
                    onClick = {
                        val bodyWeightPercentageValue = bodyWeightPercentageForSave(
                            originalValue = exercise?.bodyWeightPercentage,
                            input = bodyWeightPercentage.value,
                            preserveOriginal = exercise != null,
                        )
                        val savedMuscleGroups = nullableSelectionForSave(
                            exercise?.muscleGroups,
                            selectedMuscleGroups.value,
                            emptySet(),
                        )
                        val savedSecondaryMuscleGroups = nullableSelectionForSave(
                            exercise?.secondaryMuscleGroups,
                            selectedSecondaryMuscleGroups.value,
                            emptySet(),
                        )
                        val savedAccessoryEquipmentIds = nullableSelectionForSave(
                            exercise?.requiredAccessoryEquipmentIds,
                            selectedAccessoryIds.value,
                            emptyList(),
                        )
                        fun normalizeSetSubCategory(subCategory: SetSubCategory): SetSubCategory {
                            return if (useCalibration) {
                                when (subCategory) {
                                    SetSubCategory.WorkSet,
                                    SetSubCategory.CalibrationSet -> SetSubCategory.CalibrationPendingSet
                                    else -> subCategory
                                }
                            } else {
                                when (subCategory) {
                                    SetSubCategory.CalibrationPendingSet,
                                    SetSubCategory.CalibrationSet -> SetSubCategory.WorkSet
                                    else -> subCategory
                                }
                            }
                        }
                        val durationProgressionConfig = if (durationProgressionEnabled.value && capabilities.durationProgression) {
                            DurationProgressionConfig(durationIncrement.intValue, durationMaximum.intValue,
                                durationSuccesses.intValue, durationZonePercent.intValue, durationCoveragePercent.intValue)
                        } else null
                        val equipmentAdjustedSets = reconcileSetsForEquipmentChange(
                            sets = exercise?.sets ?: emptyList(),
                            previousEquipmentId = exercise?.equipmentId,
                            selectedEquipment = selectedEquipment
                        )
                        val normalizedSets = equipmentAdjustedSets.map { set ->
                            when (set) {
                                is WeightSet -> set.copy(
                                    subCategory = normalizeSetSubCategory(set.subCategory)
                                )
                                is BodyWeightSet -> set.copy(
                                    subCategory = normalizeSetSubCategory(set.subCategory)
                                )

                                is TimedDurationSet -> if (exercise?.durationProgression != durationProgressionConfig) {
                                    set.copy(durationProgressionSnapshot = null)
                                } else set
                                else -> set
                            }
                        }.ifEmpty {
                            if (capabilities.running) {
                                listOf(
                                    RunningSet(
                                        id = UUID.randomUUID(),
                                        shouldReapplyHistoryToSet = false
                                    )
                                )
                            } else {
                                emptyList()
                            }
                        }
                        val deloadFailedSessionsThreshold = if (useGlobalDeloadFailedThreshold.value) {
                            null
                        } else {
                            deloadFailedSessionsThresholdState.value.toIntOrNull()
                        }
                        val deloadCompletedSessionsInterval = if (useGlobalDeloadCompletedInterval.value) {
                            null
                        } else {
                            deloadCompletedSessionsIntervalState.value.toIntOrNull()
                        }
                        val deloadWeightFactor = if (useGlobalDeloadWeightFactor.value) {
                            null
                        } else {
                            deloadWeightFactorState.value.toDoubleOrNull()?.div(100)
                        }
                        val deloadRepsDrop = if (useGlobalDeloadRepsDrop.value) {
                            null
                        } else {
                            deloadRepsDropState.value.toIntOrNull()
                        }
                        val deloadCutSetsTo = if (useGlobalDeloadCutSetsTo.value) {
                            null
                        } else {
                            deloadCutSetsToState.value.toIntOrNull()
                        }
                        val newExercise = Exercise(
                            id = exercise?.id ?: UUID.randomUUID(),
                            enabled = exercise?.enabled ?: true,
                            name = nameState.value.trim(),
                            notes = if (exercise?.exerciseDefinitionId != null) {
                                exercise.notes
                            } else {
                                notesState.value.trim()
                            },
                            shortCue = shortCueState.value.trim().takeIf { it.isNotEmpty() },
                            sets = normalizedSets,
                            exerciseType = selectedExerciseType.value,
                            minReps = if (capabilities.reps) minReps.floatValue.toInt() else exercise?.minReps ?: 6,
                            maxReps = if (capabilities.reps) maxReps.floatValue.toInt() else exercise?.maxReps ?: 12,
                            lowerBoundMaxHRPercent = selectedLowerBoundMaxHRPercent.value?.takeIf { capabilities.heartRate }?.round(2),
                            upperBoundMaxHRPercent = selectedUpperBoundMaxHRPercent.value?.takeIf { capabilities.heartRate }?.round(2),
                            timedCues = activeCues.map { cue ->
                                com.gabstra.myworkoutassistant.shared.workout.TimedExerciseCue(parseTimedCueTime(cue.time)!!, cue.text.trim())
                            },
                            ftpTest20Min = exercise?.ftpTest20Min == true && selectedExerciseType.value == ExerciseType.COUNTDOWN,
                            cyclingFtpEnabled = capabilities.timer && (if (editPower) useFtp.value else exercise?.cyclingFtpEnabled == true),
                            cyclingFtpTarget = when {
                                !capabilities.timer -> null
                                !editPower -> exercise?.cyclingFtpTarget
                                useFtp.value && minimumPower != null && maximumPower != null ->
                                    CyclingFtpTarget(minimumPower, maximumPower)
                                else -> null
                            },
                            cyclingPowerTarget = when {
                                !capabilities.timer -> null
                                !editPower -> exercise?.cyclingPowerTarget
                                !useFtp.value && minimumPower != null && maximumPower != null ->
                                    com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerTarget(minimumPower, maximumPower)
                                else -> null
                            },
                            equipmentId = selectedEquipment?.id,
                            // Preserve inactive definition fields: changing null to zero (or vice
                            // versa) would create a new library variation on an unrelated edit.
                            bodyWeightPercentage = if (capabilities.editBodyWeight) {
                                bodyWeightPercentageValue
                            } else exercise?.bodyWeightPercentage,
                            generateWarmUpSets = capabilities.warmup && generateWarmupSets.value,
                            progressionMode = if (capabilities.progression) progressionMode.value else ProgressionMode.OFF,
                            durationProgression = durationProgressionConfig,
                            keepScreenOn = keepScreenOn.value,
                            showCountDownTimer = capabilities.timer && showCountDownTimer.value,
                            intraSetRestInSeconds = pairedSideRestSeconds,
                            repCountingMode = if (capabilities.reps &&
                                (isPairedSideEnabled || perSideReps.value)
                            ) RepCountingMode.PER_SIDE else RepCountingMode.TOTAL,
                            timedPerSide = capabilities.timer && pairedSideRestSeconds != null,
                            loadJumpDefaultPct = if (capabilities.loadIncrements) loadJumpDefaultPctState.floatValue.toDouble().round(2) else exercise?.loadJumpDefaultPct,
                            loadJumpMaxPct = if (capabilities.loadIncrements) loadJumpMaxPctState.floatValue.toDouble().round(2) else exercise?.loadJumpMaxPct,
                            loadJumpOvercapUntil = if (capabilities.deload) loadJumpOvercapUntilState.intValue else exercise?.loadJumpOvercapUntil,
                            muscleGroups = savedMuscleGroups,
                            secondaryMuscleGroups = savedSecondaryMuscleGroups,
                            requiredAccessoryEquipmentIds = if (capabilities.editEquipment) {
                                savedAccessoryEquipmentIds
                            } else exercise?.requiredAccessoryEquipmentIds,
                            requiresLoadCalibration = useCalibration,
                            recurringExerciseId = exercise?.recurringExerciseId,
                            loadHistoryPolicy = exercise?.loadHistoryPolicy ?: LoadHistoryPolicy.NONE,
                            exerciseCategory = if (capabilities.editCategory) selectedExerciseCategory.value else exercise?.exerciseCategory,
                            deloadFailedSessionsThreshold = if (capabilities.deload) deloadFailedSessionsThreshold else exercise?.deloadFailedSessionsThreshold,
                            deloadCompletedSessionsInterval = if (capabilities.deload) deloadCompletedSessionsInterval else exercise?.deloadCompletedSessionsInterval,
                            deloadWeightFactor = if (capabilities.loadIncrements) deloadWeightFactor else exercise?.deloadWeightFactor,
                            deloadRepsDrop = if (capabilities.deload) deloadRepsDrop else exercise?.deloadRepsDrop,
                            deloadCutSetsTo = if (capabilities.deload) deloadCutSetsTo else exercise?.deloadCutSetsTo,
                            movementRef = exercise?.movementRef,
                            runningPrescription = if (capabilities.running) {
                                val enteredTarget = runningTargetInput.value.toDoubleOrNull() ?: 0.0
                                val canonicalValue = when (runningTargetType.value) {
                                    RunningTargetType.TIME -> enteredTarget * 60.0
                                    RunningTargetType.DISTANCE -> enteredTarget * when (viewModel.workoutStore.distanceUnit) {
                                        DistanceUnit.KILOMETERS -> 1000.0
                                        DistanceUnit.MILES -> 1609.344
                                    }
                                }
                                RunningPrescription(runningEnvironment.value, runningTargetType.value, canonicalValue, targetPace)
                            } else null,
                            exerciseDefinitionId = exercise?.exerciseDefinitionId,
                            previousDefinitionId = exercise?.previousDefinitionId,
                            nameOverride = linkedDefinition?.let { definition ->
                                nameState.value.trim().takeIf { it != definition.name }
                            },
                            placementNotes = if (exercise?.exerciseDefinitionId != null) {
                                notesState.value.trim().let { note ->
                                    if (note.isEmpty() && exercise.placementNotes == null) null else note
                                }
                            } else {
                                exercise?.placementNotes
                            },
                        )
                        val savedExercise = sanitizeRecurringTrackMetadata(
                            exercise = newExercise,
                            originalExercise = exercise,
                            isRecurringWorkout = recurringContext != null,
                            family = recurringFamily,
                        )
                        val recurringEdit = if (capabilities.weightHistory) {
                            val selection = normalizeRecurringTrackSelection(
                                RecurringTrackSelection(
                                    recurringTrackMode.value,
                                    recurringTrackId.value?.let { value ->
                                        runCatching { UUID.fromString(value) }.getOrNull()
                                    },
                                ),
                                RecurringWorkoutAuthoring.compatibleTrackChoices(savedExercise, recurringFamily)
                                    .mapTo(mutableSetOf()) { choice -> choice.trackId },
                            )
                            RecurringExerciseEdit(
                                trackSelection = selection,
                                loadHistoryPolicy = recurringLoadPolicyFor(
                                    recurringLoadPolicy.value,
                                    savedExercise.exerciseType,
                                    selection,
                                    savedExercise.hasLoadableWorkingSets(),
                                ),
                            )
                        } else null
                        onExerciseUpsert(savedExercise, recurringEdit)
                    },
                    enabled = canBeSaved,
                    modifier = Modifier.weight(1f)
                )
            }

            Spacer(Modifier.height(Spacing.xl))
        }
    }
    LoadingOverlay(isVisible = rememberDebouncedSavingVisible(isSaving), text = stringResource(R.string.common_saving))
    }
}


