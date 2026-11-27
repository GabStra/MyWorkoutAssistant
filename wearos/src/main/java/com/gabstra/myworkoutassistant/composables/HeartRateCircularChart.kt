package com.gabstra.myworkoutassistant.composables

import android.content.Context
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicText
import androidx.compose.foundation.text.TextAutoSize
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowDownward
import androidx.compose.material.icons.filled.ArrowUpward
import androidx.compose.material.icons.filled.SensorsOff
import androidx.compose.material.icons.filled.Warning
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathOperation
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.PlatformTextStyle
import androidx.compose.ui.text.style.LineHeightStyle
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.preview.WearPreviewDevices
import com.gabstra.myworkoutassistant.preview.WearDevicePreviews
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.wear.compose.material3.CircularProgressIndicator
import androidx.wear.compose.material3.Icon
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.ProgressIndicatorDefaults
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.presentation.theme.numeralMicro
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.ExternalHeartRateConnectionState
import com.gabstra.myworkoutassistant.data.ExternalHeartRateDeviceController
import com.gabstra.myworkoutassistant.data.isReady
import com.gabstra.myworkoutassistant.data.HapticsHelper
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.data.PolarViewModel
import com.gabstra.myworkoutassistant.data.SensorDataViewModel
import com.gabstra.myworkoutassistant.data.getValueInRange
import com.gabstra.myworkoutassistant.presentation.theme.baseline
import com.gabstra.myworkoutassistant.presentation.theme.darkScheme
import com.gabstra.myworkoutassistant.shared.HeartRateSource
import com.gabstra.myworkoutassistant.shared.MediumDarkGray
import com.gabstra.myworkoutassistant.shared.Red
import com.gabstra.myworkoutassistant.shared.colorsByZone
import com.gabstra.myworkoutassistant.shared.getHeartRateFromPercentage
import com.gabstra.myworkoutassistant.shared.getMaxHearthRatePercentage
import com.gabstra.myworkoutassistant.shared.getZoneFromPercentage
import com.gabstra.myworkoutassistant.shared.viewmodels.HeartRateChangeViewModel
import com.gabstra.myworkoutassistant.shared.zoneRanges
import com.google.android.horologist.annotations.ExperimentalHorologistApi
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlin.math.PI
import kotlin.math.roundToInt

enum class HeartRateStatus {
    HIGHER_THAN_TARGET,
    LOWER_THAN_TARGET,
    OUT_OF_MAX,
}

@Composable
fun HrStatusBadge(
    hrStatus: HeartRateStatus?,
    modifier: Modifier = Modifier
) {
    // Store last non-null status so badge content never dereferences null during recomposition or exit animation.
    var lastHrStatus by remember { mutableStateOf<HeartRateStatus?>(null) }
    LaunchedEffect(hrStatus) {
        if (hrStatus != null) lastHrStatus = hrStatus
    }
    AnimatedVisibility(
        visible = hrStatus != null,
        enter = fadeIn(animationSpec = tween(durationMillis = 300)),
        exit = fadeOut(animationSpec = tween(durationMillis = 300))
    ) {
        val status = hrStatus ?: lastHrStatus
        if (status != null) {
            val message = when (status) {
                HeartRateStatus.HIGHER_THAN_TARGET -> stringResource(R.string.chart_hr_above_target)
                HeartRateStatus.LOWER_THAN_TARGET -> stringResource(R.string.chart_hr_below_target)
                HeartRateStatus.OUT_OF_MAX -> stringResource(R.string.chart_hr_max_exceeded)
            }
            val icon = when (status) {
                HeartRateStatus.HIGHER_THAN_TARGET -> Icons.Filled.ArrowUpward
                HeartRateStatus.LOWER_THAN_TARGET -> Icons.Filled.ArrowDownward
                HeartRateStatus.OUT_OF_MAX -> Icons.Filled.Warning
            }
            Box(
                modifier = modifier
                    .fillMaxWidth()
                    .padding(top = 25.dp),
                contentAlignment = Alignment.TopCenter
            ) {
                Box(
                    modifier = Modifier
                        .background(
                            color = Color.Black,
                            shape = RoundedCornerShape(14.dp)
                        )
                        .padding(2.dp)
                ) {
                    Box(
                        modifier = Modifier
                            .background(
                                color = Color.Black,
                                shape = RoundedCornerShape(12.dp)
                            )
                            .border(
                                BorderStroke(1.dp, Red),
                                shape = RoundedCornerShape(12.dp)
                            )
                            .padding(horizontal = 7.5.dp, vertical = 5.dp)
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Icon(
                                imageVector = icon,
                                contentDescription = stringResource(R.string.chart_cd_hr_status),
                                modifier = Modifier.size(15.dp),
                                tint = Red
                            )
                            Spacer(modifier = Modifier.width(2.5.dp))
                            Text(
                                text = message,
                                style = MaterialTheme.typography.bodySmall,
                                color = Red,
                                textAlign = TextAlign.Center
                            )
                        }
                    }
                }
            }
        }
    }
}


