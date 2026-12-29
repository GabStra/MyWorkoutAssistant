package com.gabstra.myworkoutassistant.composables.workout.pages

import com.gabstra.myworkoutassistant.composables.styledWorkoutTarget
import com.gabstra.myworkoutassistant.presentation.theme.workoutSecondaryContent
import com.gabstra.myworkoutassistant.composables.workoutPagerTitleTextStyle
import com.gabstra.myworkoutassistant.composables.WorkoutPagerTitle
import com.gabstra.myworkoutassistant.composables.WorkoutPagerLayoutTokens
import com.gabstra.myworkoutassistant.composables.WorkoutPagerHeaderReservedHeight
import com.gabstra.myworkoutassistant.presentation.theme.tertiaryContent

import android.annotation.SuppressLint
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.nestedscroll.NestedScrollConnection
import androidx.compose.ui.input.nestedscroll.NestedScrollSource
import androidx.compose.ui.input.nestedscroll.nestedScroll
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.preview.WearPreviewDevices
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.Velocity
import androidx.compose.ui.unit.dp
import androidx.wear.compose.material3.CircularProgressIndicator
import androidx.wear.compose.material3.Icon
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.LoadedPlateConfigurationOption
import com.gabstra.myworkoutassistant.composables.LoadedPlateConfigurationPickerOverlay
import com.gabstra.myworkoutassistant.composables.LoadingText
import com.gabstra.myworkoutassistant.composables.PreviousNextNavigationHeader
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.shared.Green
import com.gabstra.myworkoutassistant.shared.Red
import com.gabstra.myworkoutassistant.shared.equipments.Barbell
import com.gabstra.myworkoutassistant.shared.equipments.Plate
import com.gabstra.myworkoutassistant.shared.equipments.WeightLoadedEquipment
import com.gabstra.myworkoutassistant.shared.formatWeight
import com.gabstra.myworkoutassistant.shared.round
import com.gabstra.myworkoutassistant.shared.setdata.SetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.utils.PlateCalculator
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import java.util.Locale
import java.util.UUID
import kotlin.math.sqrt

private fun Double.compact(): String {
    val s = String.format(Locale.US, "%.2f", this)
    return s.trimEnd('0').trimEnd('.')
}

private const val StopperViewportAnchorFraction = 0.44f
private const val BarbellEndPaddingDp = 12
private const val EmptySleeveToPlateStackFraction = 0.20f
private const val MinPlateWidthDp = 6
private const val MaxPlateWidthDp = 16

/** Minimum plate height we consider readable on the watch's dense display. */
internal const val MinimumReadablePlateHeightDp = 20

/** Cap for the drawing so a tall page does not turn plates into oversized blocks. */
private const val MaximumPlateHeightDp = 64

/** Below this page-content height the title/step chrome must give way to the barbell. */
private val CompactPlatesPageHeight = 180.dp

/** On the shortest page budgets the title yields so a readable barbell still fits. */
private val TitlePlatesPageHeight = 140.dp

/** Large accessibility text needs the compact chrome even on taller watch pages. */
private const val CompactPlatesPageFontScale = 1.2f

/**
 * The "already loaded" footer is the last row of a full-height page, so without a bottom
 * inset it rests flush against the round watch edge and the outer characters are clipped by
 * the circle. Reserve enough room to keep the whole label inside the safe chord.
 */
private const val PlatesLoadedFooterBottomInsetDp = 20

/**
 * Splits the available canvas height between the plate body and the two label rows that are
 * drawn above/below it. The body never exceeds the space left after reserving both label rows,
 * so a tight canvas shrinks the plate instead of letting labels overlap it.
 */
internal data class PlateVerticalLayout(
    val plateHeightPx: Float,
    val labelReservePx: Float,
)

internal fun computePlateVerticalLayout(
    canvasHeightPx: Float,
    labelTextHeightPx: Float,
    labelVerticalPaddingPx: Float,
    minPlateHeightPx: Float,
    maxPlateHeightPx: Float,
): PlateVerticalLayout {
    val labelReservePx = if (labelTextHeightPx > 0f) {
        labelVerticalPaddingPx + labelTextHeightPx
    } else {
        0f
    }
    val availablePlateHeightPx = (canvasHeightPx - (labelReservePx * 2f)).coerceAtLeast(0f)
    val lowerBoundPx = minOf(minPlateHeightPx.coerceAtLeast(0f), availablePlateHeightPx)
    val upperBoundPx = maxOf(lowerBoundPx, maxPlateHeightPx)
    return PlateVerticalLayout(
        plateHeightPx = availablePlateHeightPx.coerceIn(lowerBoundPx, upperBoundPx),
        labelReservePx = labelReservePx,
    )
}

internal fun constrainedPlateWidthPx(
    scaledThicknessPx: Float,
    minWidthPx: Float,
    maxWidthPx: Float,
    remainingSleeveWidthPx: Float,
): Float = scaledThicknessPx
    .coerceIn(minWidthPx, maxWidthPx)
    .coerceAtMost(remainingSleeveWidthPx.coerceAtLeast(0f))

internal fun displayedSleeveLogicalLength(
    physicalSleeveLength: Float,
    maxPlateThickness: Float,
): Float {
    if (physicalSleeveLength <= 0f) return maxPlateThickness.coerceAtLeast(1f)
    val normalizedPlateThickness = maxPlateThickness.coerceAtLeast(0f)
    val emptySleeveAllowance = if (normalizedPlateThickness > 0f) {
        normalizedPlateThickness * EmptySleeveToPlateStackFraction
    } else {
        physicalSleeveLength * EmptySleeveToPlateStackFraction
    }
    return (normalizedPlateThickness + emptySleeveAllowance)
        .coerceIn(1f, physicalSleeveLength)
}

private data class LabelBoundsPx(
    val left: Float,
    val right: Float
) {
    val width: Float get() = (right - left).coerceAtLeast(0f)
    val center: Float get() = left + (width / 2f)
}

private fun computeBarbellStartX(
    viewportWidthPx: Float,
    density: Density
): Float {
    val shaftLength = with(density) { 20.dp.toPx() }
    val stopperWidth = with(density) { 5.dp.toPx() }
    val targetStopperCenterX = viewportWidthPx * StopperViewportAnchorFraction
    return (targetStopperCenterX - shaftLength - (stopperWidth / 2f)).coerceAtLeast(0f)
}

/**
 * Computes the horizontal extent of the rendered plate stack using the same sleeve geometry
 * as [BarbellVisualization]. The viewport should initially center this physical stack; labels
 * may extend outside it and remain reachable through horizontal scrolling.
 */
