package com.gabstra.myworkoutassistant.composables

import com.gabstra.myworkoutassistant.shared.formatWeight
import com.gabstra.myworkoutassistant.shared.workoutcomponents.formatReps
import com.gabstra.myworkoutassistant.shared.workoutcomponents.formatRepTarget
import android.content.res.Resources
import androidx.compose.foundation.basicMarquee
import com.gabstra.myworkoutassistant.ui.theme.tertiaryContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.formatTime
import com.gabstra.myworkoutassistant.ui.theme.inactiveItemContent
import com.gabstra.myworkoutassistant.shared.RestHistory
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.getNewSetFromSetHistory
import com.gabstra.myworkoutassistant.shared.equipments.WeightLoadedEquipment
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.sets.WeightedEffortSet
import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.running.DistanceUnit
import com.gabstra.myworkoutassistant.shared.running.formatRunningPace
import com.gabstra.myworkoutassistant.shared.sets.RunningSet
import com.gabstra.myworkoutassistant.shared.sets.Set
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.utils.CalibrationHelper
import com.gabstra.myworkoutassistant.shared.workout.calibration.CalibrationUiLabels
import com.gabstra.myworkoutassistant.shared.workout.display.EnglishWorkoutRestRowFormat
import com.gabstra.myworkoutassistant.shared.workout.display.buildUnilateralSideLabel
import com.gabstra.myworkoutassistant.shared.workout.display.formatWorkoutRestRowLabel
import com.gabstra.myworkoutassistant.shared.workout.history.SessionTimelineItem
import com.gabstra.myworkoutassistant.shared.workout.history.mergeSessionTimeline
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import java.util.UUID

fun formatTargetRepRange(minReps: Int, maxReps: Int): String? {
    if (minReps <= 0 || maxReps < minReps) return null
    return if (minReps == maxReps) minReps.toString() else "$minReps-$maxReps"
}

@Composable
fun historyExerciseNameTextStyle(): TextStyle =
    MaterialTheme.typography.titleMedium

fun buildExerciseTemplateRows(
    sets: List<Set>,
    exercise: Exercise,
    equipment: WeightLoadedEquipment?,
    tbdText: String = CalibrationUiLabels.Tbd,
    restRowFormat: String = EnglishWorkoutRestRowFormat,
    distanceUnit: DistanceUnit = DistanceUnit.KILOMETERS,
): List<SetTableRowUiModel> =
    buildExerciseTemplatePreviewItems(
        sets = sets,
        exercise = exercise,
        equipment = equipment,
        tbdText = tbdText,
        restRowFormat = restRowFormat,
        distanceUnit = distanceUnit,
    ).flatMap { it.rows }