@Composable
fun HeartRateCircularChart(
    modifier: Modifier = Modifier,
    zoneSegmentsModifier: Modifier = Modifier,
    heartRateDisplayModifier: Modifier = Modifier,
    appViewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
    heartRateChangeViewModel: HeartRateChangeViewModel,
    hr: Int,
    age: Int,
    measuredMaxHeartRate: Int? = null,
    restingHeartRate: Int? = null,
    lowerBoundMaxHRPercent: Float?,
    upperBoundMaxHRPercent: Float?,
    onHrStatusChange: ((HeartRateStatus?) -> Unit)? = null,
    bottomPositioned: Boolean = false,
    sourceOverride: HeartRateSource? = null,
    sourceLabelOverride: String? = null,
    onCycleSource: (() -> Unit)? = null,
) {
    val mhrPercentage = remember(hr, age, measuredMaxHeartRate, restingHeartRate) {
        getMaxHearthRatePercentage(hr, age, measuredMaxHeartRate, restingHeartRate)
    }
    val scope = rememberWearCoroutineScope()
    var alertJob by remember { mutableStateOf<Job?>(null) }
    var zoneTrackingJob by remember { mutableStateOf<Job?>(null) }

    val currentZone by remember(mhrPercentage) {
        derivedStateOf { getZoneFromPercentage(mhrPercentage) }
    }

    val alertCooldown = 1000L

    var hrStatus by remember { mutableStateOf<HeartRateStatus?>(null) }

    fun startAlertJob() {
        alertJob = scope.launch {
            delay(2000)
            while (isActive) {
                hapticsViewModel.doShortImpulse()
                delay(alertCooldown)
            }
        }
    }

    if (lowerBoundMaxHRPercent != null && upperBoundMaxHRPercent != null) {
        var reachedTargetOnce by remember { mutableStateOf(false) }

        LaunchedEffect(mhrPercentage) {
            if (alertJob?.isActive == true) return@LaunchedEffect

            if (mhrPercentage in lowerBoundMaxHRPercent..upperBoundMaxHRPercent) {
                if (hrStatus == HeartRateStatus.LOWER_THAN_TARGET || hrStatus == HeartRateStatus.HIGHER_THAN_TARGET) {
                    hrStatus = null
                    onHrStatusChange?.invoke(null)
                }

                if (zoneTrackingJob?.isActive == true || reachedTargetOnce) {
                    return@LaunchedEffect
                }

                zoneTrackingJob = scope.launch {
                    delay(5000)
                    reachedTargetOnce = true
                }
            } else {
                zoneTrackingJob?.cancel()

                if (!reachedTargetOnce) {
                    return@LaunchedEffect
                }

                delay(5000)

                val newStatus = if (mhrPercentage < lowerBoundMaxHRPercent) {
                    HeartRateStatus.LOWER_THAN_TARGET
                } else {
                    HeartRateStatus.HIGHER_THAN_TARGET
                }
                hrStatus = newStatus
                onHrStatusChange?.invoke(newStatus)
            }
        }

        // Update callback when status changes
        LaunchedEffect(hrStatus) {
            onHrStatusChange?.invoke(hrStatus)
        }
    }

    LaunchedEffect(mhrPercentage) {
        if (mhrPercentage > 100 && alertJob?.isActive == false) {
            startAlertJob()
            hrStatus = HeartRateStatus.OUT_OF_MAX
            onHrStatusChange?.invoke(HeartRateStatus.OUT_OF_MAX)
            zoneTrackingJob?.cancel()
        } else if (alertJob?.isActive == true && mhrPercentage <= 100) {
            hrStatus = null
            onHrStatusChange?.invoke(null)
            appViewModel.lightScreenUp()
            alertJob?.cancel()
        }
    }

    DisposableEffect(Unit) {
        onDispose {
            alertJob?.cancel()
            zoneTrackingJob?.cancel()
        }
    }

    HeartRateView(
        modifier,
        appViewModel,
        hapticsViewModel,
        heartRateChangeViewModel,
        hr,
        mhrPercentage,
        currentZone,
        colorsByZone,
        lowerBoundMaxHRPercent,
        upperBoundMaxHRPercent,
        zoneSegmentsModifier,
        heartRateDisplayModifier,
        bottomPositioned,
        sourceOverride,
        sourceLabelOverride,
        onCycleSource
    )
}

/** Space kept between the indicator's outer edge and the round screen's chord. */
private val HeartRateIndicatorEdgeInset = 6.dp

/** Gap between the heart glyph and the value/source slot. */
private val HeartRateIndicatorItemGap = 2.5.dp

/**
 * Extra lift for the bottom numeric readout. Its value-centred row shifts the zone chip
 * towards the screen edge, so the default [WorkoutPagerLayoutTokens.BottomIndicatorSpacing]
 * leaves the chip's lower-right corner outside the Watch4 round chord.
 */
private val HeartRateIndicatorRoundLift = 6.dp

