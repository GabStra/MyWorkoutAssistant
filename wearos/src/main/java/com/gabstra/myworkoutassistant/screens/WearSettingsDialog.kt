package com.gabstra.myworkoutassistant.screens

import android.content.Context
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.Hyphens
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.window.DialogWindowProvider
import androidx.wear.compose.foundation.lazy.TransformingLazyColumn
import androidx.wear.compose.foundation.lazy.TransformingLazyColumnScope
import androidx.wear.compose.foundation.lazy.TransformingLazyColumnItemScope
import androidx.wear.compose.foundation.lazy.rememberTransformingLazyColumnState
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.ScreenScaffold
import androidx.wear.compose.material3.ScrollIndicator
import androidx.wear.compose.material3.ScrollIndicatorDefaults
import androidx.wear.compose.material3.SurfaceTransformation
import androidx.wear.compose.material3.SwitchButton
import androidx.wear.compose.material3.Text
import androidx.wear.compose.material3.lazy.ResponsiveTransformationSpec
import androidx.wear.compose.material3.lazy.TransformationSpec
import androidx.wear.compose.material3.lazy.TransformationVariableSpec
import androidx.wear.compose.material3.lazy.rememberTransformationSpec
import androidx.wear.compose.material3.lazy.transformedHeight
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.samsung.rememberSamsungHeartRateAvailable
import com.gabstra.myworkoutassistant.composables.ButtonWithText
import com.gabstra.myworkoutassistant.composables.StepControlButton
import com.gabstra.myworkoutassistant.composables.WearTonalContentButton
import com.gabstra.myworkoutassistant.composables.dimmedWindowBrightness
import com.gabstra.myworkoutassistant.composables.readSystemBrightnessAsWindowOverride
import com.gabstra.myworkoutassistant.data.DimmingPreferences
import com.gabstra.myworkoutassistant.data.FreeformHeartRateSource
import com.gabstra.myworkoutassistant.data.FreeformHeartRateSourceCatalog
import com.gabstra.myworkoutassistant.data.FreeformSensorPreferences
import com.gabstra.myworkoutassistant.presentation.theme.tertiaryContent
import com.gabstra.myworkoutassistant.repository.MotionSensorRepository
import com.gabstra.myworkoutassistant.shared.MediumDarkGray
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import kotlinx.coroutines.delay

/**
 * Outer horizontal inset for the settings list. This deliberately stays below the scaffold's
 * rounded-screen inset so switch rows keep enough label width for long single-word sensor names
 * (for example "Accelerometer" on the 40mm Watch4) instead of breaking them mid-word.
 */
private val SETTINGS_LIST_HORIZONTAL_PADDING = 6.dp

/**
 * Row-local padding for switch rows. Tightening the default 14dp horizontal padding gives the
 * label column the room it needs while keeping a safe inset from the stadium shape at the start.
 */
private val SENSOR_ROW_CONTENT_PADDING = PaddingValues(
    start = 10.dp,
    top = 8.dp,
    end = 8.dp,
    bottom = 8.dp,
)

/**
 * Full-screen Wear settings surface reachable from the workout selection home screen.
 *
 * It follows the same dialog-based pattern as [ProfilePickerDialog] so settings stay available
 * without leaving the watch's existing navigation graph.
 */