fun buildExerciseTemplatePreviewItems(
    sets: List<Set>,
    exercise: Exercise,
    equipment: WeightLoadedEquipment?,
    tbdText: String = CalibrationUiLabels.Tbd,
    restRowFormat: String = EnglishWorkoutRestRowFormat,
    distanceUnit: DistanceUnit = DistanceUnit.KILOMETERS,
): List<SetPreviewItemUiModel> {
    val previewItems = mutableListOf<SetPreviewItemUiModel>()
    val identifierCounter = SetRowIdentifierCounter()
    sets.forEach { set ->
        when (set) {
            is RestSet -> {
                previewItems += SetPreviewItemUiModel(
                    setId = set.id,
                    rows = listOf(
                        SetTableRowUiModel.Rest(
                            text = formatWorkoutRestRowLabel(set.timeInSeconds, restRowFormat),
                        )
                    ),
                )
            }

            is WeightSet -> {
                val subCategory = resolveSetSubCategory(set)
                val isCalibrationManagedWorkSet = CalibrationHelper.isCalibrationManagedWorkSet(
                    exercise = exercise,
                    set = set
                )
                val weightText = if (isCalibrationManagedWorkSet) {
                    tbdText
                } else {
                    equipment?.formatWeight(set.weight) ?: "${set.weight} kg"
                }
                previewItems += buildTemplatePreviewItem(
                    set = set,
                    exercise = exercise,
                    restRowFormat = restRowFormat,
                    row = SetTableRowUiModel.Data(
                        identifier = identifierCounter.nextIdentifier(subCategory),
                        primaryValue = weightText,
                        secondaryValue = exercise.formatReps(set.reps),
                    ),
                )
            }

            is BodyWeightSet -> {
                val subCategory = resolveSetSubCategory(set)
                val isCalibrationManagedWorkSet = CalibrationHelper.isCalibrationManagedWorkSet(
                    exercise = exercise,
                    set = set
                )
                val weightText = when {
                    isCalibrationManagedWorkSet -> tbdText
                    set.additionalWeight > 0 -> equipment?.formatWeight(set.additionalWeight)
                        ?: "${set.additionalWeight} kg"
                    else -> "BW"
                }
                previewItems += buildTemplatePreviewItem(
                    set = set,
                    exercise = exercise,
                    restRowFormat = restRowFormat,
                    row = SetTableRowUiModel.Data(
                        identifier = identifierCounter.nextIdentifier(subCategory),
                        primaryValue = weightText,
                        secondaryValue = exercise.formatReps(set.reps),
                    ),
                )
            }

            is TimedDurationSet -> {
                val targetWeightText = set.targetWeight?.let { equipment?.formatWeight(it) ?: "$it kg" }
                previewItems += buildTemplatePreviewItem(
                    set = set,
                    exercise = exercise,
                    restRowFormat = restRowFormat,
                    row = SetTableRowUiModel.Data(
                        identifier = identifierCounter.nextIdentifier(null),
                        primaryValue = targetWeightText ?: formatTime(set.timeInMillis / 1000),
                        secondaryValue = targetWeightText?.let { formatTime(set.timeInMillis / 1000) },
                        primaryLabel = if (targetWeightText != null) "LOAD" else "DURATION",
                        secondaryLabel = if (targetWeightText != null) "DURATION" else null,
                    ),
                )
            }

            is WeightedEffortSet -> {
                val distance = set.targetDistanceMeters?.toString()?.removeSuffix(".0")
                val duration = set.timeInMillis?.let { formatTime(it / 1000) }
                val load = set.targetWeight?.let { equipment?.formatWeight(it) ?: formatWeight(it) }
                val effort = listOfNotNull(distance, duration).joinToString(" / ").ifEmpty { null }
                val effortLabel = when {
                    distance != null && duration != null -> "DISTANCE_TIME"
                    distance != null -> "DISTANCE"
                    else -> "DURATION"
                }
                previewItems += SetPreviewItemUiModel(
                    setId = set.id,
                    rows = listOf(
                        SetTableRowUiModel.Data(
                            identifier = identifierCounter.nextIdentifier(null),
                            primaryValue = load ?: effort ?: "-",
                            secondaryValue = if (load != null) effort else null,
                            primaryLabel = if (load != null) "LOAD" else effortLabel,
                            secondaryLabel = if (load != null && effort != null) effortLabel else null,
                        )
                    ),
                )
            }

            is EnduranceSet -> {
                val targetWeightText = set.targetWeight?.let { equipment?.formatWeight(it) ?: "$it kg" }
                previewItems += buildTemplatePreviewItem(
                    set = set,
                    exercise = exercise,
                    restRowFormat = restRowFormat,
                    row = SetTableRowUiModel.Data(
                        identifier = identifierCounter.nextIdentifier(null),
                        primaryValue = targetWeightText ?: formatTime(set.timeInMillis / 1000),
                        secondaryValue = targetWeightText?.let { formatTime(set.timeInMillis / 1000) },
                        primaryLabel = if (targetWeightText != null) "LOAD" else "DURATION",
                        secondaryLabel = if (targetWeightText != null) "DURATION" else null,
                    ),
                )
            }

            is RunningSet -> {
                val prescription = exercise.runningPrescription
                val isDistance = prescription?.targetType == com.gabstra.myworkoutassistant.shared.running.RunningTargetType.DISTANCE
                val miles = distanceUnit == DistanceUnit.MILES
                val pace = prescription?.targetPaceSecondsPerKilometer?.let { formatRunningPace(it, distanceUnit) }
                val goalText = when {
                    prescription == null -> "RUN"
                    isDistance ->
                        String.format(java.util.Locale.US, "%.2f", prescription.targetValue / (if (miles) 1609.344 else 1000.0))
                    else -> formatTime(prescription.targetValue.toInt())
                }
                previewItems += SetPreviewItemUiModel(
                    setId = set.id,
                    rows = listOf(
                        SetTableRowUiModel.Data(
                            identifier = identifierCounter.nextIdentifier(null),
                            primaryValue = goalText,
                            primaryLabel = when {
                                !isDistance -> "RUN"
                                miles -> "RUN_DISTANCE_MI"
                                else -> "RUN_DISTANCE"
                            },
                            secondaryValue = pace,
                            secondaryLabel = pace?.let { if (miles) "RUN_PACE_MI" else "RUN_PACE" },
                        )
                    ),
                )
            }
        }
    }
    return previewItems
}