/**
 * Width available to a provider label beside the heart glyph. The label is the only variable
 * part of the source readout, so the horizontal inset is reserved here instead of letting a long
 * localized name or device name run under the round screen's circular clip.
 */
internal fun heartRateSourceLabelWidth(
    containerWidth: Dp,
    heartSize: Dp,
    edgeInset: Dp = HeartRateIndicatorEdgeInset,
    itemGap: Dp = HeartRateIndicatorItemGap,
): Dp = (containerWidth - edgeInset * 2f - heartSize - itemGap).coerceAtLeast(1.dp)

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun HeartRateDisplay(
    modifier: Modifier = Modifier,
    bpm: Int,
    textToDisplay: String,
    currentZone: Int,
    colorsByZone: Array<Color>,
    contentWidth: Dp,
    larger: Boolean = false,
    isSource: Boolean = false,
) {
    // Zone chip with black background, colored border, and colored text
    val chipBorderColor = colorsByZone[currentZone]

    val zoneText = "Z$currentZone"
    val shape = RoundedCornerShape(percent = 50)

    val heartColor = if (bpm == 0)
        MediumDarkGray
    else
        colorsByZone[currentZone]

    val valueStyle = when {
        isSource -> MaterialTheme.typography.bodyMedium
        larger -> MaterialTheme.typography.numeralExtraSmall
        else -> MaterialTheme.typography.numeralMicro
    }

    val heartSize = if (larger) 20.dp else 15.dp
    val density = LocalDensity.current
    val textMeasurer = rememberTextMeasurer()
    val zoneStyle = if (larger && !isSource) MaterialTheme.typography.bodyMedium else MaterialTheme.typography.bodySmall
    val widestRepresentativeValue = if ('%' in textToDisplay) "100%" else "999"
    val valueWidth = with(density) {
        maxOf(
            textMeasurer.measure(widestRepresentativeValue, valueStyle).size.width,
            textMeasurer.measure(textToDisplay, valueStyle).size.width,
        ).toDp().coerceAtLeast(45.dp)
    }
    val chipWidth = with(density) {
        val zoneSize = textMeasurer.measure(
            "Z5",
            zoneStyle.copy(platformStyle = PlatformTextStyle(includeFontPadding = false)),
        ).size
        val chipHeight = zoneSize.height.toDp() + 5.dp
        val baseWidth = (zoneSize.width.toDp() + 5.dp)
            .coerceAtLeast(27.5.dp)
        maxOf(baseWidth, chipHeight * 1.25f)
    }

    val sourceLabelWidth = heartRateSourceLabelWidth(contentWidth, 0.dp, itemGap = 0.dp)
    val sourceMinStyle = MaterialTheme.typography.bodySmall
    // Keep provider names readable: short names fit on one line; longer names wrap.
    val sourceNeedsWrap = isSource && remember(
        textToDisplay,
        sourceLabelWidth,
        density,
        sourceMinStyle,
    ) {
        with(density) {
            textMeasurer.measure(
                text = textToDisplay,
                style = sourceMinStyle,
                maxLines = 1,
                softWrap = false,
            ).size.width.toDp() > sourceLabelWidth
        }
    }

    // The source readout drops the zone chip so the provider name gets the whole centered row.
    // Numeric modes keep the chip and the compensating offset that centers the value itself.
    val centerlineOffset = if (isSource) 0.dp else (chipWidth - heartSize) / 2
    // Material's Favorite glyph has built-in horizontal padding. Nudge the glyph towards the
    // value so the visible heart-to-value gap matches the value-to-zone gap.
    val heartOpticalOffset = heartSize * 0.075f

    Row(
        modifier = modifier.offset(x = centerlineOffset),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(HeartRateIndicatorItemGap, Alignment.CenterHorizontally)
    ) {
        if (!isSource) {
            PulsingHeartWithBpm(
                modifier = Modifier.offset(x = heartOpticalOffset),
                bpm = bpm,
                tint = heartColor,
                size = heartSize
            )
        }

        if (isSource) {
            Box(
                modifier = Modifier.width(sourceLabelWidth),
                contentAlignment = Alignment.Center,
            ) {
                if (sourceNeedsWrap) {
                    BasicText(
                        modifier = Modifier.fillMaxWidth(),
                        text = textToDisplay,
                        style = sourceMinStyle.copy(
                            color = MaterialTheme.colorScheme.onBackground,
                            textAlign = TextAlign.Center,
                            platformStyle = PlatformTextStyle(includeFontPadding = false),
                        ),
                        maxLines = 2,
                        softWrap = true,
                    )
                } else {
                    BasicText(
                        modifier = Modifier.fillMaxWidth(),
                        text = textToDisplay,
                        style = valueStyle.copy(
                            color = MaterialTheme.colorScheme.onBackground,
                            textAlign = TextAlign.Center,
                            platformStyle = PlatformTextStyle(includeFontPadding = false),
                        ),
                        maxLines = 1,
                        softWrap = false,
                        autoSize = TextAutoSize.StepBased(
                            minFontSize = sourceMinStyle.fontSize,
                            maxFontSize = valueStyle.fontSize,
                        ),
                    )
                }
            }
        } else {
            TightNumericText(
                text = textToDisplay,
                modifier = Modifier.width(valueWidth),
                style = valueStyle,
                color = if (bpm == 0) MediumDarkGray else MaterialTheme.colorScheme.onBackground,
                textAlign = TextAlign.Center,
            )
        }

        if (!isSource) {
            Box(
                modifier = Modifier.width(chipWidth),
                contentAlignment = Alignment.Center
            ) {
                if (currentZone > 0) Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .border(BorderStroke(1.dp, chipBorderColor), shape)
                        .background(
                            color = MaterialTheme.colorScheme.background,
                            shape = shape
                        ),
                    contentAlignment = Alignment.Center
                ) {
                    BasicText(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(2.5.dp),
                        text = zoneText,
                        style = zoneStyle
                            .copy(
                                textAlign = TextAlign.Center,
                                color = chipBorderColor,
                                platformStyle = PlatformTextStyle(includeFontPadding = false),
                            ),
                        maxLines = 1,
                        softWrap = false,
                    )
                }
            }
        }
    }
}