@Composable
fun WearSettingsDialog(
    onProfileSelectorClick: () -> Unit,
    onClearLocalData: () -> Unit,
    onDismiss: () -> Unit,
    // Previews open the list at a later section; production always starts at the top.
    initialItemIndex: Int = 0,
) {
    val context = LocalContext.current
    var showProfilePicker by remember { mutableStateOf(false) }
    var hasSelectablePhoneProfiles by remember(context) {
        mutableStateOf(
            Profiles.remoteActiveProfileId(context) != null &&
                (Profiles.remoteProfileCount(context) ?: 0) > 1
        )
    }
    var selectedProfileName by remember(context) {
        mutableStateOf(
            Profiles.activeProfile(context).name.takeIf { Profiles.hasLocalProfileChoice(context) }
        )
    }
    val availableSensors = remember(context) { availableCaptureSensors(context) }
    var enabledSensors by remember(context) {
        mutableStateOf(FreeformSensorPreferences.enabledSensors(context))
    }
    val samsungHeartRateAvailable = rememberSamsungHeartRateAvailable()
    val availableHeartRateSources = remember(context, samsungHeartRateAvailable) {
        FreeformHeartRateSourceCatalog.availableSources(context).let { sources ->
            if (samsungHeartRateAvailable) sources else sources - FreeformHeartRateSource.SAMSUNG_HEALTH
        }
    }
    var enabledHeartRateSources by remember(context) {
        mutableStateOf(FreeformSensorPreferences.enabledHeartRateSources(context))
    }
    var heartRateSource by remember(context) {
        mutableStateOf(FreeformSensorPreferences.liveHeartRateSource(context))
    }
    var runningGpsEnabled by remember(context) {
        mutableStateOf(FreeformSensorPreferences.isRunningGpsEnabled(context))
    }

    DisposableEffect(context) {
        val profileIndexObserver = Profiles.observeProfileIndex(context) { profileIndex ->
            hasSelectablePhoneProfiles =
                Profiles.remoteActiveProfileId(context) != null &&
                    (Profiles.remoteProfileCount(context) ?: 0) > 1
            selectedProfileName = profileIndex.profiles
                .firstOrNull { it.id == profileIndex.activeProfileId }
                ?.name
                ?.takeIf { Profiles.hasLocalProfileChoice(context) }
        }
        onDispose { profileIndexObserver.close() }
    }

    val openProfilePicker = {
        onProfileSelectorClick()
        showProfilePicker = true
    }

    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(
            dismissOnBackPress = true,
            dismissOnClickOutside = false,
            usePlatformDefaultWidth = false,
        ),
    ) {
        Box(
            modifier = Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background),
            contentAlignment = Alignment.Center,
        ) {
            val scrollState =
                rememberTransformingLazyColumnState(initialAnchorItemIndex = initialItemIndex)
            val spec = rememberTransformationSpec(
                ResponsiveTransformationSpec.smallScreen(
                    containerAlpha = TransformationVariableSpec(1f),
                    contentAlpha = TransformationVariableSpec(1f),
                    scale = TransformationVariableSpec(0.75f),
                ),
                ResponsiveTransformationSpec.largeScreen(
                    containerAlpha = TransformationVariableSpec(1f),
                    contentAlpha = TransformationVariableSpec(1f),
                    scale = TransformationVariableSpec(0.6f),
                ),
            )
            ScreenScaffold(
                modifier = Modifier.fillMaxSize(),
                scrollState = scrollState,
                overscrollEffect = null,
                scrollIndicator = {
                    ScrollIndicator(
                        state = scrollState,
                        colors = ScrollIndicatorDefaults.colors(
                            indicatorColor = MaterialTheme.colorScheme.onBackground,
                            trackColor = MediumDarkGray,
                        ),
                    )
                },
            ) { contentPadding ->
                TransformingLazyColumn(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(horizontal = SETTINGS_LIST_HORIZONTAL_PADDING),
                    contentPadding = contentPadding,
                    state = scrollState,
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    item {
                        Text(
                            modifier = Modifier
                                .fillMaxWidth()
                                .transformedSettingsItem(this, spec)
                                .semantics { heading() },
                            text = stringResource(R.string.wear_settings),
                            style = MaterialTheme.typography.titleMedium,
                            textAlign = TextAlign.Center,
                        )
                    }

                    if (hasSelectablePhoneProfiles || selectedProfileName != null) {
                        item {
                            Text(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .transformedSettingsItem(this, spec)
                                    .semantics { heading() },
                                text = stringResource(R.string.wear_profile_header),
                                style = MaterialTheme.typography.titleSmall,
                                textAlign = TextAlign.Center,
                            )
                        }

                        if (hasSelectablePhoneProfiles && selectedProfileName == null) {
                            item {
                                ButtonWithText(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .transformedHeight(this, spec),
                                    transformation = SurfaceTransformation(spec),
                                    text = stringResource(R.string.wear_profiles),
                                    onClick = openProfilePicker,
                                )
                            }
                        }

                        selectedProfileName?.let { profileName ->
                            item {
                                val switchProfileCd =
                                    stringResource(R.string.wear_switch_profile_cd, profileName)
                                val selectedProfileCd =
                                    stringResource(R.string.wear_selected_profile_cd, profileName)
                                Box(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .transformedSettingsItem(this, spec),
                                    contentAlignment = Alignment.Center,
                                ) {
                                    val chipContent: @Composable () -> Unit = {
                                        Text(
                                            modifier = Modifier.widthIn(max = 156.dp),
                                            text = profileName,
                                            textAlign = TextAlign.Center,
                                            style = MaterialTheme.typography.labelMedium,
                                            maxLines = 1,
                                            overflow = TextOverflow.Ellipsis,
                                        )
                                    }
                                    if (hasSelectablePhoneProfiles) {
                                        WearTonalContentButton(
                                            modifier = Modifier
                                                .widthIn(max = 180.dp)
                                                .heightIn(min = 48.dp)
                                                .semantics { contentDescription = switchProfileCd },
                                            transformation = SurfaceTransformation(spec),
                                            onClick = openProfilePicker,
                                        ) {
                                            chipContent()
                                        }
                                    } else {
                                        Box(
                                            modifier = Modifier
                                                .widthIn(max = 180.dp)
                                                .heightIn(min = 48.dp)
                                                .clip(RoundedCornerShape(percent = 50))
                                                .background(MaterialTheme.colorScheme.secondaryContainer)
                                                .padding(horizontal = 12.dp, vertical = 6.dp)
                                                .semantics { contentDescription = selectedProfileCd },
                                            contentAlignment = Alignment.Center,
                                        ) {
                                            chipContent()
                                        }
                                    }
                                }
                            }
                        }
                    }

                    item {
                        DimBrightnessControl(Modifier.fillMaxWidth().transformedSettingsItem(this, spec))
                    }
                    item {
                        DimmingSettingControl(
                            modifier = Modifier.fillMaxWidth().transformedSettingsItem(this, spec),
                            setting = DimmingPreferences.delaySeconds,
                            title = stringResource(R.string.wear_dim_delay),
                            decreaseDescription = stringResource(R.string.wear_dim_delay_shorter),
                            increaseDescription = stringResource(R.string.wear_dim_delay_longer),
                            formatValue = { "${it}s" },
                        )
                    }

                    item {
                        Text(
                            modifier = Modifier
                                .fillMaxWidth()
                                .transformedSettingsItem(this, spec)
                                .semantics { heading() },
                            text = stringResource(R.string.wear_freeform_sensors_header),
                            style = MaterialTheme.typography.titleSmall,
                            textAlign = TextAlign.Center,
                        )
                    }
                    item {
                        Text(
                            modifier = Modifier
                                .fillMaxWidth()
                                .transformedSettingsItem(this, spec),
                            text = stringResource(R.string.wear_freeform_sensors_description),
                            style = MaterialTheme.typography.bodySmall,
                            textAlign = TextAlign.Center,
                            color = MaterialTheme.colorScheme.tertiaryContent,
                        )
                    }
                    FreeformSensorPreferences.SELECTABLE_SENSORS.forEach { sensorType ->
                        item {
                            SensorToggleRow(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .transformedHeight(this, spec),
                                transformation = SurfaceTransformation(spec),
                                label = stringResource(sensorType.labelRes()),
                                checked = sensorType in enabledSensors,
                                available = sensorType in availableSensors,
                                onCheckedChange = { enabled ->
                                    FreeformSensorPreferences.setEnabled(context, sensorType, enabled)
                                    enabledSensors = FreeformSensorPreferences.enabledSensors(context)
                                },
                            )
                        }
                    }
                    item {
                        SensorToggleRow(
                            modifier = Modifier
                                .fillMaxWidth()
                                .transformedHeight(this, spec),
                            transformation = SurfaceTransformation(spec),
                            label = stringResource(R.string.wear_freeform_running_gps_label),
                            checked = runningGpsEnabled,
                            // GPS capability belongs to the recording service; the choice itself is
                            // always editable so an existing opt-in can also be turned back off.
                            available = true,
                            onCheckedChange = { enabled ->
                                FreeformSensorPreferences.setRunningGpsEnabled(context, enabled)
                                runningGpsEnabled =
                                    FreeformSensorPreferences.isRunningGpsEnabled(context)
                            },
                        )
                    }
                    item {
                        Text(
                            modifier = Modifier
                                .fillMaxWidth()
                                .transformedSettingsItem(this, spec),
                            text = stringResource(R.string.wear_freeform_running_gps_note),
                            style = MaterialTheme.typography.labelSmall,
                            textAlign = TextAlign.Center,
                            color = MaterialTheme.colorScheme.tertiaryContent,
                        )
                    }

                    if (MotionSensorType.HEART_RATE in enabledSensors &&
                        (
                            availableHeartRateSources.isNotEmpty() ||
                                enabledHeartRateSources.isNotEmpty() ||
                                heartRateSource != null
                            )
                    ) {
                        heartRateSourceItems(
                            availableSources = availableHeartRateSources,
                            enabledSources = enabledHeartRateSources,
                            selectedSource = heartRateSource,
                            spec = spec,
                            onSourceEnabledChange = { source, enabled ->
                                FreeformSensorPreferences.setHeartRateSourceEnabled(
                                    context,
                                    source,
                                    enabled,
                                )
                                enabledHeartRateSources =
                                    FreeformSensorPreferences.enabledHeartRateSources(context)
                                if (heartRateSource == null || heartRateSource !in enabledHeartRateSources) {
                                    heartRateSource = FreeformSensorPreferences.liveHeartRateSource(
                                        context = context,
                                        enabledSources = enabledHeartRateSources,
                                    )
                                }
                            },
                        )
                    }

                    item {
                        Spacer(modifier = Modifier.height(4.dp))
                    }
                    item {
                        ButtonWithText(
                            modifier = Modifier
                                .fillMaxWidth()
                                .transformedHeight(this, spec),
                            transformation = SurfaceTransformation(spec),
                            text = stringResource(R.string.wear_clear_local_data),
                            onClick = onClearLocalData,
                        )
                    }
                    item {
                        ButtonWithText(
                            modifier = Modifier
                                .fillMaxWidth()
                                .transformedHeight(this, spec),
                            transformation = SurfaceTransformation(spec),
                            text = stringResource(R.string.wear_close),
                            onClick = onDismiss,
                        )
                    }
                }
            }
        }
    }

    if (showProfilePicker) {
        ProfilePickerDialog(
            onDismiss = { showProfilePicker = false },
        )
    }
}