private fun buildTemplatePreviewItem(
    set: Set,
    exercise: Exercise,
    restRowFormat: String,
    row: SetTableRowUiModel.Data,
): SetPreviewItemUiModel {
    if (!shouldDuplicateUnilateralTemplateRow(exercise, set)) {
        return SetPreviewItemUiModel(
            setId = set.id,
            rows = listOf(row),
        )
    }

    val intraSetRestSeconds = exercise.intraSetRestInSeconds ?: 0
    val leftBadge = buildUnilateralSideLabel(sideIndex = 1u, intraSetTotal = 2u).orEmpty()
    val rightBadge = buildUnilateralSideLabel(sideIndex = 2u, intraSetTotal = 2u).orEmpty()
    val groupedRows = mutableListOf<SetTableRowUiModel>()
    groupedRows += row.copy(identifier = row.identifier + leftBadge)
    if (intraSetRestSeconds > 0) {
        groupedRows += SetTableRowUiModel.Rest(
            formatWorkoutRestRowLabel(intraSetRestSeconds, restRowFormat)
        )
    }
    groupedRows += row.copy(identifier = row.identifier + rightBadge)
    return SetPreviewItemUiModel(
        setId = set.id,
        rows = groupedRows,
        usesDashedContainer = true,
        isGroupedUnilateral = true,
    )
}