@Composable
private fun TargetRangeArc(
    modifier: Modifier = Modifier,
    startAngle: Float,
    endAngle: Float,
    color: Color,
    strokeWidth: Dp,
    borderWidth: Dp,
    innerBorderWidth: Dp,
) {
    val backgroundColor = MaterialTheme.colorScheme.background

    fun annularArcPath(
        center: Offset,
        outerRadius: Float,
        innerRadius: Float,
        start: Float,
        end: Float,
        roundCaps: Boolean = true
    ): Path {
        val sweep = end - start
        if (outerRadius <= 0f || innerRadius <= 0f || innerRadius >= outerRadius || sweep == 0f) {
            return Path()
        }

        val outerRect = Rect(
            center.x - outerRadius,
            center.y - outerRadius,
            center.x + outerRadius,
            center.y + outerRadius
        )
        val innerRect = Rect(
            center.x - innerRadius,
            center.y - innerRadius,
            center.x + innerRadius,
            center.y + innerRadius
        )

        val centerlineRadius = (outerRadius + innerRadius) / 2f
        val capRadius = (outerRadius - innerRadius) / 2f

        val ring = Path().apply {
            fillType = androidx.compose.ui.graphics.PathFillType.NonZero
            arcTo(outerRect, start, sweep, false)
            arcTo(innerRect, start + sweep, -sweep, false)
            close()
        }

        if (!roundCaps) return ring
        if (capRadius <= 0f) return ring


        fun endpointCapPath(angleDeg: Float): Path {
            val angleRad = Math.toRadians(angleDeg.toDouble())
            val capCenter = Offset(
                x = center.x + (kotlin.math.cos(angleRad) * centerlineRadius).toFloat(),
                y = center.y + (kotlin.math.sin(angleRad) * centerlineRadius).toFloat()
            )

            return Path().apply {
                addOval(
                    Rect(
                        capCenter.x - capRadius,
                        capCenter.y - capRadius,
                        capCenter.x + capRadius,
                        capCenter.y + capRadius
                    )
                )
            }
        }

        val startCap = endpointCapPath(start)
        val endCap = endpointCapPath(start + sweep)
        return Path.combine(
            PathOperation.Union,
            Path.combine(PathOperation.Union, ring, startCap),
            endCap
        )
    }

    Canvas(modifier = modifier) {
        val diameterPx = size.minDimension
        if (diameterPx <= 0f) return@Canvas

        val center = Offset(size.width / 2f, size.height / 2f)
        val outerRadius = diameterPx / 2f

        val strokePx = strokeWidth.toPx()
        val borderPx = borderWidth.toPx()
        val innerBorderPx = innerBorderWidth.toPx()
        val nudgePx = 2.dp.toPx()

        if (strokePx <= 0f || borderPx < 0f || innerBorderPx < 0f) return@Canvas

        fun pxToDegrees(gapPx: Float): Float = (gapPx / (PI.toFloat() * diameterPx)) * 360f

        val nudgeDeg = pxToDegrees(nudgePx)
        val s = startAngle - nudgeDeg
        val e = endAngle + nudgeDeg

        val outerExtraDeg = pxToDegrees(  2.dp.toPx())
        val innerMaskExtraDeg = pxToDegrees(innerBorderPx)

        val outerExpanded = annularArcPath(
            center = center,
            outerRadius = outerRadius,
            innerRadius = outerRadius - strokePx,
            start = s + pxToDegrees(innerBorderPx) - outerExtraDeg,
            end = e - pxToDegrees(innerBorderPx) + outerExtraDeg,
            roundCaps = true
        )

        val middleOuter = outerRadius - borderPx
        val middleStroke = strokePx - borderPx * 2f
        val middle = annularArcPath(
            center = center,
            outerRadius = middleOuter,
            innerRadius = middleOuter - middleStroke,
            start = startAngle + innerMaskExtraDeg,
            end = endAngle - innerMaskExtraDeg,
            roundCaps = true
        )

        val outerBorder = Path.combine(PathOperation.Difference, outerExpanded, middle)

        val colorExpanded = annularArcPath(
            center = center,
            outerRadius = outerRadius,
            innerRadius = outerRadius - strokePx,
            start = s + pxToDegrees(innerBorderPx),
            end = e - pxToDegrees(innerBorderPx),
            roundCaps = true
        )

        val innerInset = borderPx - innerBorderPx
        val innerMaskOuter = outerRadius - innerInset
        val innerMaskStroke = strokePx - borderPx * 2f + innerBorderPx * 2f
        val innerMask = annularArcPath(
            center = center,
            outerRadius = innerMaskOuter,
            innerRadius = innerMaskOuter - innerMaskStroke,
            start = s + pxToDegrees(innerBorderPx),
            end = e - pxToDegrees(innerBorderPx),
            roundCaps = true
        )

        val colorWithoutMiddle = Path.combine(PathOperation.Difference, colorExpanded, middle)
        val finalColor = Path.combine(PathOperation.Difference, colorWithoutMiddle, innerMask)

        //drawPath(path = outerExpanded, color = Color.Magenta)
        drawPath(path = outerBorder, color = backgroundColor)
        drawPath(path = finalColor, color = color)
        //drawPath(path = middle, color = Color.Magenta)
    }
}

