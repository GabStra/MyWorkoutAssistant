package com.gabstra.myworkoutassistant.composables

import android.content.Context
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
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
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowDownward
import androidx.compose.material.icons.filled.ArrowUpward
import androidx.compose.material.icons.filled.SensorsOff
import androidx.compose.material.icons.filled.Warning
import androidx.compose.runtime.Composable
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathOperation
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.LineHeightStyle
import androidx.compose.ui.text.AnnotatedString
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
import com.gabstra.myworkoutassistant.shared.zoneRanges
import com.google.android.horologist.annotations.ExperimentalHorologistApi
import com.gabstra.myworkoutassistant.presentation.theme.tertiaryContent
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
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
    modifier: Modifier = Modifier,
    messageOverride: String? = null
) {
    // Store last non-null status so badge content never dereferences null during recomposition or exit animation.
    var lastHrStatus by remember { mutableStateOf<HeartRateStatus?>(null) }
    var lastMessage by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(hrStatus, messageOverride) {
        if (hrStatus != null) {
            lastHrStatus = hrStatus
            lastMessage = messageOverride
        }
    }
    AnimatedVisibility(
        visible = hrStatus != null,
        enter = fadeIn(animationSpec = tween(durationMillis = 300)),
        exit = fadeOut(animationSpec = tween(durationMillis = 300))
    ) {
        val status = hrStatus ?: lastHrStatus
        if (status != null) {
            val message = (if (hrStatus == null) lastMessage else messageOverride) ?: when (status) {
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
                    .padding(top = 29.dp),
                contentAlignment = Alignment.TopCenter
            ) {
                val accent = when (status) {
                    HeartRateStatus.LOWER_THAN_TARGET -> Color(0xFF8ED5FF)
                    HeartRateStatus.HIGHER_THAN_TARGET -> Color(0xFFFFC16B)
                    HeartRateStatus.OUT_OF_MAX -> Color(0xFFFF8080)
                }
                val shape = RoundedCornerShape(percent = 50)
                Row(
                    modifier = Modifier
                        .background(Color.Black, shape)
                        .background(accent.copy(alpha = 0.15f), shape)
                        .border(1.dp, accent.copy(alpha = 0.6f), shape)
                        // The arrow vector has extra transparent space on its leading edge.
                        .padding(start = if (status == HeartRateStatus.OUT_OF_MAX) 8.dp else 6.dp,
                            end = 8.dp, top = 3.dp, bottom = 3.dp),
                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Icon(
                        imageVector = icon,
                        contentDescription = null,
                        modifier = Modifier.size(14.dp),
                        tint = accent
                    )
                    Text(
                        text = message,
                        style = MaterialTheme.typography.bodyExtraSmall,
                        color = Color.White,
                        textAlign = TextAlign.Center,
                        maxLines = 1
                    )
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
    visible: Boolean = true,
) {
    val mhrPercentage = remember(hr, age, measuredMaxHeartRate, restingHeartRate) {
        getMaxHearthRatePercentage(hr, age, measuredMaxHeartRate, restingHeartRate)
    }
    val currentZone = getZoneFromPercentage(mhrPercentage)
    fun bpm(percent: Float) = getHeartRateFromPercentage(percent, age, measuredMaxHeartRate, restingHeartRate)
    val lower = lowerBoundMaxHRPercent?.let(::bpm)
    val upper = upperBoundMaxHRPercent?.let(::bpm)
    val deviation = when {
        hr <= 0 -> null
        mhrPercentage > 100 -> HeartRateStatus.OUT_OF_MAX
        lower == null || upper == null -> null
        hr < lower -> HeartRateStatus.LOWER_THAN_TARGET
        hr > upper -> HeartRateStatus.HIGHER_THAN_TARGET
        else -> null
    }
    val report by rememberUpdatedState(onHrStatusChange)
    var reachedTarget by remember(lower, upper, sourceOverride) { mutableStateOf(false) }
    var overMax by remember { mutableStateOf(false) }
    // A changing pulse in the same band must not restart the five-second delay.
    LaunchedEffect(lower, upper, sourceOverride, hr > 0, deviation) {
        if (overMax && deviation != HeartRateStatus.OUT_OF_MAX) appViewModel.lightScreenUp()
        overMax = deviation == HeartRateStatus.OUT_OF_MAX
        report?.invoke(if (overMax) deviation else null)
        if (hr <= 0) {
            reachedTarget = false
            return@LaunchedEffect
        }
        if (overMax) {
            delay(2000)
            while (isActive) {
                hapticsViewModel.doShortImpulse()
                delay(1000)
            }
        }
        if (lower == null || upper == null) return@LaunchedEffect
        // Allow a gradual warm-up, but always warn about sustained overshooting.
        if (deviation == HeartRateStatus.LOWER_THAN_TARGET && !reachedTarget) return@LaunchedEffect
        delay(5000)
        if (deviation == null) reachedTarget = true else report?.invoke(deviation)
    }

    if (!visible) return
    HeartRateView(
        modifier,
        appViewModel,
        hapticsViewModel,
        hr,
        mhrPercentage,
        currentZone,
        hr > 0 && lower != null && upper != null && deviation == null,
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

/** How long a long press shows the source name before returning to the chosen readout. */
private const val HeartRateSourceRevealMillis = 2_000L

/** Space kept between the indicator's outer edge and the round screen's chord. */
private val HeartRateIndicatorEdgeInset = 6.dp

/** Gap between the heart glyph and the value/source slot. */
private val HeartRateIndicatorItemGap = 5.dp

/** The metrics viewport must follow the raised readout at larger font scales. */
internal fun freeformReadoutLift(fontScale: Float): Dp = 10.dp * (fontScale - 1f).coerceAtLeast(0f)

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

@Composable
private fun HeartRateDisplay(
    textToDisplay: String,
    contentWidth: Dp,
    contentHeight: Dp,
    larger: Boolean = false,
    isSource: Boolean = false,
    showBpm: Boolean = false,
    inTarget: Boolean,
) {
    val density = LocalDensity.current
    if (isSource) {
        // At large font the bigger style wraps a long source name into the metric above it.
        val style = if (larger && density.fontScale <= 1.1f) {
            MaterialTheme.typography.bodyMedium
        } else {
            MaterialTheme.typography.bodySmall
        }
        val labelWidth = heartRateSourceLabelWidth(contentWidth, 0.dp, itemGap = 0.dp)
        FadingText(
            text = textToDisplay,
            modifier = Modifier.width(labelWidth),
            style = style,
            textAlign = TextAlign.Center,
            maxLines = if (with(density) { style.lineHeight.toDp() * 2 <= contentHeight }) 2 else 1,
        )
        return
    }

    val valueColor = if (inTarget) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onBackground
    TightNumericText(
        text = if (showBpm) {
            styledMetricSuffixes(
                "$textToDisplay bpm", if (inTarget) valueColor else MaterialTheme.colorScheme.tertiaryContent, "bpm",
            )
        } else {
            AnnotatedString(textToDisplay)
        },
        style = if (larger) MaterialTheme.typography.numeralExtraSmall else MaterialTheme.typography.numeralMicro,
        color = valueColor,
        textAlign = TextAlign.Center,
    )
}

internal val WorkoutTrackWidth = 4.dp

@Composable
internal fun WorkoutTargetArc(
    startAngle: Float,
    endAngle: Float,
    inTarget: Boolean,
    modifier: Modifier = Modifier,
) {
    val accent = MaterialTheme.colorScheme.primary
    val background = MaterialTheme.colorScheme.background
    Canvas(Modifier.fillMaxSize().padding(3.dp).then(modifier)) {
        // Both indicators inset the track by 10 dp. Keep every mask on its centerline.
        val trackRadius = WorkoutTrackWidth.toPx() / 2f
        val radius = size.minDimension / 2f - (10.dp - 3.dp).toPx() - trackRadius
        val outerCap = 9.dp.toPx()
        if (radius <= outerCap || endAngle < startAngle) return@Canvas
        fun degrees(px: Float) = (px / radius * 180f / PI).toFloat()
        fun cap(angle: Float, halfWidth: Float): Path {
            val radians = Math.toRadians(angle.toDouble())
            val point = center + Offset(kotlin.math.cos(radians).toFloat(), kotlin.math.sin(radians).toFloat()) * radius
            return Path().apply { addOval(Rect(point, halfWidth)) }
        }

        fun band(halfWidth: Float, inset: Float): Path {
            val trim = minOf(degrees(inset), (endAngle - startAngle) / 2f)
            val start = startAngle + trim
            val end = endAngle - trim
            if (end <= start) return cap(start, halfWidth)
            val body = Path().apply {
                arcTo(Rect(center, radius + halfWidth), start, end - start, false)
                arcTo(Rect(center, radius - halfWidth), end, start - end, false)
                close()
            }
            return Path.combine(PathOperation.Union,
                Path.combine(PathOperation.Union, body, cap(start, halfWidth)), cap(end, halfWidth))
        }

        // A wider opening cuts through the track before its semicircle begins.
        // Match the stroke exactly, including where the track resumes outside the outline.
        val opening = band(trackRadius, 4.dp.toPx())
        val outside = degrees(outerCap + trackRadius)
        var mask = Path.combine(PathOperation.Difference, band(outerCap, -trackRadius), opening)
        for (angle in listOf(startAngle - outside, endAngle + outside)) {
            mask = Path.combine(PathOperation.Difference, mask, cap(angle, trackRadius))
        }
        drawPath(mask, background)
        val outline = Path.combine(PathOperation.Difference,
            band(outerCap, 2.dp.toPx()), band(outerCap - 2.dp.toPx(), 2.dp.toPx()))
        drawPath(outline, if (inTarget) accent else accent.copy(alpha = 0.5f))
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
        strokeWidth = WorkoutTrackWidth,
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
    hr: Int,
    mhrPercentage: Float,
    currentZone: Int,
    inTarget: Boolean,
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
    // A long press can switch between sources showing near-identical numbers, so name the new one.
    var sourceRevealRequest by remember { mutableIntStateOf(0) }
    var revealSource by remember { mutableStateOf(false) }
    LaunchedEffect(sourceRevealRequest) {
        if (sourceRevealRequest == 0) return@LaunchedEffect
        revealSource = true
        delay(HeartRateSourceRevealMillis)
        revealSource = false
    }
    val displayMode = if (revealSource) 2 else screenState.hrDisplayMode
    val workoutSource by appViewModel.activeHeartRateSource.collectAsState()
    val workoutSources by appViewModel.availableHeartRateSources.collectAsState()
    val activeSource = if (onCycleSource != null) sourceOverride else workoutSource
    // The consumer may know the concrete provider (for example "Sensor" or a strap name); fall back to the shared source enum labels when it does not.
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
    // The regular readout lives between the exercise and the pager dots. Freeform
    // reserves a taller band above its bottom arc. Keep the same center in every mode.
    val screenWidth = LocalConfiguration.current.screenWidthDp.dp
    val readoutWidth = if (bottomPositioned) minOf(150.dp, screenWidth * 0.68f)
        else minOf(132.dp, screenWidth * 0.56f)
    val readoutCenter = if (bottomPositioned) {
        52.dp + freeformReadoutLift(LocalDensity.current.fontScale)
    } else WorkoutPagerLayoutTokens.HeartRateReadoutCenter
    val readoutHeight = if (bottomPositioned) 40.dp else WorkoutPagerLayoutTokens.HeartRateReadoutHeight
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
            revealSource = false
            appViewModel.switchHrDisplayMode()
            hapticsViewModel.doGentleVibration()
        }
    }
    val onChangeSource = {
        sourceRevealRequest++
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

            Box(
                modifier = Modifier
                    .width(readoutWidth)
                    .height(readoutHeight)
                    .offset(y = -(readoutCenter - readoutHeight / 2))
                    .then(indicatorInteraction)
                    .then(heartRateDisplayModifier),
                contentAlignment = Alignment.Center,
            ) {
                if (hr == 0 && displayMode != 2) {
                    Icon(
                        imageVector = Icons.Filled.SensorsOff,
                        contentDescription = stringResource(R.string.chart_cd_disconnected),
                        modifier = Modifier.size(if (bottomPositioned) 20.dp else 15.dp),
                        tint = MediumDarkGray,
                    )
                } else {
                    HeartRateDisplay(
                        textToDisplay = textToDisplay,
                        contentWidth = readoutWidth,
                        contentHeight = readoutHeight,
                        larger = bottomPositioned,
                        isSource = displayMode == 2,
                        showBpm = displayMode == 0,
                        inTarget = inTarget,
                    )
                }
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
                // A custom range is not a zone, so it uses the same rounded BPM limits as alerts.
                val targetZone = zoneRanges.indexOfFirst {
                    it.first == lowerBoundMaxHRPercent && it.second == upperBoundMaxHRPercent
                }.takeIf { it > 0 }
                val arcLit = if (targetZone != null) {
                    currentZone == targetZone
                } else {
                    inTarget
                }

                WorkoutTargetArc(lowerBoundRotationAngle, upperBoundRotationAngle, arcLit, zoneSegmentsModifier)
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
    hrViewModel: SensorDataViewModel,
    externalHeartRateControllers: List<ExternalHeartRateDeviceController>,
    includeWatchSensor: Boolean = true,
    userAge: Int,
    measuredMaxHeartRate: Int? = null,
    restingHeartRate: Int? = null,
    lowerBoundMaxHRPercent: Float?,
    upperBoundMaxHRPercent: Float?,
    onHrStatusChange: ((HeartRateStatus?) -> Unit)? = null,
    visible: Boolean = true,
    onCycleToPower: (() -> Unit)? = null,
) {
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

    HeartRateCircularChart(
        modifier = modifier,
        zoneSegmentsModifier = zoneSegmentsModifier,
        heartRateDisplayModifier = heartRateDisplayModifier,
        appViewModel = appViewModel,
        hapticsViewModel = hapticsViewModel,
        hr = hr,
        age = userAge,
        measuredMaxHeartRate = measuredMaxHeartRate,
        restingHeartRate = restingHeartRate,
        lowerBoundMaxHRPercent = lowerBoundMaxHRPercent,
        upperBoundMaxHRPercent = upperBoundMaxHRPercent,
        onHrStatusChange = onHrStatusChange,
        visible = visible,
        sourceOverride = activeSource,
        sourceLabelOverride = activeDeviceLabel,
        onCycleSource = {
            val connected = availableSources.filter { source ->
                source != HeartRateSource.WATCH_SENSOR ||
                    (includeWatchSensor && (watchHeartRate ?: 0) > 0)
            }
            if (onCycleToPower != null && (connected.isEmpty() || activeSource == connected.last())) {
                connected.firstOrNull()?.let { appViewModel.setActiveHrSource(it) }
                onCycleToPower()
                hapticsViewModel.doGentleVibration()
            } else if (connected.isNotEmpty()) {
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