internal fun buildExerciseHistoryRows(
    exercise: Exercise,
    equipment: WeightLoadedEquipment?,
    setHistories: List<SetHistory>,
    intraExerciseRestHistories: List<RestHistory>,
    showRest: Boolean,
    resources: Resources? = null,
    restRowFormat: String = EnglishWorkoutRestRowFormat,
): List<SetTableRowUiModel> {
    val rows = mutableListOf<SetTableRowUiModel>()
    val mergedTimeline = mergeSessionTimeline(
        completedSetHistories(setHistories),
        intraExerciseRestHistories,
    )
    val identifierResolver = HistoricalSetDisplayIdentifierResolver(
        setHistories = mergedTimeline.mapNotNull { item ->
            val setStep = item as? SessionTimelineItem.SetStep ?: return@mapNotNull null
            setStep.history.takeUnless { it.setData is RestSetData }
        }
    )
    var index = 0
    while (index < mergedTimeline.size) {
        val item = mergedTimeline[index]
        when (item) {
            is SessionTimelineItem.RestStep -> {
                if (showRest) {
                    rows += SetTableRowUiModel.Rest(
                        text = formatRestHistoryDisplayLine(item.history, resources)
                    )
                }
                index += 1
            }

            is SessionTimelineItem.SetStep -> {
                val history = item.history
                val setData = history.setData
                if (setData is RestSetData) {
                    if (showRest) {
                        rows += SetTableRowUiModel.Rest(
                            text = formatHistoricalRestValue(history, resources)
                        )
                    }
                    index += 1
                    continue
                }

                val followingRestText = mergedTimeline.getOrNull(index + 1)
                    ?.let { nextItem ->
                        val restStep = nextItem as? SessionTimelineItem.RestStep ?: return@let null
                        if (!showRest) return@let null
                        formatRestHistoryDisplayLine(restStep.history, resources)
                    }

                val identifier = identifierResolver.resolve(history)
                val set = getNewSetFromSetHistory(history)
                when (setData) {
                    is WeightSetData -> {
                        val weightSet = set as WeightSet
                        val isCalibrationSet = CalibrationHelper.isCalibrationSetBySubCategory(weightSet)
                        val weightText = equipment?.formatWeight(setData.actualWeight)
                            ?: "${setData.actualWeight} kg"
                        val secondaryReps = if (isCalibrationSet && setData.calibrationRIR != null) {
                            "${exercise.formatReps(setData.actualReps)} (RIR ${setData.calibrationRIR})"
                        } else {
                            exercise.formatReps(setData.actualReps)
                        }
                        appendHistoricalDataRows(
                            rows = rows,
                            exercise = exercise,
                            setData = setData,
                            followingRestText = followingRestText,
                            restRowFormat = restRowFormat,
                            row = SetTableRowUiModel.Data(
                                identifier = identifier,
                                primaryValue = weightText,
                                secondaryValue = secondaryReps,
                            ),
                        )
                    }

                    is BodyWeightSetData -> {
                        val bodyWeightSet = set as BodyWeightSet
                        val isCalibrationSet = CalibrationHelper.isCalibrationSetBySubCategory(bodyWeightSet)
                        val weightText = formatHistoricalBodyWeightSetValue(
                            setData = setData,
                            equipment = equipment
                        )
                        val secondaryReps = if (isCalibrationSet && setData.calibrationRIR != null) {
                            "${exercise.formatReps(setData.actualReps)} (RIR ${setData.calibrationRIR})"
                        } else {
                            exercise.formatReps(setData.actualReps)
                        }
                        appendHistoricalDataRows(
                            rows = rows,
                            exercise = exercise,
                            setData = setData,
                            followingRestText = followingRestText,
                            restRowFormat = restRowFormat,
                            row = SetTableRowUiModel.Data(
                                identifier = identifier,
                                primaryValue = weightText,
                                secondaryValue = secondaryReps,
                            ),
                        )
                    }

                    is com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData -> {
                        val actualWeightText = setData.actualWeight?.let { equipment?.formatWeight(it) ?: "$it kg" }
                        appendHistoricalDataRows(
                            rows = rows,
                            exercise = exercise,
                            setData = null,
                            followingRestText = followingRestText,
                            restRowFormat = restRowFormat,
                            row = SetTableRowUiModel.Data(
                                identifier = identifier,
                                primaryValue = actualWeightText ?: formatHistoricalTimedSetValue(
                                    startTimer = setData.startTimer,
                                    endTimer = setData.endTimer,
                                ),
                                secondaryValue = actualWeightText?.let { formatHistoricalTimedSetValue(setData.startTimer, setData.endTimer) },
                                primaryLabel = if (actualWeightText != null) "LOAD" else "DURATION",
                                secondaryLabel = if (actualWeightText != null) "DURATION" else null,
                            ),
                        )
                    }

                    is com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData -> {
                        val actualWeightText = setData.actualWeight?.let { equipment?.formatWeight(it) ?: "$it kg" }
                        appendHistoricalDataRows(
                            rows = rows,
                            exercise = exercise,
                            setData = null,
                            followingRestText = followingRestText,
                            restRowFormat = restRowFormat,
                            row = SetTableRowUiModel.Data(
                                identifier = identifier,
                                primaryValue = actualWeightText ?: formatHistoricalTimedSetValue(
                                    startTimer = setData.startTimer,
                                    endTimer = setData.endTimer,
                                ),
                                secondaryValue = actualWeightText?.let { formatHistoricalTimedSetValue(setData.startTimer, setData.endTimer) },
                                primaryLabel = if (actualWeightText != null) "LOAD" else "DURATION",
                                secondaryLabel = if (actualWeightText != null) "DURATION" else null,
                            ),
                        )
                    }

                    is com.gabstra.myworkoutassistant.shared.setdata.RunningSetData -> {
                        appendHistoricalDataRows(
                            rows = rows,
                            exercise = exercise,
                            setData = null,
                            followingRestText = followingRestText,
                            restRowFormat = restRowFormat,
                            row = SetTableRowUiModel.Data(
                                identifier = identifier,
                                primaryValue = "RUN",
                                primaryLabel = "RUN",
                            ),
                        )
                    }
                }
                index += if (shouldDuplicateUnilateralHistoryRow(exercise, setData) && followingRestText != null) 2 else 1
            }
        }
    }
    return rows
}