private fun computePlateBoundsPx(
    plateData: List<PlateData>,
    canvasWidthPx: Float,
    viewportWidthPx: Float,
    sleeveLength: Float,
    density: Density,
): LabelBoundsPx {
    val shaftLength = with(density) { 20.dp.toPx() }
    val stopperWidth = with(density) { 5.dp.toPx() }
    val paddingEnd = with(density) { BarbellEndPaddingDp.dp.toPx() }
    val sleeveX = computeBarbellStartX(viewportWidthPx, density) + shaftLength + stopperWidth
    val sleeveWidth = (canvasWidthPx - sleeveX - paddingEnd).coerceAtLeast(0f)
    val logicalUsedLength = if (sleeveLength > 0f) sleeveLength else sleeveWidth
    val scaleFactor = sleeveWidth / logicalUsedLength.coerceAtLeast(1f)
    val minPlateWidthPx = with(density) { MinPlateWidthDp.dp.toPx() }
    val maxPlateWidthPx = with(density) { MaxPlateWidthDp.dp.toPx() }
    var currentX = sleeveX

    plateData.forEach { plateInfo ->
        val plateWidth = constrainedPlateWidthPx(
            scaledThicknessPx = plateInfo.thickness.toFloat() * scaleFactor,
            minWidthPx = minPlateWidthPx,
            maxWidthPx = maxPlateWidthPx,
            remainingSleeveWidthPx = sleeveX + sleeveWidth - currentX,
        )
        currentX += plateWidth
    }

    return LabelBoundsPx(left = sleeveX, right = currentX)
}

/**
 * Finds the initial scroll offset that centers the physical plate stack. When the complete
 * plate-and-label group fits in the viewport, the target is constrained so all of it stays visible.
 */
internal fun resolveInitialBarbellScrollTargetPx(
    plateCenterPx: Float,
    labelBoundsLeftPx: Float,
    labelBoundsRightPx: Float,
    viewportWidthPx: Float,
    maxScrollPx: Float,
): Int {
    val plateCenteredTarget = (plateCenterPx - (viewportWidthPx / 2f))
        .coerceIn(0f, maxScrollPx)
    val labelWidthPx = (labelBoundsRightPx - labelBoundsLeftPx).coerceAtLeast(0f)

    if (labelWidthPx > viewportWidthPx) return plateCenteredTarget.toInt()

    val minimumScrollForLabels = (labelBoundsRightPx - viewportWidthPx)
        .coerceIn(0f, maxScrollPx)
    val maximumScrollForLabels = labelBoundsLeftPx.coerceIn(0f, maxScrollPx)
    return plateCenteredTarget.coerceIn(minimumScrollForLabels, maximumScrollForLabels).toInt()
}

internal fun shouldEnableBarbellHorizontalPan(
    visualWidthPx: Float,
    viewportWidthPx: Float,
): Boolean = visualWidthPx > viewportWidthPx

/**
 * Computes the rightmost X (in px) that plate labels will use when laid out with the same
 * geometry and collision logic as [BarbellVisualization]. Used to set content width so
 * horizontal scroll is only enabled when labels actually overflow the viewport.
 */
private fun computeLabelBoundsPx(
    plateData: List<PlateData>,
    canvasWidthPx: Float,
    viewportWidthPx: Float,
    sleeveLength: Float,
    density: Density,
    labelTextSizePx: Float,
    labelRightPaddingPx: Float
): LabelBoundsPx {
    val shaftLength = with(density) { 20.dp.toPx() }
    val stopperWidth = with(density) { 5.dp.toPx() }
    val spacing = with(density) { 0.dp.toPx() }
    val paddingEnd = with(density) { BarbellEndPaddingDp.dp.toPx() }
    val barbellStartX = computeBarbellStartX(viewportWidthPx = viewportWidthPx, density = density)
    val sleeveX = barbellStartX + shaftLength + spacing + stopperWidth + spacing
    val sleeveWidth = canvasWidthPx - sleeveX - paddingEnd
    val logicalUsedLength = if (sleeveLength > 0f) sleeveLength else sleeveWidth
    val scaleFactor = sleeveWidth / logicalUsedLength.coerceAtLeast(1f)
    val labelCollisionPadding = with(density) { 6.dp.toPx() }
    val minPlateWidthPx = with(density) { MinPlateWidthDp.dp.toPx() }
    val maxPlateWidthPx = with(density) { MaxPlateWidthDp.dp.toPx() }
    val textPaint = android.graphics.Paint().apply {
        textSize = labelTextSizePx
        isAntiAlias = true
    }
    var topRowRightX = sleeveX - labelCollisionPadding
    var bottomRowRightX = sleeveX - labelCollisionPadding
    var currentX = sleeveX
    var minLeftX = Float.POSITIVE_INFINITY
    plateData.forEachIndexed { plateIndex, plateInfo ->
        val scaledThickness = plateInfo.thickness.toFloat() * scaleFactor
        val plateWidth = constrainedPlateWidthPx(
            scaledThicknessPx = scaledThickness,
            minWidthPx = minPlateWidthPx,
            maxWidthPx = maxPlateWidthPx,
            remainingSleeveWidthPx = sleeveX + sleeveWidth - currentX,
        )
        val plateCenterX = currentX + plateWidth / 2f
        val weightText = plateInfo.weight.compact()
        val labelWidth = textPaint.measureText(weightText)
        val minLabelCenterX = sleeveX + (labelWidth / 2f)
        val maxLabelCenterX = canvasWidthPx - (labelWidth / 2f) - labelRightPaddingPx
        val isTop = plateIndex % 2 == 0
        val rowRightX = if (isTop) topRowRightX else bottomRowRightX
        val desiredCenterX = plateCenterX.coerceIn(minLabelCenterX, maxLabelCenterX)
        val desiredLeft = desiredCenterX - (labelWidth / 2f)
        val adjustedCenterX = if (desiredLeft > rowRightX + labelCollisionPadding) {
            desiredCenterX
        } else {
            (rowRightX + labelCollisionPadding + (labelWidth / 2f)).coerceAtMost(maxLabelCenterX)
        }
        minLeftX = minOf(minLeftX, adjustedCenterX - (labelWidth / 2f))
        val adjustedRight = adjustedCenterX + (labelWidth / 2f)
        if (isTop) topRowRightX = adjustedRight else bottomRowRightX = adjustedRight
        currentX += plateWidth
    }
    if (plateData.isEmpty()) {
        return LabelBoundsPx(left = sleeveX, right = sleeveX)
    }
    return LabelBoundsPx(
        left = minLeftX.coerceAtMost(maxOf(topRowRightX, bottomRowRightX)),
        right = maxOf(topRowRightX, bottomRowRightX)
    )
}

internal data class PlateDisplayFrame(
    val animatedPlates: List<Double>,
    val currentStepIndex: Int,
    val isFinalState: Boolean,
)

internal data class PlateUiStep(
    val action: PlateCalculator.Companion.Action,
    val weights: List<Double>,
)

internal fun filterEffectivePlateSteps(
    plateChangeResult: PlateCalculator.Companion.PlateChangeResult,
): List<PlateCalculator.Companion.PlateStep> {
    val filtered = mutableListOf<PlateCalculator.Companion.PlateStep>()
    val workingPlates = plateChangeResult.previousPlates.toMutableList()
    plateChangeResult.change.steps.forEach { step ->
        val platesBefore = workingPlates.sortedDescending().toList()
        applyPhysicalPlateStep(workingPlates, step)
        val platesAfter = workingPlates.sortedDescending().toList()
        if (platesBefore != platesAfter) {
            filtered.add(step)
        }
    }
    return filtered
}