@Composable
private fun DimBrightnessControl(modifier: Modifier) {
    val context = LocalContext.current
    var previewPercent by remember { mutableStateOf<Int?>(null) }

    // The settings dialog owns the visible window, not the workout activity.
    val window = (LocalView.current.parent as? DialogWindowProvider)?.window
    previewPercent?.let { selected ->
        if (window != null) {
            DisposableEffect(window) {
                val previous = window.attributes.screenBrightness
                onDispose {
                    window.attributes = window.attributes.apply { screenBrightness = previous }
                }
            }
            LaunchedEffect(window, selected) {
                val awake = readSystemBrightnessAsWindowOverride(context)
                window.attributes = window.attributes.apply {
                    screenBrightness = dimmedWindowBrightness(selected, awake)
                }
                delay(3_000L)
                previewPercent = null
            }
        }
    }

    DimmingSettingControl(
        modifier = modifier,
        setting = DimmingPreferences.brightnessPercent,
        title = stringResource(R.string.wear_dim_brightness),
        decreaseDescription = stringResource(R.string.wear_dim_brightness_lower),
        increaseDescription = stringResource(R.string.wear_dim_brightness_raise),
        formatValue = { "$it%" },
        onChanged = { previewPercent = it },
    )
}

@Composable
private fun DimmingSettingControl(
    modifier: Modifier,
    setting: DimmingPreferences.Setting,
    title: String,
    decreaseDescription: String,
    increaseDescription: String,
    formatValue: (Int) -> String,
    onChanged: (Int) -> Unit = {},
) {
    val context = LocalContext.current
    val levels = setting.levels
    var value by remember(context, setting) { mutableIntStateOf(setting.get(context)) }

    fun adjust(delta: Int) {
        val next = value + delta
        if (next !in levels) return
        setting.set(context, next)
        value = next
        onChanged(next)
    }

    Column(modifier, horizontalAlignment = Alignment.CenterHorizontally) {
        Text(
            text = title,
            style = MaterialTheme.typography.titleSmall,
            textAlign = TextAlign.Center,
        )
        Row(verticalAlignment = Alignment.CenterVertically) {
            StepControlButton(
                increment = false,
                contentDescription = decreaseDescription,
                enabled = value > levels.first,
                onTap = { adjust(-levels.step) },
            )
            Text(
                modifier = Modifier.widthIn(min = 54.dp),
                text = formatValue(value),
                style = MaterialTheme.typography.labelLarge,
                textAlign = TextAlign.Center,
            )
            StepControlButton(
                increment = true,
                contentDescription = increaseDescription,
                enabled = value < levels.last,
                onTap = { adjust(levels.step) },
            )
        }
    }
}