@OptIn(ExperimentalHorologistApi::class)
@Composable
private fun ZoneSegment(
    modifier: Modifier = Modifier,
    index: Int,
    currentZone: Int,
    hr: Int,
    mhrPercentage: Float,
    zoneRanges: Array<Pair<Float, Float>>,
    colorsByZone: Array<Color>,
    startAngle: Float,
    endAngle: Float,
    lowerBound: Float,
    upperBound: Float,
) {
    if (index !in zoneRanges.indices || index !in colorsByZone.indices) return

    fun computeProgress(): Float = when {
        hr == 0 -> 0f
        currentZone == index -> {
            if (upperBound > lowerBound)
                ((mhrPercentage - lowerBound) / (upperBound - lowerBound)).coerceIn(0f, 1f)
            else if (mhrPercentage >= lowerBound) 1f else 0f
        }

        currentZone > index -> 1f
        else -> 0f
    }

    val progressState = remember { mutableFloatStateOf(computeProgress()) }

    LaunchedEffect(hr, mhrPercentage, currentZone, lowerBound, upperBound, index) {
        progressState.floatValue = computeProgress()
    }

    val trackColor = remember(currentZone, index, hr) {
        if (currentZone == index && hr > 0) {
            colorsByZone[index].copy(alpha = 0.5f)
        } else {
            MediumDarkGray
        }
    }

    CircularProgressIndicator(
        progress = {
            progressState.floatValue
        },
        modifier = modifier,
        colors = ProgressIndicatorDefaults.colors(
            indicatorColor = colorsByZone[index],
            trackColor = trackColor
        ),
        strokeWidth = 4.dp,
        startAngle = startAngle,
        endAngle = endAngle,
    )
}

fun extractRotationAngles(
    zoneCount: Int,
    zoneRanges: Array<Pair<Float, Float>>,
    lowerBoundMaxHRPercent: Float?,
    upperBoundMaxHRPercent: Float?,
    totalStartAngle: Float,
    segmentArcAngle: Float,
    paddingAngle: Float
): Pair<Float?, Float?> {
    // Sanity check to make sure we have valid zone data
    if (segmentArcAngle <= 0f || zoneCount <= 0) {
        return Pair(null, null)
    }

    var foundLowerBoundRotationAngle: Float? = null
    var foundUpperBoundRotationAngle: Float? = null

    // Check each zone to find where the indicators should be placed
    for (index in 0 until zoneCount) {
        val startAngle = totalStartAngle + index * (segmentArcAngle + paddingAngle)
        val endAngle = startAngle + segmentArcAngle
        val (lowerBound, upperBound) = zoneRanges[index + 1]

        // Check for lower bound indicator
        if (lowerBoundMaxHRPercent != null &&
            lowerBoundMaxHRPercent >= lowerBound && lowerBoundMaxHRPercent < upperBound
        ) {

            val percentageInZone = if (upperBound > lowerBound) {
                ((lowerBoundMaxHRPercent - lowerBound) / (upperBound - lowerBound))
            } else {
                0f
            }
            foundLowerBoundRotationAngle = getValueInRange(startAngle, endAngle, percentageInZone)
        }

        // Check for upper bound indicator
        if (upperBoundMaxHRPercent != null &&
            upperBoundMaxHRPercent > lowerBound && upperBoundMaxHRPercent <= upperBound
        ) {

            val percentageInZone = if (upperBound > lowerBound) {
                ((upperBoundMaxHRPercent - lowerBound) / (upperBound - lowerBound))
            } else {
                0f
            }
            foundUpperBoundRotationAngle = getValueInRange(startAngle, endAngle, percentageInZone)
        }
    }

    return Pair(foundLowerBoundRotationAngle, foundUpperBoundRotationAngle)
}