internal fun navigablePlateUiSteps(
    plateChangeResult: PlateCalculator.Companion.PlateChangeResult,
): List<PlateUiStep> {
    return squashPlateStepsForDisplay(
        physicalSteps = filterEffectivePlateSteps(plateChangeResult),
        previousPlates = plateChangeResult.previousPlates,
    )
}

private fun MutableList<Double>.sortDescendingInPlace() {
    val sorted = sortedDescending()
    clear()
    addAll(sorted)
}

private fun applyPhysicalPlateStep(
    working: MutableList<Double>,
    step: PlateCalculator.Companion.PlateStep,
) {
    when (step.action) {
        PlateCalculator.Companion.Action.ADD -> {
            working.add(step.weight)
            working.sortDescendingInPlace()
        }
        PlateCalculator.Companion.Action.REMOVE -> {
            working.sortDescendingInPlace()
            if (working.isNotEmpty() && working.last() == step.weight) {
                working.removeAt(working.lastIndex)
            } else {
                working.remove(step.weight)
            }
        }
    }
}

private fun areAdjacentStackIndices(indexA: Int, indexB: Int): Boolean =
    kotlin.math.abs(indexA - indexB) == 1

/** Next remove must peel the outermost plate (adjacent to the sleeve-side stack edge). */
private fun isAdjacentOuterRemove(working: List<Double>, weight: Double): Boolean {
    if (working.isEmpty()) return false
    val sorted = working.sortedDescending()
    return sorted.last() == weight
}

/**
 * Next add must land next to the previous plate added in this squashed group
 * (inner→outer indices differ by exactly one on the sorted stack).
 */
private fun isAdjacentAdd(
    working: List<Double>,
    weight: Double,
    lastAddedPlateIndex: Int?,
): Boolean {
    if (lastAddedPlateIndex == null) return true
    val sortedBefore = working.sortedDescending()
    val sortedAfter = (sortedBefore + weight).sortedDescending()
    val newIndex = sortedAfter.indexOfLast { it == weight }
    return areAdjacentStackIndices(lastAddedPlateIndex, newIndex)
}

internal fun squashPlateStepsForDisplay(
    physicalSteps: List<PlateCalculator.Companion.PlateStep>,
    previousPlates: List<Double>,
): List<PlateUiStep> {
    if (physicalSteps.isEmpty()) return emptyList()

    val squashed = mutableListOf<PlateUiStep>()
    val working = previousPlates.sortedDescending().toMutableList()
    var index = 0

    while (index < physicalSteps.size) {
        when (physicalSteps[index].action) {
            PlateCalculator.Companion.Action.ADD -> {
                val weights = mutableListOf<Double>()
                var lastAddedPlateIndex: Int? = null
                while (index < physicalSteps.size &&
                    physicalSteps[index].action == PlateCalculator.Companion.Action.ADD
                ) {
                    val step = physicalSteps[index]
                    if (weights.isNotEmpty() && !isAdjacentAdd(working, step.weight, lastAddedPlateIndex)) {
                        break
                    }
                    weights.add(step.weight)
                    applyPhysicalPlateStep(working, step)
                    lastAddedPlateIndex = working.indexOfLast { it == step.weight }
                    index++
                }
                if (weights.isNotEmpty()) {
                    squashed.add(PlateUiStep(PlateCalculator.Companion.Action.ADD, weights))
                }
            }
            PlateCalculator.Companion.Action.REMOVE -> {
                val weights = mutableListOf<Double>()
                while (index < physicalSteps.size &&
                    physicalSteps[index].action == PlateCalculator.Companion.Action.REMOVE
                ) {
                    val step = physicalSteps[index]
                    if (weights.isNotEmpty() && !isAdjacentOuterRemove(working, step.weight)) {
                        break
                    }
                    weights.add(step.weight)
                    applyPhysicalPlateStep(working, step)
                    index++
                }
                if (weights.isNotEmpty()) {
                    squashed.add(PlateUiStep(PlateCalculator.Companion.Action.REMOVE, weights))
                }
            }
        }
    }
    return squashed
}

internal fun plateChangeTotalFrames(stepCount: Int): Int =
    if (stepCount == 0) 1 else stepCount

internal fun applyPlateUiSteps(
    previousPlates: List<Double>,
    steps: List<PlateUiStep>,
    stepCount: Int,
): List<Double> {
    val workingPlates = previousPlates.toMutableList()
    for (uiStepIndex in 0 until stepCount.coerceAtMost(steps.size)) {
        val uiStep = steps[uiStepIndex]
        for (weight in uiStep.weights) {
            when (uiStep.action) {
                PlateCalculator.Companion.Action.ADD -> workingPlates.add(weight)
                PlateCalculator.Companion.Action.REMOVE -> {
                    workingPlates.sortDescendingInPlace()
                    if (workingPlates.isNotEmpty() && workingPlates.last() == weight) {
                        workingPlates.removeAt(workingPlates.lastIndex)
                    } else {
                        workingPlates.remove(weight)
                    }
                }
            }
        }
    }
    return workingPlates.sortedDescending()
}

internal fun computeHighlightedPlateIndices(
    platesBeforeUiStep: List<Double>,
    uiStep: PlateUiStep,
): Set<Int> {
    val sortedBefore = platesBeforeUiStep.sortedDescending().toMutableList()
    val highlighted = mutableSetOf<Int>()
    when (uiStep.action) {
        PlateCalculator.Companion.Action.REMOVE -> {
            for (weight in uiStep.weights) {
                if (sortedBefore.isEmpty() || sortedBefore.last() != weight) break
                highlighted.add(sortedBefore.lastIndex)
                sortedBefore.removeAt(sortedBefore.lastIndex)
            }
        }
        PlateCalculator.Companion.Action.ADD -> {
            val afterSorted = applyPlateUiSteps(
                previousPlates = platesBeforeUiStep,
                steps = listOf(uiStep),
                stepCount = 1,
            )
            val beforeMultiset = platesBeforeUiStep.toMutableList()
            for (weight in uiStep.weights) {
                val countBefore = beforeMultiset.count { it == weight }
                var seen = 0
                afterSorted.forEachIndexed { plateIndex, plateWeight ->
                    if (plateWeight == weight) {
                        if (seen >= countBefore) {
                            highlighted.add(plateIndex)
                        }
                        seen++
                    }
                }
                beforeMultiset.add(weight)
            }
        }
    }
    return highlighted
}

internal fun resolvePlateDisplayFrame(
    plateChangeResult: PlateCalculator.Companion.PlateChangeResult,
    steps: List<PlateUiStep>,
    userStepIndex: Int,
): PlateDisplayFrame {
    val totalFrames = plateChangeTotalFrames(steps.size)
    val clampedIndex = userStepIndex.coerceIn(0, totalFrames - 1)
    val currentSorted = plateChangeResult.currentPlates.sortedDescending()

    if (steps.isEmpty()) {
        return PlateDisplayFrame(
            animatedPlates = currentSorted,
            currentStepIndex = -1,
            isFinalState = true,
        )
    }

    return PlateDisplayFrame(
        animatedPlates = applyPlateUiSteps(
            previousPlates = plateChangeResult.previousPlates,
            steps = steps,
            stepCount = clampedIndex + 1,
        ),
        currentStepIndex = clampedIndex,
        isFinalState = false,
    )
}