private fun Modifier.transformedSettingsItem(
    lazyItemScope: TransformingLazyColumnItemScope,
    spec: TransformationSpec,
): Modifier = this
    .transformedHeight(lazyItemScope, spec)
    .graphicsLayer {
        with(lazyItemScope) {
            with(spec) { applyContainerTransformation(scrollProgress) }
        }
    }

@Composable
private fun SensorToggleRow(
    modifier: Modifier = Modifier,
    transformation: SurfaceTransformation? = null,
    label: String,
    checked: Boolean,
    available: Boolean,
    onCheckedChange: (Boolean) -> Unit,
) {
    SwitchButton(
        modifier = modifier.fillMaxWidth(),
        transformation = transformation,
        checked = checked,
        onCheckedChange = onCheckedChange,
        contentPadding = SENSOR_ROW_CONTENT_PADDING,
        // An unavailable source may still be persisted as enabled (for example a strap removed
        // from the phone config). Keep it toggleable so the user can turn it off.
        enabled = available || checked,
        label = {
            Text(
                text = label,
                // Widening the row keeps short sensor names on one line. Hyphenation stays
                // enabled only as a language-aware last resort for genuinely longer localized
                // words or large font scales; it must never force an English-specific break.
                style = MaterialTheme.typography.bodyMedium.copy(hyphens = Hyphens.Auto),
                textAlign = TextAlign.Start,
            )
        },
        secondaryLabel = if (available) {
            null
        } else {
            {
                Text(
                    text = stringResource(R.string.wear_sensor_unavailable),
                    style = MaterialTheme.typography.labelSmall,
                    textAlign = TextAlign.Start,
                    color = MaterialTheme.colorScheme.tertiaryContent,
                )
            }
        },
    )
}