@OptIn(ExperimentalHorologistApi::class, ExperimentalFoundationApi::class)
@Composable
private fun HeartRateView(
    modifier: Modifier,
    appViewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
    heartRateChangeViewModel: HeartRateChangeViewModel,
    hr: Int,
    mhrPercentage: Float,
    currentZone: Int,
    colorsByZone: Array<Color>,
    lowerBoundMaxHRPercent: Float?,
    upperBoundMaxHRPercent: Float?,
    zoneSegmentsModifier: Modifier,
    heartRateDisplayModifier: Modifier,
    bottomPositioned: Boolean,
    sourceOverride: HeartRateSource?,
    sourceLabelOverride: String?,
    onCycleSource: (() -> Unit)?
) {
    val screenState by appViewModel.screenState.collectAsState()
    val displayMode = screenState.hrDisplayMode
    val workoutSource by appViewModel.activeHeartRateSource.collectAsState()
    val workoutSources by appViewModel.availableHeartRateSources.collectAsState()
    val activeSource = if (onCycleSource != null) sourceOverride else workoutSource
    // The consumer may know the concrete provider (for example Samsung Health versus the
    // generic watch sensor); fall back to the shared source enum labels when it does not.
    val sourceLabel = sourceLabelOverride?.takeIf { it.isNotBlank() } ?: when (activeSource) {
        HeartRateSource.WATCH_SENSOR -> stringResource(R.string.chart_hr_source_sensor)
        HeartRateSource.POLAR_BLE -> stringResource(R.string.wear_freeform_heart_rate_source_polar)
        HeartRateSource.WHOOP_BLE -> stringResource(R.string.wear_freeform_heart_rate_source_whoop)
        null -> stringResource(R.string.chart_hr_source_unknown)
    }

    val textToDisplay by remember(hr, mhrPercentage, displayMode, sourceLabel) {
        derivedStateOf {
            when (displayMode) {
                0 -> hr.toString()
                1 -> "${mhrPercentage.roundToInt()}%"
                else -> sourceLabel
            }
        }
    }

    val zoneCount = colorsByZone.size - 1
    val totalStartAngle = if (bottomPositioned) 40f else 130f
    val totalEndAngle = if (bottomPositioned) 140f else 230f
    val bottomReadoutOffset = 37.dp +
        10.dp * (LocalDensity.current.fontScale - 1f).coerceAtLeast(0f)
    val numericReadoutBottomOffset = when {
        bottomPositioned -> bottomReadoutOffset
        displayMode == 2 -> WorkoutPagerLayoutTokens.BottomIndicatorSpacing + 18.dp
        else -> WorkoutPagerLayoutTokens.BottomIndicatorSpacing + HeartRateIndicatorRoundLift
    }
    val paddingAngle = 1f

    val totalArcAngle by remember { derivedStateOf { totalEndAngle - totalStartAngle } }
    val segmentArcAngle by remember(zoneCount, totalArcAngle, paddingAngle) {
        derivedStateOf {
            if (zoneCount > 0) {
                (totalArcAngle - (zoneCount - 1).coerceAtLeast(0) * paddingAngle) / zoneCount
            } else {
                0f
            }
        }
    }

    val context = LocalContext.current

    val onSwitchClick = remember(appViewModel, context) {
        {
            appViewModel.switchHrDisplayMode()
            hapticsViewModel.doGentleVibration()
        }
    }
    val onChangeSource = {
        if (onCycleSource != null) {
            onCycleSource()
        } else if (workoutSources.size > 1) {
            val next = (workoutSources.indexOf(workoutSource) + 1) % workoutSources.size
            appViewModel.setActiveHrSource(workoutSources[next])
            hapticsViewModel.doGentleVibration()
        }
    }
    val indicatorInteraction = Modifier.combinedClickable(
        onClick = onSwitchClick,
        onLongClick = onChangeSource,
        onLongClickLabel = stringResource(R.string.chart_cd_change_hr_source),
    )

    Box(modifier = modifier) {
        Box(
            modifier = Modifier.fillMaxSize(),
            contentAlignment = Alignment.BottomCenter
        ) {

            if (hr == 0 && displayMode != 2) {
                Box(
                    modifier = Modifier
                        .size(48.dp)
                        .offset(y = -(if (bottomPositioned) bottomReadoutOffset - 8.dp else 0.dp))
                        .then(indicatorInteraction)
                        .then(heartRateDisplayModifier),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        imageVector = Icons.Filled.SensorsOff,
                        contentDescription = stringResource(R.string.chart_cd_disconnected),
                        modifier = Modifier.size(if (bottomPositioned) 20.dp else 15.dp),
                        tint = MediumDarkGray,
                    )
                }
            } else {
                HeartRateDisplay(
                    modifier = Modifier
                        .width(if (displayMode == 2) 160.dp else if (bottomPositioned) 150.dp else 120.dp)
                        .height(if (displayMode == 2) 42.dp else if (bottomPositioned) 32.dp else 25.dp)
                        .offset(y = -numericReadoutBottomOffset)
                        .then(indicatorInteraction)
                        .then(heartRateDisplayModifier),
                    bpm = hr,
                    textToDisplay = textToDisplay,
                    currentZone = currentZone,
                    colorsByZone = colorsByZone,
                    contentWidth = if (displayMode == 2) 160.dp else if (bottomPositioned) 150.dp else 120.dp,
                    larger = bottomPositioned,
                    isSource = displayMode == 2
                )
            }

            val (lowerBoundRotationAngle, upperBoundRotationAngle) = extractRotationAngles(
                zoneCount = zoneCount,
                zoneRanges = zoneRanges,
                lowerBoundMaxHRPercent = lowerBoundMaxHRPercent,
                upperBoundMaxHRPercent = upperBoundMaxHRPercent,
                totalStartAngle = totalStartAngle,
                segmentArcAngle = segmentArcAngle,
                paddingAngle = paddingAngle
            )

            if (segmentArcAngle > 0f && zoneCount > 0) {
                for (index in 0 until zoneCount) {
                    val startAngle = totalStartAngle + index * (segmentArcAngle + paddingAngle)
                    val endAngle = startAngle + segmentArcAngle
                    val (lowerBound, upperBound) = zoneRanges[index + 1]

                    ZoneSegment(
                        modifier = Modifier
                            .fillMaxSize()
                            .padding(10.dp)
                            .then(zoneSegmentsModifier),
                        index = index + 1,
                        currentZone = currentZone,
                        hr = hr,
                        mhrPercentage = mhrPercentage,
                        zoneRanges = zoneRanges,
                        colorsByZone = colorsByZone,
                        startAngle = startAngle,
                        endAngle = endAngle,
                        lowerBound = lowerBound,
                        upperBound = upperBound
                    )
                }
            }

            if (lowerBoundRotationAngle != null && upperBoundRotationAngle != null) {
                // Lit means "the zone chip currently shows the target zone". When the
                // flagged bounds are a preset zone, lighting follows zone equality —
                // a numeric range can never light the arc inside a different zone.
                // A custom range is not a zone, so it falls back to the raw bounds.
                val targetZone = zoneRanges.indexOfFirst {
                    it.first == lowerBoundMaxHRPercent && it.second == upperBoundMaxHRPercent
                }.takeIf { it > 0 }
                val arcLit = if (targetZone != null) {
                    currentZone == targetZone
                } else {
                    mhrPercentage in lowerBoundMaxHRPercent!!..upperBoundMaxHRPercent!!
                }

                TargetRangeArc(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(3.dp)
                        .then(zoneSegmentsModifier),
                    startAngle = lowerBoundRotationAngle,
                    endAngle = upperBoundRotationAngle,
                    color = if (arcLit) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.primary.copy(alpha = 0.5f),
                    strokeWidth = 18.dp,
                    borderWidth = 6.dp,
                    innerBorderWidth = 4.dp
                )
            }
        }
    }
}