@SuppressLint("DefaultLocale")
@Composable
fun PlatesPage(
    updatedState: WorkoutState.Set,
    equipment: WeightLoadedEquipment?,
    hapticsViewModel: HapticsViewModel,
    viewModel: AppViewModel
) {
    val isRecalculating by viewModel.isPlateRecalculationInProgress.collectAsState()

    // Show loading screen during recalculation
    if (isRecalculating) {
        Column(
            modifier = Modifier.fillMaxSize(),
            verticalArrangement = Arrangement.Center,
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            CircularProgressIndicator()
            Spacer(Modifier.height(8.dp))
            LoadingText(baseText = stringResource(R.string.page_loading))
        }
        return
    }

    PlatesPageContent(
        updatedState = updatedState,
        equipment = equipment,
        hapticsViewModel = hapticsViewModel,
        loadedPlateConfigurations = remember(updatedState.plateChangeResult, equipment) {
            viewModel.getLoadedPlateRouteOptionsForCurrentSet().map { it.startingPlates }
        },
        onSelectLoadedPlateConfiguration = { plates ->
            viewModel.selectLoadedPlateConfiguration(plates)
        },
    )
}

@SuppressLint("DefaultLocale")
@Composable
private fun PlatesPageContent(
    updatedState: WorkoutState.Set,
    equipment: WeightLoadedEquipment?,
    hapticsViewModel: HapticsViewModel? = null,
    loadedPlateConfigurations: List<List<Double>> = emptyList(),
    onSelectLoadedPlateConfiguration: (List<Double>) -> Unit = {},
    animateSteps: Boolean = true
) {
    var showLoadedPlatePicker by remember(updatedState.set.id) { mutableStateOf(false) }
    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        val fontScale = LocalDensity.current.fontScale
        val useCompactLayout = maxHeight < CompactPlatesPageHeight ||
            fontScale >= CompactPlatesPageFontScale
        val useMinimalChrome = maxHeight < TitlePlatesPageHeight
        val pageSpacing = when {
            useMinimalChrome -> 2.dp
            useCompactLayout -> 3.dp
            else -> 5.dp
        }
        val pageTitleStyle = when {
            fontScale >= CompactPlatesPageFontScale -> MaterialTheme.typography.titleSmall
            useCompactLayout -> MaterialTheme.typography.titleMedium
            else -> workoutPagerTitleTextStyle()
        }
        Column(
            modifier = Modifier.fillMaxSize(),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(pageSpacing)
        ) {
            if (!useMinimalChrome) {
                WorkoutPagerTitle(
                    text = stringResource(R.string.page_plates_title),
                    modifier = Modifier.padding(horizontal = 30.dp),
                    style = pageTitleStyle,
                )
            }

            if (equipment == null || equipment !is Barbell || updatedState.plateChangeResult == null) {
                Text(
                    text = stringResource(R.string.page_plates_not_available),
                    style = MaterialTheme.typography.bodySmall,
                    textAlign = TextAlign.Center
                )
            } else {
            val currentSideWeightTotal = remember(updatedState.plateChangeResult!!.currentPlates) {
                updatedState.plateChangeResult!!.currentPlates.sum().round(2)
            }
            val currentWeightTotal = remember(equipment.barWeight, currentSideWeightTotal) {
                (equipment.barWeight + (currentSideWeightTotal * 2)).round(2)
            }
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(if (useCompactLayout && !useMinimalChrome) 22.dp else 20.dp)
                    .clickable(
                        enabled = loadedPlateConfigurations.size > 1,
                        onClick = {
                            hapticsViewModel?.doGentleVibration()
                            showLoadedPlatePicker = true
                        },
                    )
                    .padding(horizontal = 25.dp),
                horizontalArrangement = Arrangement.Center,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = styledWorkoutTarget(
                        stringResource(R.string.page_plates_target, formatWeight(currentWeightTotal)),
                        "kg",
                    ),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.workoutSecondaryContent,
                    maxLines = 1,
                )
                if (loadedPlateConfigurations.size > 1) {
                    Icon(
                        imageVector = Icons.AutoMirrored.Filled.KeyboardArrowRight,
                        contentDescription = stringResource(R.string.page_plates_cd_change_loaded_plates),
                        tint = MaterialTheme.colorScheme.primary,
                        modifier = Modifier.size(20.dp),
                    )
                }
            }

            // Visual barbell representation with user-driven step navigation
            val plateChangeResult = updatedState.plateChangeResult!!
            val steps = remember(plateChangeResult) {
                navigablePlateUiSteps(plateChangeResult)
            }
            val totalFrames = plateChangeTotalFrames(steps.size)

            var userStepIndex by remember(plateChangeResult) { mutableIntStateOf(0) }
            LaunchedEffect(plateChangeResult) {
                userStepIndex = 0
            }

            val displayStepIndex = if (animateSteps) {
                userStepIndex
            } else {
                totalFrames - 1
            }

            val displayFrame = remember(plateChangeResult, steps, displayStepIndex) {
                resolvePlateDisplayFrame(
                    plateChangeResult = plateChangeResult,
                    steps = steps,
                    userStepIndex = displayStepIndex,
                )
            }
            val animatedPlates = displayFrame.animatedPlates
            val currentStepIndex = displayFrame.currentStepIndex
            val isFinalState = displayFrame.isFinalState

            val showStepIndicator = animateSteps && totalFrames > 1

            // Compute the maximum total plate thickness encountered across all configurations
            // in this transition (previous → all intermediate steps → current). This value
            // is used to determine the logical sleeve length, so scaling remains stable for
            // the "widest" configuration seen in the animation.
            val maxLogicalThickness = remember(plateChangeResult, equipment.availablePlates) {
                // Helper to compute total thickness for a given per-side plate configuration.
                fun totalThicknessFor(plates: List<Double>): Double {
                    return plates.sumOf { w ->
                        equipment.availablePlates.find { it.weight == w }?.thickness ?: 30.0
                    }
                }

                var maxThickness = totalThicknessFor(plateChangeResult.previousPlates)
                val workingPlates = plateChangeResult.previousPlates.toMutableList()

                steps.forEach { uiStep ->
                    uiStep.weights.forEach { weight ->
                        when (uiStep.action) {
                            PlateCalculator.Companion.Action.ADD -> workingPlates.add(weight)
                            PlateCalculator.Companion.Action.REMOVE -> {
                                workingPlates.sortDescendingInPlace()
                                if (workingPlates.isNotEmpty() && workingPlates.last() == weight) {
                                    workingPlates.removeAt(workingPlates.lastIndex)
                                } else {
                                    workingPlates.remove(weight)
                                }
                            }
                        }
                    }
                    val t = totalThicknessFor(workingPlates)
                    if (t > maxThickness) {
                        maxThickness = t
                    }
                }

                // Ensure we also consider the final target configuration explicitly.
                val finalThickness = totalThicknessFor(plateChangeResult.currentPlates)
                if (finalThickness > maxThickness) {
                    maxThickness = finalThickness
                }

                maxThickness.toFloat()
            }

            val platesBeforeCurrentStep = remember(currentStepIndex, steps, plateChangeResult.previousPlates) {
                if (currentStepIndex >= 0 && currentStepIndex < steps.size) {
                    applyPlateUiSteps(
                        previousPlates = plateChangeResult.previousPlates,
                        steps = steps,
                        stepCount = currentStepIndex,
                    )
                } else {
                    null
                }
            }

            val activeUiStep = remember(currentStepIndex, steps) {
                steps.getOrNull(currentStepIndex)
            }

            val highlightedPlateIndices = remember(platesBeforeCurrentStep, activeUiStep) {
                if (platesBeforeCurrentStep != null && activeUiStep != null) {
                    computeHighlightedPlateIndices(
                        platesBeforeUiStep = platesBeforeCurrentStep,
                        uiStep = activeUiStep,
                    )
                } else {
                    emptySet()
                }
            }

            Column(
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth(),
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Box(
                    modifier = Modifier
                        .weight(1f)
                        .fillMaxWidth(),
                ) {
                    BoxWithConstraints(
                        modifier = Modifier
                            .fillMaxSize()
                            .padding(horizontal = 20.dp)
                    ) {
                val viewportWidth = maxWidth
                val density = LocalDensity.current
                val viewportWidthPx = with(density) { viewportWidth.toPx() }
                val labelTextSizePx = with(density) { MaterialTheme.typography.bodyMedium.fontSize.toPx() }
                val labelRightPaddingPx = with(density) { 4.dp.toPx() }
                val barbellStartPx = remember(viewportWidthPx, density) {
                    computeBarbellStartX(
                        viewportWidthPx = viewportWidthPx,
                        density = density
                    )
                }
                val platesForDrawing = remember(animatedPlates, platesBeforeCurrentStep, activeUiStep) {
                    if (activeUiStep?.action == PlateCalculator.Companion.Action.REMOVE && platesBeforeCurrentStep != null) {
                        platesBeforeCurrentStep.sortedDescending()
                    } else {
                        animatedPlates.sortedDescending()
                    }
                }
                val plateDataForWidth = remember(platesForDrawing, equipment.availablePlates) {
                    platesForDrawing.map { weight ->
                        val plate = equipment.availablePlates.find { it.weight == weight }
                        PlateData(weight = weight, thickness = plate?.thickness ?: 30.0)
                    }
                }
                val sleeveLength = displayedSleeveLogicalLength(
                    physicalSleeveLength = equipment.sleeveLength.toFloat(),
                    maxPlateThickness = maxLogicalThickness,
                )
                val minimumContentWidthPx = viewportWidthPx + barbellStartPx
                val labelBounds = remember(
                    plateDataForWidth,
                    minimumContentWidthPx,
                    viewportWidthPx,
                    sleeveLength,
                    density,
                    labelTextSizePx,
                    labelRightPaddingPx,
                ) {
                    computeLabelBoundsPx(
                        plateData = plateDataForWidth,
                        canvasWidthPx = minimumContentWidthPx,
                        viewportWidthPx = viewportWidthPx,
                        sleeveLength = sleeveLength,
                        density = density,
                        labelTextSizePx = labelTextSizePx,
                        labelRightPaddingPx = labelRightPaddingPx,
                    )
                }
                val contentWidthPx = maxOf(
                    minimumContentWidthPx,
                    labelBounds.right + labelRightPaddingPx
                )
                val plateBounds = remember(
                    plateDataForWidth,
                    contentWidthPx,
                    viewportWidthPx,
                    sleeveLength,
                    density,
                ) {
                    computePlateBoundsPx(
                        plateData = plateDataForWidth,
                        canvasWidthPx = contentWidthPx,
                        viewportWidthPx = viewportWidthPx,
                        sleeveLength = sleeveLength,
                        density = density,
                    )
                }
                val contentWidth = with(density) { contentWidthPx.toDp() }
                val maxScrollPx = (contentWidthPx - viewportWidthPx).coerceAtLeast(0f)
                val visualBounds = LabelBoundsPx(
                    left = minOf(plateBounds.left, labelBounds.left),
                    right = maxOf(plateBounds.right, labelBounds.right + labelRightPaddingPx),
                )
                val canPanHorizontally = shouldEnableBarbellHorizontalPan(
                    visualWidthPx = visualBounds.width,
                    viewportWidthPx = viewportWidthPx,
                )
                val horizontalPanNestedScrollConnection = remember {
                    object : NestedScrollConnection {
                        override fun onPostScroll(
                            consumed: Offset,
                            available: Offset,
                            source: NestedScrollSource
                        ): Offset {
                            return available
                        }

                        override suspend fun onPostFling(
                            consumed: Velocity,
                            available: Velocity
                        ): Velocity {
                            return available
                        }
                    }
                }
                val initialScrollTargetPx = remember(visualBounds, viewportWidthPx, maxScrollPx) {
                    resolveInitialBarbellScrollTargetPx(
                        plateCenterPx = plateBounds.center,
                        labelBoundsLeftPx = visualBounds.left,
                        labelBoundsRightPx = visualBounds.right,
                        viewportWidthPx = viewportWidthPx,
                        maxScrollPx = maxScrollPx,
                    )
                }
                val scrollState = rememberScrollState()
                val availableScrollPx = scrollState.maxValue
                LaunchedEffect(
                    plateChangeResult,
                    contentWidthPx,
                    initialScrollTargetPx,
                    availableScrollPx,
                ) {
                    scrollState.scrollTo(initialScrollTargetPx.coerceAtMost(availableScrollPx))
                }
                Box(
                    modifier = Modifier
                        .then(
                            if (canPanHorizontally) {
                                Modifier.nestedScroll(horizontalPanNestedScrollConnection)
                            } else {
                                Modifier
                            }
                        )
                        .horizontalScroll(
                            state = scrollState,
                            enabled = canPanHorizontally
                        )
                        .fillMaxWidth()
                        .fillMaxHeight()
                ) {
                    Box(
                        modifier = Modifier
                            .width(contentWidth)
                            .fillMaxHeight()
                    ) {
                        BarbellVisualization(
                            plates = animatedPlates,
                            barbell = equipment,
                            activeUiStep = activeUiStep,
                            highlightedPlateIndices = highlightedPlateIndices,
                            maxLogicalThickness = maxLogicalThickness,
                            platesBeforeCurrentStep = platesBeforeCurrentStep,
                            previousPlates = plateChangeResult.previousPlates.sortedDescending(),
                            currentStepIndex = currentStepIndex,
                            isFinalState = isFinalState,
                            viewportWidth = viewportWidth,
                            labelVerticalPadding = if (useCompactLayout) 2.dp else 4.dp,
                            modifier = Modifier.fillMaxSize()
                        )
                    }
                }
                    }

                }

                if (steps.isEmpty()) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(
                                top = if (useCompactLayout) 3.dp else 6.dp,
                                bottom = PlatesLoadedFooterBottomInsetDp.dp,
                                start = 20.dp,
                                end = 20.dp,
                            ),
                        horizontalArrangement = Arrangement.spacedBy(
                            5.dp,
                            Alignment.CenterHorizontally,
                        ),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(
                            imageVector = Icons.Outlined.CheckCircle,
                            contentDescription = null,
                            modifier = Modifier.size(14.dp),
                            tint = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                        Text(
                            text = stringResource(R.string.page_plates_already_loaded),
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.tertiaryContent,
                            textAlign = TextAlign.Center,
                        )
                    }
                }

                // With no footer at all, keep the drawing off the dot band like other pages.
                if (steps.isNotEmpty() && !showStepIndicator && !useCompactLayout) {
                    Spacer(
                        Modifier.height(
                            WorkoutPagerLayoutTokens.HorizontalPagerBottomContentPadding -
                                WorkoutPagerLayoutTokens.BottomIndicatorSpacing
                        )
                    )
                }

                if (showStepIndicator) {
                    PreviousNextNavigationHeader(
                        canSelectPrevious = userStepIndex > 0,
                        canSelectNext = userStepIndex < totalFrames - 1,
                        onSelectPrevious = {
                            hapticsViewModel?.doGentleVibration()
                            userStepIndex -= 1
                        },
                        onSelectNext = {
                            hapticsViewModel?.doGentleVibration()
                            userStepIndex += 1
                        },
                        buttonSize = if (useCompactLayout) 32.dp else 40.dp,
                        iconSize = if (useCompactLayout) 24.dp else 32.dp,
                    ) {
                        Text(
                            text = stringResource(R.string.page_plates_step, userStepIndex + 1, totalFrames),
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.tertiaryContent,
                            textAlign = TextAlign.Center,
                        )
                    }
                }
            }
        }
    }
    }

    val barOnlyLabel = stringResource(R.string.page_plates_bar_only)

    LoadedPlateConfigurationPickerOverlay(
        show = showLoadedPlatePicker,
        options = loadedPlateConfigurations.map { plates ->
            val normalizedPlates = plates.sortedDescending()
            LoadedPlateConfigurationOption(
                plates = normalizedPlates,
                label = formatPlateConfigurationLabel(normalizedPlates, barOnlyLabel),
                isCurrent = normalizedPlates == updatedState.plateChangeResult
                    ?.previousPlates
                    ?.sortedDescending(),
            )
        },
        onSelect = { plates ->
            showLoadedPlatePicker = false
            hapticsViewModel?.doGentleVibration()
            onSelectLoadedPlateConfiguration(plates)
        },
        onDismiss = { showLoadedPlatePicker = false },
    )
}