internal fun historyExerciseDisplayName(
    canonicalName: String,
    setHistories: List<SetHistory>,
): String {
    val performedNames = setHistories.mapNotNull { history ->
        history.exerciseNameSnapshot?.takeIf { it.isNotBlank() }
    }.distinct()
    return performedNames.takeIf { it.isNotEmpty() }?.joinToString(" / ") ?: canonicalName
}

private fun formatHistoricalTimedSetValue(startTimer: Int, endTimer: Int): String {
    return if (endTimer == 0) {
        formatTime(startTimer / 1000)
    } else {
        "${formatTime(startTimer / 1000)} - ${formatTime(endTimer / 1000)}"
    }
}

internal fun appendHistoricalDataRows(
    rows: MutableList<SetTableRowUiModel>,
    exercise: Exercise,
    setData: Any?,
    followingRestText: String?,
    restRowFormat: String = EnglishWorkoutRestRowFormat,
    row: SetTableRowUiModel.Data,
) {
    if (!shouldDuplicateUnilateralHistoryRow(exercise, setData)) {
        rows += row
        return
    }

    val leftBadge = buildUnilateralSideLabel(sideIndex = 1u, intraSetTotal = 2u).orEmpty()
    val rightBadge = buildUnilateralSideLabel(sideIndex = 2u, intraSetTotal = 2u).orEmpty()
    val betweenSidesRestText = followingRestText ?: exercise.intraSetRestInSeconds
        ?.takeIf { it > 0 }
        ?.let { formatWorkoutRestRowLabel(it, restRowFormat) }

    rows += row.copy(identifier = row.identifier + leftBadge)
    if (betweenSidesRestText != null) {
        rows += SetTableRowUiModel.Rest(betweenSidesRestText)
    }
    rows += row.copy(identifier = row.identifier + rightBadge)
}

internal fun shouldDuplicateUnilateralHistoryRow(
    exercise: Exercise,
    setData: Any?,
): Boolean {
    if (!exercise.hasPairedSideExecution) return false
    return setData is WeightSetData || setData is BodyWeightSetData || setData == null
}

private fun shouldDuplicateUnilateralTemplateRow(
    exercise: Exercise,
    set: Set,
): Boolean {
    if (!exercise.hasPairedSideExecution) return false
    return set is WeightSet || set is BodyWeightSet || set is TimedDurationSet || set is EnduranceSet
}

@Composable
private fun ExerciseTitleOnlyRow(
    exercise: Exercise,
    modifier: Modifier,
    titleModifier: Modifier,
    appViewModel: AppViewModel,
) {
    WorkoutExerciseHeader(
        exercise = exercise,
        appViewModel = appViewModel,
        modifier = modifier.then(titleModifier),
    )
}

@Composable
internal fun WorkoutExerciseHeader(
    exercise: Exercise,
    appViewModel: AppViewModel,
    modifier: Modifier = Modifier,
    horizontalPadding: androidx.compose.ui.unit.Dp = 16.dp,
    verticalPadding: androidx.compose.ui.unit.Dp = 8.dp,
) {
    val linkedDefinition = exercise.exerciseDefinitionId?.let { definitionId ->
        appViewModel.workoutStore.exerciseDefinitions.firstOrNull { it.id == definitionId }
    }
    val familyName = linkedDefinition?.name ?: exercise.name
    val nameOverride = exercise.nameOverride?.trim()?.takeIf { it.isNotEmpty() }
    val textColor = if (exercise.enabled) MaterialTheme.colorScheme.onBackground else MaterialTheme.colorScheme.inactiveItemContent

    Row(
        modifier = modifier.padding(horizontal = horizontalPadding, vertical = verticalPadding),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(modifier = Modifier.weight(1f)) {
            Text(
                modifier = Modifier.basicMarquee(iterations = Int.MAX_VALUE),
                text = nameOverride ?: familyName,
                maxLines = 1,
                style = historyExerciseNameTextStyle(),
                color = textColor,
            )
            if (nameOverride != null) {
                Text(
                    text = familyName,
                    maxLines = 1,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.tertiaryContent,
                )
            }
        }
    }
}