@Composable
fun HeartRateLive(
    modifier: Modifier = Modifier,
    zoneSegmentsModifier: Modifier = Modifier,
    heartRateDisplayModifier: Modifier = Modifier,
    appViewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
    heartRateChangeViewModel: HeartRateChangeViewModel,
    hrViewModel: SensorDataViewModel,
    externalHeartRateControllers: List<ExternalHeartRateDeviceController>,
    includeWatchSensor: Boolean = true,
    userAge: Int,
    measuredMaxHeartRate: Int? = null,
    restingHeartRate: Int? = null,
    lowerBoundMaxHRPercent: Float?,
    upperBoundMaxHRPercent: Float?,
    onHrStatusChange: ((HeartRateStatus?) -> Unit)? = null,
) {
    // Sweat loss and skin temperature exist only on the Samsung tracker path. Collect them only
    // while those trackers are actually running, so the stock sensor path records nothing.
    val auxSensorsAvailable by hrViewModel.auxSensorsAvailable.collectAsState()
    LaunchedEffect(auxSensorsAvailable) {
        if (!auxSensorsAvailable) return@LaunchedEffect
        launch {
            hrViewModel.sweatLossMl.collect { lossMl ->
                lossMl?.let { appViewModel.registerSweatLossSample(it) }
            }
        }
        launch {
            hrViewModel.skinTempCelsius.collect { celsius ->
                celsius?.let { appViewModel.registerSkinTemperature(it) }
            }
        }
    }

    val activeSource by appViewModel.activeHeartRateSource.collectAsState()
    val availableSources by appViewModel.availableHeartRateSources.collectAsState()
    val watchHeartRate by hrViewModel.heartRateBpm.collectAsState()
    val activeExternalController = externalHeartRateControllers.firstOrNull {
        it.source == activeSource
    }
    val externalHeartRate by (
        activeExternalController?.hrBpm?.collectAsState() ?: remember { mutableStateOf(null) }
        )
    val activeConnectionState by (
        activeExternalController?.connectionState?.collectAsState()
            ?: remember { mutableStateOf<ExternalHeartRateConnectionState?>(null) }
        )
    val activeDeviceLabel = when (val state = activeConnectionState) {
        is ExternalHeartRateConnectionState.Connected -> state.deviceLabel
        is ExternalHeartRateConnectionState.Streaming -> state.deviceLabel
        else -> null
    }?.takeIf { it.isNotBlank() }
    val hr = when {
        activeExternalController != null -> externalHeartRate
        includeWatchSensor -> watchHeartRate
        else -> null
    } ?: 0

    val currentHr = rememberUpdatedState(hr)
    LaunchedEffect(Unit) {
        while (true) {
            heartRateChangeViewModel.registerHeartRate(currentHr.value)
            delay(1000)
        }
    }

    HeartRateCircularChart(
        modifier = modifier,
        zoneSegmentsModifier = zoneSegmentsModifier,
        heartRateDisplayModifier = heartRateDisplayModifier,
        appViewModel = appViewModel,
        hapticsViewModel = hapticsViewModel,
        heartRateChangeViewModel = heartRateChangeViewModel,
        hr = hr,
        age = userAge,
        measuredMaxHeartRate = measuredMaxHeartRate,
        restingHeartRate = restingHeartRate,
        lowerBoundMaxHRPercent = lowerBoundMaxHRPercent,
        upperBoundMaxHRPercent = upperBoundMaxHRPercent,
        onHrStatusChange = onHrStatusChange,
        sourceOverride = activeSource,
        sourceLabelOverride = activeDeviceLabel,
        onCycleSource = {
            val connected = availableSources.filter { source ->
                source != HeartRateSource.WATCH_SENSOR ||
                    (includeWatchSensor && (watchHeartRate ?: 0) > 0)
            }
            if (connected.isNotEmpty()) {
                val next = connected[(connected.indexOf(activeSource) + 1) % connected.size]
                if (next != activeSource) {
                    appViewModel.setActiveHrSource(next)
                    hapticsViewModel.doGentleVibration()
                }
            }
        }
    )
}