/**
 * Joiner between plate groups in a loaded-configuration label.
 *
 * The zero-width space is the only break opportunity; the platform line breaker treats the middle
 * dot (U+00B7) as infix punctuation and refuses to break before it. The non-breaking space after
 * the dot therefore keeps the separator attached to the group it introduces, so a wrapped label
 * breaks between groups instead of leaving a dangling separator at the end of a line.
 */
private const val PlateConfigurationGroupSeparator = " \u200B\u00B7\u00A0"

internal fun formatPlateConfigurationLabel(plates: List<Double>, barOnlyLabel: String): String =
    if (plates.isEmpty()) {
        barOnlyLabel
    } else {
        plates.sortedDescending()
            .groupBy { it }
            .entries
            .joinToString(PlateConfigurationGroupSeparator) { (weight, plates) ->
                buildString {
                    append(weight.compact())
                    if (plates.size > 1) {
                        append("×")
                        append(plates.size)
                    }
                }
            }
    }

@Composable
private fun BarbellVisualization(
    plates: List<Double>,
    barbell: Barbell,
    modifier: Modifier = Modifier,
    activeUiStep: PlateUiStep? = null,
    highlightedPlateIndices: Set<Int> = emptySet(),
    maxLogicalThickness: Float? = null,
    platesBeforeCurrentStep: List<Double>? = null, // Plates state before current step (for REMOVE highlighting)
    previousPlates: List<Double>? = null, // Initial previous plate configuration used as the color baseline
    currentStepIndex: Int = -1, // Current step index (-1 idle / between loops, 0..last while stepping)
    isFinalState: Boolean, // Set only by PlatesPage animation logic (settled / preview / no-op), not derived here
    viewportWidth: Dp? = null, // When set, bar and plates use this width; labels use full canvas (content) width
    labelVerticalPadding: Dp = 4.dp, // Gap between the plate body and its top/bottom label rows
) {

    // For REMOVE actions, use platesBeforeCurrentStep so the plate being removed is still drawn and can be highlighted
    // For ADD actions, use the current plates (the plate being added is already in the list)
    val platesForDrawing = remember(plates, platesBeforeCurrentStep, activeUiStep) {
        if (activeUiStep?.action == PlateCalculator.Companion.Action.REMOVE && platesBeforeCurrentStep != null) {
            platesBeforeCurrentStep.sortedDescending()
        } else {
            plates.sortedDescending()
        }
    }

    // plateData matches the order of platesForDrawing, so indices align
    val plateData = remember(platesForDrawing, barbell.availablePlates) {
        platesForDrawing.map { weight ->
            val plate = barbell.availablePlates.find { it.weight == weight }
            PlateData(
                weight = weight,
                thickness = plate?.thickness ?: 30.0
            )
        }
    }

    val sleeveLength = displayedSleeveLogicalLength(
        physicalSleeveLength = barbell.sleeveLength.toFloat(),
        maxPlateThickness = maxLogicalThickness ?: plateData.sumOf { it.thickness }.toFloat(),
    )
    val maxPlateWeight = remember(plateData) {
        plateData.maxOfOrNull { it.weight } ?: 25.0
    }


    val defaultColor = MaterialTheme.colorScheme.onBackground
    val finalStatePlateColor = MaterialTheme.colorScheme.primary
    val borderColor = MaterialTheme.colorScheme.background
    val labelColor = MaterialTheme.colorScheme.onBackground
    val defaultPlateColor = MaterialTheme.colorScheme.onBackground

    // 2. Determine Barbell Color
    // If we are in the final state AND the bar is empty, color the bar Primary.
    // Otherwise, keep it the default color.
    val barbellColor = if (isFinalState && platesForDrawing.isEmpty()) {
        finalStatePlateColor
    } else {
        defaultColor
    }

    // Determine color and alpha for each plate based on animation state
    // Only highlight the specific instance being modified, not all plates of the same weight
    // Use platesForDrawing which includes the removed plate for REMOVE actions
    val sortedPlatesForHighlighting = platesForDrawing

    // Calculate which plate indices should be highlighted (based on instance position among same-weight plates)
    // In final state, no plates should be highlighted
    val activeHighlightedIndices = remember(highlightedPlateIndices, isFinalState) {
        if (isFinalState) emptySet() else highlightedPlateIndices
    }

    // Green should mean "this position now has a different plate than the initial configuration",
    // not "this plate happened to be removed and re-added during the sequence".
    val newlyAddedPlateIndices = remember(platesForDrawing, previousPlates, isFinalState) {
        if (isFinalState) {
            emptySet<Int>()
        } else {
            platesForDrawing.mapIndexedNotNull { index, plateWeight ->
                if (previousPlates?.getOrNull(index) != plateWeight) {
                    index
                } else {
                    null
                }
            }.toSet()
        }
    }

    val labelTextSize = MaterialTheme.typography.bodyMedium.fontSize

    Canvas(modifier = modifier.graphicsLayer()) {
        val canvasWidth = size.width
        val canvasHeight = size.height
        val centerX = canvasWidth / 2f
        val centerY = canvasHeight / 2f

        // --- 1. SETUP PAINT & METRICS ---
        val textSizePx = labelTextSize.toPx()
        val textPaint = android.graphics.Paint().apply {
            color = labelColor.toArgb()
            textSize = textSizePx
            textAlign = android.graphics.Paint.Align.CENTER
            isAntiAlias = true
        }

        val fontMetrics = textPaint.fontMetrics
        val textHeight = fontMetrics.descent - fontMetrics.ascent

        val textToPlatePadding = labelVerticalPadding.toPx()

        // --- CHANGE HERE: Increased padding from 2.dp to 12.dp ---
        // This forces labels to jump to the next stack level if they are
        // horizontally closer than 12dp.
        val labelCollisionPadding = 6.dp.toPx()


        // Barbell Geometry
        val shaftLength = 20.dp.toPx()
        val stopperWidth = 5.dp.toPx()
        val spacing = 0.dp.toPx()
        val paddingEnd = BarbellEndPaddingDp.dp.toPx()

        val viewportWidthPx = viewportWidth?.toPx()
        val barbellStartX = computeBarbellStartX(
            viewportWidthPx = viewportWidthPx ?: canvasWidth,
            density = this
        )
        val shaftStartX = barbellStartX
        val stopperX = shaftStartX + shaftLength
        val sleeveX = stopperX + spacing + stopperWidth + spacing
        val sleeveWidth = canvasWidth - sleeveX - paddingEnd
        // Scale against the cropped visual sleeve length so only a small empty end remains visible.
        val logicalUsedLength = if (sleeveLength > 0f) sleeveLength else sleeveWidth
        val scaleFactor = sleeveWidth / logicalUsedLength.coerceAtLeast(1f)

        // --- HELPER FUNCTION ---
        fun drawRoundedBlock(
            topLeft: Offset,
            size: Size,
            cornerRadiusPx: Float,
            fillColor: androidx.compose.ui.graphics.Color,
            strokeColor: androidx.compose.ui.graphics.Color? = null,
            strokeWidthPx: Float = 0f
        ) {
            val rect = androidx.compose.ui.geometry.Rect(offset = topLeft, size = size)
            val cornerRadius = CornerRadius(cornerRadiusPx, cornerRadiusPx)

            val roundRect = androidx.compose.ui.geometry.RoundRect(
                rect = rect,
                topLeft = cornerRadius,
                topRight = cornerRadius,
                bottomRight = cornerRadius,
                bottomLeft = cornerRadius
            )

            val path = Path().apply { addRoundRect(roundRect) }

            drawPath(path = path, color = fillColor)

            if (strokeColor != null && strokeWidthPx > 0f) {
                drawPath(
                    path = path,
                    color = strokeColor,
                    style = Stroke(width = strokeWidthPx)
                )
            }
        }

        // --- 2. CALCULATE BOUNDARIES ---
        val verticalLayout = computePlateVerticalLayout(
            canvasHeightPx = canvasHeight,
            labelTextHeightPx = if (plateData.isNotEmpty()) textHeight else 0f,
            labelVerticalPaddingPx = textToPlatePadding,
            minPlateHeightPx = MinimumReadablePlateHeightDp.dp.toPx(),
            maxPlateHeightPx = MaximumPlateHeightDp.dp.toPx(),
        )
        val maxAvailablePlateHeight = verticalLayout.plateHeightPx

        val globalPlateTopY = centerY - (maxAvailablePlateHeight / 2f)
        val globalPlateBottomY = centerY + (maxAvailablePlateHeight / 2f)

        // --- 3. DRAWING ---
        // 1. Proportions (Key to fixing the "Sword" look)
        // Shaft = Thinner (50%), Sleeve = Standard (100%), Collar = Stopper (150%)
        val sleeveDiameter = maxAvailablePlateHeight * 0.2f
        val shaftDiameter = sleeveDiameter * 0.5f
        val collarDiameter = sleeveDiameter * 1.5f

        val sleeveY = centerY - (sleeveDiameter / 2f)
        val shaftY = centerY - (shaftDiameter / 2f)
        val collarY = centerY - (collarDiameter / 2f)

        val barbellCornerRadius = 2.dp.toPx()

        // 2. Draw Barbell Anatomy

        // A. SHAFT
        drawRoundedBlock(
            topLeft = Offset(0f, shaftY),
            size = Size(stopperX, shaftDiameter),
            cornerRadiusPx = 0f,
            fillColor = barbellColor
        )

        // B. COLLAR (The Stopper)
        drawRoundedBlock(
            topLeft = Offset(stopperX, collarY),
            size = Size(stopperWidth, collarDiameter),
            cornerRadiusPx = barbellCornerRadius,
            fillColor = barbellColor
        )

        // C. SLEEVE (No end cap, flat right edge)
        drawRoundedBlock(
            topLeft = Offset(sleeveX, sleeveY),
            size = Size(sleeveWidth, sleeveDiameter),
            cornerRadiusPx = 0f,
            fillColor = barbellColor
        )

        // Reset for drawing plates
        var topRowRightX = sleeveX - labelCollisionPadding
        var bottomRowRightX = sleeveX - labelCollisionPadding
        var currentX = sleeveX

        val plateBorderWidth = 1.5.dp.toPx()

        plateData.forEachIndexed { plateIndex, plateInfo ->
            val scaledThickness = plateInfo.thickness.toFloat() * scaleFactor
            val plateWidth = constrainedPlateWidthPx(
                scaledThicknessPx = scaledThickness,
                minWidthPx = MinPlateWidthDp.dp.toPx(),
                maxWidthPx = MaxPlateWidthDp.dp.toPx(),
                remainingSleeveWidthPx = sleeveX + sleeveWidth - currentX,
            )

            val minHeightRatio = 0.3f
            val weightRatio = sqrt(
                (plateInfo.weight.toFloat() / maxPlateWeight.toFloat()).coerceIn(0f, 1f)
            )
            val plateHeight = maxAvailablePlateHeight * (minHeightRatio + (1f - minHeightRatio) * weightRatio)

            val localPlateY = centerY - (plateHeight / 2f)
            val localPlateTopY = localPlateY
            val localPlateBottomY = localPlateY + plateHeight

            // Get color and alpha for this specific plate instance
            val isHighlighted = activeHighlightedIndices.contains(plateIndex)
            val isNewAtThisPosition = newlyAddedPlateIndices.contains(plateIndex)

            val plateColor = when {
                // Final state: all plates use primary color (this should be the only case in final state)
                isFinalState -> finalStatePlateColor
                // Currently active plate being removed - red with animation
                isHighlighted && activeUiStep?.action == PlateCalculator.Companion.Action.REMOVE -> Red
                // Plates added in the current squashed add step, or positions that differ from the starting configuration.
                isHighlighted && activeUiStep?.action == PlateCalculator.Companion.Action.ADD -> Green
                isNewAtThisPosition -> Green
                // Default color for other plates (onBackground)
                else -> defaultPlateColor
            }

            // All plates use full opacity (no fade animation)
            val plateAlpha = 1f

            // Draw Text
            val plateCenterX = currentX + plateWidth / 2f
            val weightText = plateInfo.weight.compact()
            val labelWidth = textPaint.measureText(weightText)
            val minLabelCenterX = sleeveX + (labelWidth / 2f)
            val labelRightPaddingPx = 4.dp.toPx()
            val maxLabelCenterX = canvasWidth - (labelWidth / 2f) - labelRightPaddingPx

            val preferredIsTop = plateIndex % 2 == 0
            val isTop = preferredIsTop

            val rowRightX = if (isTop) topRowRightX else bottomRowRightX
            val desiredCenterX = plateCenterX.coerceIn(minLabelCenterX, maxLabelCenterX)
            val desiredLeft = desiredCenterX - (labelWidth / 2f)

            val adjustedCenterX = if (desiredLeft > rowRightX + labelCollisionPadding) {
                desiredCenterX
            } else {
                (rowRightX + labelCollisionPadding + (labelWidth / 2f)).coerceAtMost(maxLabelCenterX)
            }

            val adjustedRight = adjustedCenterX + (labelWidth / 2f)
            if (isTop) {
                topRowRightX = adjustedRight
            } else {
                bottomRowRightX = adjustedRight
            }

            // Draw text and guidelines
            val textBaseline: Float
            val labelAnchorY: Float
            val plateCenterY = localPlateY + (plateHeight / 2f)

            if (isTop) {
                val textBoxTop = globalPlateTopY - textToPlatePadding - textHeight
                textBaseline = textBoxTop - fontMetrics.ascent
                labelAnchorY = textBaseline + fontMetrics.descent
            } else {
                val textBoxTop = globalPlateBottomY + textToPlatePadding
                textBaseline = textBoxTop - fontMetrics.ascent
                labelAnchorY = textBoxTop
            }

            val dashPath = Path().apply {
                moveTo(plateCenterX, plateCenterY)
                lineTo(adjustedCenterX, labelAnchorY)
            }
            drawPath(
                path = dashPath,
                color = labelColor.copy(alpha = 0.5f),
                style = Stroke(
                    width = 1.dp.toPx(),
                    pathEffect = PathEffect.dashPathEffect(floatArrayOf(5f, 5f), 0f)
                )
            )

            // Draw plate as a capsule (rectangle with semi-circular ends).
            val plateCornerRadius = (plateWidth / 2f).coerceAtMost(plateHeight / 2f)
            drawRoundedBlock(
                topLeft = Offset(currentX, localPlateY),
                size = Size(plateWidth, plateHeight),
                cornerRadiusPx = plateCornerRadius,
                fillColor = plateColor.copy(alpha = plateAlpha),
                strokeColor = borderColor.copy(alpha = plateAlpha),
                strokeWidthPx = plateBorderWidth
            )

            drawContext.canvas.nativeCanvas.drawText(weightText, adjustedCenterX, textBaseline, textPaint)

            currentX += plateWidth
        }
    }
}