private fun MotionSensorType.labelRes(): Int = when (this) {
    MotionSensorType.ACCELEROMETER -> R.string.wear_sensor_accelerometer
    MotionSensorType.GYROSCOPE -> R.string.wear_sensor_gyroscope
    MotionSensorType.ROTATION_VECTOR -> R.string.wear_sensor_orientation
    MotionSensorType.GRAVITY -> R.string.wear_sensor_gravity
    MotionSensorType.LINEAR_ACCELERATION -> R.string.wear_sensor_linear_acceleration
    MotionSensorType.PRESSURE -> R.string.wear_sensor_pressure
    MotionSensorType.HEART_RATE -> R.string.wear_sensor_heart_rate
    MotionSensorType.STEP_COUNTER -> R.string.wear_sensor_step_counter
    MotionSensorType.CYCLING_POWER -> R.string.wear_cycling_power
}

private fun TransformingLazyColumnScope.heartRateSourceItems(
    availableSources: Set<FreeformHeartRateSource>,
    enabledSources: Set<FreeformHeartRateSource>,
    selectedSource: FreeformHeartRateSource?,
    spec: TransformationSpec,
    onSourceEnabledChange: (FreeformHeartRateSource, Boolean) -> Unit,
) {
    item {
        Text(
            modifier = Modifier
                .fillMaxWidth()
                .padding(top = 4.dp)
                .transformedSettingsItem(this, spec)
                .semantics { heading() },
            text = stringResource(R.string.wear_freeform_heart_rate_source_header),
            style = MaterialTheme.typography.titleSmall,
            textAlign = TextAlign.Center,
        )
    }
    item {
        Text(
            modifier = Modifier
                .fillMaxWidth()
                .transformedSettingsItem(this, spec),
            text = stringResource(R.string.wear_freeform_heart_rate_sources_note),
            style = MaterialTheme.typography.labelSmall,
            textAlign = TextAlign.Center,
            color = MaterialTheme.colorScheme.tertiaryContent,
        )
    }
    HEART_RATE_SOURCE_DISPLAY_ORDER
        // An enabled but unavailable source stays listed so it can be switched off.
        // Samsung is offered only while it works; one already on stays so it can be turned off.
        .filter {
            it in availableSources || it in enabledSources ||
                (it == selectedSource && it != FreeformHeartRateSource.SAMSUNG_HEALTH)
        }
        .forEach { source ->
            item {
                SensorToggleRow(
                    modifier = Modifier
                        .fillMaxWidth()
                        .transformedHeight(this, spec),
                    transformation = SurfaceTransformation(spec),
                    label = stringResource(source.labelRes()),
                    checked = source in enabledSources,
                    available = source in availableSources,
                    onCheckedChange = { enabled ->
                        onSourceEnabledChange(source, enabled)
                    },
                )
            }
        }
    if (selectedSource == FreeformHeartRateSource.SAMSUNG_HEALTH && selectedSource in availableSources) {
        item {
            Text(
                modifier = Modifier
                    .fillMaxWidth()
                    .transformedSettingsItem(this, spec),
                text = stringResource(R.string.wear_freeform_heart_rate_source_samsung_note),
                style = MaterialTheme.typography.labelSmall,
                textAlign = TextAlign.Center,
                color = MaterialTheme.colorScheme.tertiaryContent,
            )
        }
    }
    if (selectedSource == FreeformHeartRateSource.SAMSUNG_HEALTH && selectedSource !in availableSources) {
        item {
            Text(
                modifier = Modifier.fillMaxWidth().transformedSettingsItem(this, spec),
                text = stringResource(R.string.wear_freeform_samsung_unavailable),
                style = MaterialTheme.typography.labelSmall,
                textAlign = TextAlign.Center,
                color = MaterialTheme.colorScheme.tertiaryContent,
            )
        }
    }
    val unavailableSelectedSource = selectedSource?.takeIf {
        it !in availableSources && it != FreeformHeartRateSource.SAMSUNG_HEALTH
    }
    if (unavailableSelectedSource != null) {
        item {
            Text(
                modifier = Modifier
                    .fillMaxWidth()
                    .transformedSettingsItem(this, spec),
                text = stringResource(
                    R.string.wear_freeform_heart_rate_source_selected_unavailable,
                    stringResource(unavailableSelectedSource.labelRes()),
                ),
                style = MaterialTheme.typography.labelSmall,
                textAlign = TextAlign.Center,
                color = MaterialTheme.colorScheme.tertiaryContent,
            )
        }
    } else if (selectedSource?.isExternalDevice == true) {
        item {
            Text(
                modifier = Modifier
                    .fillMaxWidth()
                    .transformedSettingsItem(this, spec),
                text = stringResource(R.string.wear_freeform_heart_rate_source_external_note),
                style = MaterialTheme.typography.labelSmall,
                textAlign = TextAlign.Center,
                color = MaterialTheme.colorScheme.tertiaryContent,
            )
        }
    }
}