// Create ViewModels outside composable to avoid "Constructing a view model in a composable" warning.
// Each preview owns its display mode so a shared mutable singleton cannot leak the previous
// device's mode into the next capture.
private fun previewHeartRateAppViewModel(displayMode: Int): AppViewModel =
    AppViewModel().apply { repeat(displayMode) { switchHrDisplayMode() } }

private val previewAppViewModel = previewHeartRateAppViewModel(displayMode = 1)
private val previewAppViewModelSource = previewHeartRateAppViewModel(displayMode = 2)
private val previewHeartRateChangeViewModel = HeartRateChangeViewModel()

// Helper function to create HapticsViewModel outside composable context
private fun createPreviewHapticsViewModel(context: Context): HapticsViewModel {
    return HapticsViewModel(context, HapticsHelper(context))
}

@WearDevicePreviews
@Composable
private fun HeartRateCircularChartPreview() {
    val context = LocalContext.current
    val hapticsViewModel = remember(context) { createPreviewHapticsViewModel(context) }
    MaterialTheme(
        colorScheme = darkScheme,
        typography = baseline,
    ) {
        HeartRateCircularChart(
            modifier = Modifier.fillMaxSize(),
            appViewModel = previewAppViewModel,
            hapticsViewModel = hapticsViewModel,
            heartRateChangeViewModel = previewHeartRateChangeViewModel,
            hr = getHeartRateFromPercentage(119f, 30),
            age = 30,
            lowerBoundMaxHRPercent = 65f,
            upperBoundMaxHRPercent = 75f
        )
    }
}

/** Source mode is a separate deterministic capture; it uses the real watch-sensor label. */
@WearDevicePreviews
@Composable
private fun HeartRateCircularChartSourcePreview() {
    val context = LocalContext.current
    val hapticsViewModel = remember(context) { createPreviewHapticsViewModel(context) }
    MaterialTheme(
        colorScheme = darkScheme,
        typography = baseline,
    ) {
        HeartRateCircularChart(
            modifier = Modifier.fillMaxSize(),
            appViewModel = previewAppViewModelSource,
            hapticsViewModel = hapticsViewModel,
            heartRateChangeViewModel = previewHeartRateChangeViewModel,
            hr = 132,
            age = 30,
            lowerBoundMaxHRPercent = null,
            upperBoundMaxHRPercent = null,
            sourceOverride = HeartRateSource.WATCH_SENSOR,
            onCycleSource = {},
        )
    }
}

@Preview(
    name = "HR Above Target Badge [Watch4 40mm]",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "HR Above Target Badge [Watch7 44mm]",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun HrStatusBadgePreview() {
    MaterialTheme(
        colorScheme = darkScheme,
        typography = baseline,
    ) {
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(MaterialTheme.colorScheme.background)
        ) {
            HrStatusBadge(hrStatus = HeartRateStatus.HIGHER_THAN_TARGET)
        }
    }
}