@Composable
private fun ExerciseExpandableSetTableBody(
    exercise: Exercise,
    modifier: Modifier,
    titleModifier: Modifier,
    initiallyExpanded: Boolean,
    equipment: WeightLoadedEquipment?,
    appViewModel: AppViewModel,
    title: @Composable (Modifier) -> Unit,
    rows: List<SetTableRowUiModel>,
    contentBeforeMetadata: (@Composable () -> Unit)? = null,
    showHistorySections: Boolean = false,
    equipmentNameOverride: String? = null,
    collapsedSummary: String? = null,
    setTablePresentation: SetTablePresentation = SetTablePresentation.COMPACT,
) {
    ExpandableContainer(
        isOpen = initiallyExpanded,
        modifier = modifier.fillMaxWidth(),
        isExpandable = true,
        titleModifier = titleModifier,
        title = title,
        collapsedContent = {
            collapsedSummary?.let { summary ->
                Text(
                    text = summary,
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(start = 16.dp, end = 48.dp, bottom = 14.dp),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.tertiaryContent,
                )
            }
        },
        content = {
            Column(
                modifier = Modifier.padding(
                    start = 16.dp,
                    end = 16.dp,
                    top = 6.dp,
                    bottom = 16.dp,
                ),
                verticalArrangement = Arrangement.spacedBy(14.dp),
            ) {
                val accessoryNames = (exercise.requiredAccessoryEquipmentIds ?: emptyList()).mapNotNull { id ->
                    appViewModel.getLinkedSupportName(id)
                }
                val repRange = formatTargetRepRange(exercise.minReps, exercise.maxReps)?.let { exercise.formatRepTarget(it) }

                if (showHistorySections) {
                    contentBeforeMetadata?.let { targetContent ->
                        ExerciseRendererHistorySection(stringResource(R.string.loc_targets)) {
                            targetContent()
                        }
                    }
                    SetTable(
                        rows = rows,
                        enabled = exercise.enabled,
                        presentation = setTablePresentation,
                    )
                } else {
                    contentBeforeMetadata?.invoke()
                    val linkedDefinitionName = exercise.exerciseDefinitionId
                        ?.let { definitionId ->
                            appViewModel.workoutStore.exerciseDefinitions
                                .firstOrNull { it.id == definitionId }
                                ?.name
                        }
                    ExerciseVariationInfo(
                        exerciseType = exercise.exerciseType,
                        targetRepRange = repRange,
                        equipmentName = equipmentNameOverride ?: equipment?.name,
                        accessoryNames = accessoryNames,
                        definitionName = linkedDefinitionName,
                        displayName = exercise.name,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    SetTable(
                        rows = rows,
                        enabled = exercise.enabled,
                        presentation = setTablePresentation,
                    )
                }
            }
        }
    )
}

@Composable
fun ExerciseTemplateRenderer(
    exercise: Exercise,
    modifier: Modifier = Modifier,
    showRest: Boolean,
    appViewModel: AppViewModel,
    titleModifier: Modifier = Modifier,
) {
    var sets = exercise.sets
    if (!showRest) {
        sets = sets.filter { it !is RestSet }
    }

    if (sets.isEmpty()) {
        ExerciseTitleOnlyRow(
            exercise = exercise,
            modifier = modifier,
            titleModifier = titleModifier,
            appViewModel = appViewModel,
        )
        return
    }

    val equipment = exercise.equipmentId?.let { appViewModel.getEquipmentById(it) }
    val tbdText = stringResource(R.string.loc_calibration_tbd)
    val restRowFormat = stringResource(R.string.loc_scr_rest_row)
    val distanceUnit = appViewModel.workoutStore.distanceUnit
    val rows = remember(exercise.id, exercise.runningPrescription, distanceUnit, showRest, sets, equipment?.id, tbdText, restRowFormat) {
        buildExerciseTemplateRows(
            distanceUnit = distanceUnit,
            sets = sets,
            exercise = exercise,
            equipment = equipment,
            tbdText = tbdText,
            restRowFormat = restRowFormat,
        )
    }

    ExerciseExpandableSetTableBody(
        exercise = exercise,
        modifier = modifier,
        titleModifier = titleModifier,
        initiallyExpanded = false,
        equipment = equipment,
        appViewModel = appViewModel,
        title = { m ->
            WorkoutExerciseHeader(
                exercise = exercise,
                appViewModel = appViewModel,
                modifier = m,
            )
        },
        rows = rows,
        setTablePresentation = SetTablePresentation.REVIEW,
    )
}

@Composable
fun ExerciseHistoryRenderer(
    exercise: Exercise,
    modifier: Modifier = Modifier,
    showRest: Boolean,
    appViewModel: AppViewModel,
    titleModifier: Modifier = Modifier,
    setHistories: List<SetHistory>,
    intraExerciseRestHistories: List<RestHistory> = emptyList(),
    customTitle: (@Composable (Modifier) -> Unit)? = null,
    contentBeforeMetadata: (@Composable () -> Unit)? = null,
    showHistorySections: Boolean = false,
    collapsedSummary: String? = null,
) {
    val firstHistory = setHistories.firstOrNull()
    val historicalExerciseName = historyExerciseDisplayName(exercise.name, setHistories)
    val equipment = firstHistory?.equipmentIdSnapshot
        ?.let { appViewModel.getEquipmentById(it) }
        ?: exercise.equipmentId?.let { appViewModel.getEquipmentById(it) }
    val historicalEquipmentName = firstHistory?.equipmentNameSnapshot?.takeIf { it.isNotBlank() }
    val resources = LocalContext.current.resources
    val restRowFormat = stringResource(R.string.loc_scr_rest_row)
    val rows = remember(
        exercise.id,
        showRest,
        equipment?.id,
        setHistories,
        intraExerciseRestHistories,
        resources,
        restRowFormat,
    ) {
        buildExerciseHistoryRows(
            exercise = exercise,
            equipment = equipment,
            setHistories = setHistories,
            intraExerciseRestHistories = intraExerciseRestHistories,
            showRest = showRest,
            resources = resources,
            restRowFormat = restRowFormat,
        )
    }
    if (rows.isEmpty()) {
        ExerciseTitleOnlyRow(
            exercise = exercise,
            modifier = modifier,
            titleModifier = titleModifier,
            appViewModel = appViewModel,
        )
        return
    }

    ExerciseExpandableSetTableBody(
        exercise = exercise,
        modifier = modifier,
        titleModifier = titleModifier,
        initiallyExpanded = true,
        equipment = equipment,
        appViewModel = appViewModel,
        title = { m ->
            if (customTitle != null) {
                customTitle(m)
            } else {
                Text(
                    modifier = m
                        .padding(horizontal = 10.dp)
                        .basicMarquee(iterations = Int.MAX_VALUE),
                    text = historicalExerciseName,
                    maxLines = 2,
                    style = historyExerciseNameTextStyle(),
                    color = if (exercise.enabled) MaterialTheme.colorScheme.onBackground else MaterialTheme.colorScheme.inactiveItemContent
                )
            }
        },
        rows = rows,
        contentBeforeMetadata = contentBeforeMetadata,
        showHistorySections = showHistorySections,
        equipmentNameOverride = historicalEquipmentName,
        collapsedSummary = collapsedSummary,
        setTablePresentation = SetTablePresentation.REVIEW,
    )
}

@Composable
private fun ExerciseRendererHistorySection(
    title: String,
    modifier: Modifier = Modifier,
    content: @Composable () -> Unit,
) {
    Column(
        modifier = modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Text(
            text = title,
            style = MaterialTheme.typography.titleMedium,
            fontWeight = FontWeight.SemiBold,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        content()
    }
}