private data class PlateData(
    val weight: Double,
    val thickness: Double
)

@Preview(
    name = "Final plate configuration [Watch4 40mm]",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Final plate configuration [Watch7 44mm]",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun PlatesPagePreview() {
    PlatesPagePreviewContent(animateSteps = false)
}

@Preview(
    name = "Plate change steps [Watch4 40mm]",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Plate change steps [Watch7 44mm]",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun PlatesPageStepsPreview() {
    PlatesPagePreviewContent(animateSteps = true)
}

@Composable
private fun PlatesPagePreviewContent(animateSteps: Boolean) {
    val previewBarbell = remember {
        Barbell(
            id = UUID.randomUUID(),
            name = "Preview Barbell",
            availablePlates = listOf(
                Plate(20.0, 20.0),
                Plate(20.0, 20.0),
                Plate(10.0, 15.0),
                Plate(10.0, 15.0),
                Plate(5.0, 10.0),
                Plate(5.0, 10.0),
                Plate(2.5, 5.0),
                Plate(2.5, 5.0)
            ),
            sleeveLength = 200,
            barWeight = 20.0
        )
    }
    val previewRouteOptions = remember(previewBarbell) {
        PlateCalculator.calculateStartingPlateRouteOptions(
            availablePlates = previewBarbell.availablePlates.map { it.weight },
            startingWeight = 100.0,
            targetWeights = listOf(90.0),
            barWeight = previewBarbell.barWeight,
        )
    }
    var previewPlateChangeResult by remember(previewRouteOptions) {
        mutableStateOf(
            previewRouteOptions
                .first { it.startingPlates == listOf(20.0, 10.0, 10.0) }
                .plateChangeResults
                .single()
        )
    }
    val previewSetDataState = remember {
        mutableStateOf(
            WeightSetData(
                actualReps = 5,
                actualWeight = 90.0,
                volume = 450.0,
                subCategory = SetSubCategory.WorkSet
            ) as SetData
        )
    }
    val previewExerciseId = remember { UUID.randomUUID() }
    val previewSet = remember {
        WeightSet(
            id = UUID.randomUUID(),
            reps = 5,
            weight = 90.0,
            subCategory = SetSubCategory.WorkSet
        )
    }
    val previewState = WorkoutState.Set(
        exerciseId = previewExerciseId,
        set = previewSet,
        setIndex = 0u,
        previousSetData = null,
        currentSetDataState = previewSetDataState,
        hasNoHistory = false,
        skipped = false,
        currentBodyWeight = 0.0,
        plateChangeResult = previewPlateChangeResult,
        streak = 0,
        progressionState = null,
        isWarmupSet = false,
        equipmentId = previewBarbell.id
    )

    MyWorkoutAssistantTheme {
        PlatesPageContent(
            updatedState = previewState,
            equipment = previewBarbell,
            loadedPlateConfigurations = previewRouteOptions.map { it.startingPlates },
            onSelectLoadedPlateConfiguration = { selectedPlates ->
                previewPlateChangeResult = previewRouteOptions
                    .first { it.startingPlates == selectedPlates.sortedDescending() }
                    .plateChangeResults
                    .single()
            },
            animateSteps = animateSteps,
        )
    }
}