private val HEART_RATE_SOURCE_DISPLAY_ORDER = listOf(
    FreeformHeartRateSource.WATCH_SENSOR,
    FreeformHeartRateSource.SAMSUNG_HEALTH,
    FreeformHeartRateSource.POLAR_BLE,
    FreeformHeartRateSource.WHOOP_BLE,
)

private fun FreeformHeartRateSource.labelRes(): Int = when (this) {
    FreeformHeartRateSource.WATCH_SENSOR -> R.string.wear_freeform_heart_rate_source_watch
    FreeformHeartRateSource.SAMSUNG_HEALTH -> R.string.wear_freeform_heart_rate_source_samsung
    FreeformHeartRateSource.POLAR_BLE -> R.string.wear_freeform_heart_rate_source_polar
    FreeformHeartRateSource.WHOOP_BLE -> R.string.wear_freeform_heart_rate_source_whoop
}

/**
 * Heart rate can come from the standard sensor, Samsung Health, or a configured strap, so the
 * public sensor inventory alone would incorrectly mark it unavailable. Any freeform-capable source
 * counts here; the source chooser then exposes only those that actually resolve.
 */
private fun availableCaptureSensors(context: Context): Set<MotionSensorType> {
    val standardSensors = MotionSensorRepository(context).availableSensors()
    if (MotionSensorType.HEART_RATE in standardSensors) return standardSensors
    val hasHeartRateSource = FreeformHeartRateSourceCatalog.availableSources(context).isNotEmpty()
    return if (hasHeartRateSource) standardSensors + MotionSensorType.HEART_RATE else standardSensors
}
