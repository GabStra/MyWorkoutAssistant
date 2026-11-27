package com.gabstra.myworkoutassistant.data

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.content.ContextCompat
import androidx.core.content.edit
import com.gabstra.myworkoutassistant.repository.SamsungHeartRatePreferences
import com.gabstra.myworkoutassistant.repository.SamsungSensorDataRepository
import com.gabstra.myworkoutassistant.repository.SensorDataRepository
import com.gabstra.myworkoutassistant.shared.ExternalHeartRateConfig
import com.gabstra.myworkoutassistant.shared.HeartRateSource
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSensorConfig
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType

/**
 * Heart-rate sources that a freeform recording can actually collect.
 *
 * The watch and Samsung Health sources are hardware capabilities; Polar and WHOOP are external
 * straps configured for the active profile. The recording service owns every source, so a
 * freeform session writes the same stream to the live heart-rate UI and to the stored samples.
 */
enum class FreeformHeartRateSource {
    WATCH_SENSOR,
    SAMSUNG_HEALTH,
    POLAR_BLE,
    WHOOP_BLE;

    /** True for a paired strap rather than a sensor built into the watch. */
    val isExternalDevice: Boolean
        get() = this == POLAR_BLE || this == WHOOP_BLE

    /**
     * Maps the freeform choice onto the shared source model used by the external controllers.
     * Samsung Health is still the watch's own sensor from the capture point of view.
     */
    fun toHeartRateSource(): HeartRateSource = when (this) {
        WATCH_SENSOR, SAMSUNG_HEALTH -> HeartRateSource.WATCH_SENSOR
        POLAR_BLE -> HeartRateSource.POLAR_BLE
        WHOOP_BLE -> HeartRateSource.WHOOP_BLE
    }
}

/** Capability discovery shared by the settings UI and the recording service. */
object FreeformHeartRateSourceCatalog {
    fun availableSources(context: Context): Set<FreeformHeartRateSource> =
        availableSources(context, FreeformExternalHeartRateSources.configured(context))

    /**
     * Availability with external configurations supplied by the caller. The recording service
     * resolves the active profile's configs once per start attempt so the advertised sources and
     * the snapshotted device configuration cannot disagree.
     */
    internal fun availableSources(
        context: Context,
        externalConfigs: Map<FreeformHeartRateSource, ExternalHeartRateConfig>,
    ): Set<FreeformHeartRateSource> = buildSet {
        if (SensorDataRepository(context).hasHeartRateCapability()) {
            add(FreeformHeartRateSource.WATCH_SENSOR)
        }
        if (SamsungSensorDataRepository(context).hasHeartRateCapability()) {
            add(FreeformHeartRateSource.SAMSUNG_HEALTH)
        }
        addAll(externalConfigs.keys)
    }
}

/**
 * Persisted sensor selection for freeform recordings.
 *
 * The selection is read when a recording starts so it never changes an in-flight session. Each
 * sensor is stored under its own key, so toggles are independent and adding a future sensor keeps
 * the existing choices intact. The defaults match the previous full capture configuration.
 */
object FreeformSensorPreferences {
    internal const val PREFS_NAME = "wear_freeform_sensor_prefs"
    private const val KEY_PREFIX = "enabled_"
    private const val KEY_HEART_RATE_SOURCE = "heart_rate_source"
    private const val KEY_HR_SOURCE_ENABLED_PREFIX = "heart_rate_source_enabled_"
    private const val KEY_RUNNING_GPS_ENABLED = "running_gps_enabled"

    /** Order used by the Wear settings UI: core motion, optional motion, then heart rate. */
    val SELECTABLE_SENSORS: List<MotionSensorType> = listOf(
        MotionSensorType.ACCELEROMETER,
        MotionSensorType.GYROSCOPE,
        MotionSensorType.ROTATION_VECTOR,
        MotionSensorType.GRAVITY,
        MotionSensorType.LINEAR_ACCELERATION,
        MotionSensorType.PRESSURE,
        MotionSensorType.HEART_RATE,
    )

    val CORE_SENSORS: Set<MotionSensorType> = setOf(
        MotionSensorType.ACCELEROMETER,
        MotionSensorType.GYROSCOPE,
        MotionSensorType.ROTATION_VECTOR,
    )

    val DEFAULT_ENABLED_SENSORS: Set<MotionSensorType> = SELECTABLE_SENSORS.toSet()

    fun isEnabled(context: Context, type: MotionSensorType): Boolean =
        prefs(context).getBoolean(key(type), type in DEFAULT_ENABLED_SENSORS)

    fun setEnabled(context: Context, type: MotionSensorType, enabled: Boolean) {
        prefs(context).edit { putBoolean(key(type), enabled) }
    }

    /** Every selected sensor, including [MotionSensorType.HEART_RATE]. */
    fun enabledSensors(context: Context): Set<MotionSensorType> {
        val prefs = prefs(context)
        return SELECTABLE_SENSORS
            .filterTo(linkedSetOf()) { type ->
                prefs.getBoolean(key(type), type in DEFAULT_ENABLED_SENSORS)
            }
    }

    /**
     * Motion sensors only. Freeform heart rate is measured by its own service, so permission and
     * collector setup should use [isHeartRateEnabled] instead of expecting it in this list.
     */
    fun enabledMotionSensors(context: Context): List<MotionSensorType> =
        enabledSensors(context).filter { it != MotionSensorType.HEART_RATE }

    fun isHeartRateEnabled(context: Context): Boolean =
        isEnabled(context, MotionSensorType.HEART_RATE)

    fun setHeartRateEnabled(context: Context, enabled: Boolean) {
        setEnabled(context, MotionSensorType.HEART_RATE, enabled)
    }

    /**
     * GPS capture for freeform recordings: outdoor distance and pace. Like the sensor selection, the value
     * is read when a recording starts and never changes an in-flight session.
     */
    fun isRunningGpsEnabled(context: Context): Boolean =
        prefs(context).getBoolean(KEY_RUNNING_GPS_ENABLED, true)

    fun setRunningGpsEnabled(context: Context, enabled: Boolean) {
        prefs(context).edit { putBoolean(KEY_RUNNING_GPS_ENABLED, enabled) }
    }

    /**
     * The source that feeds the single live heart-rate indicator. A missing value follows the
     * legacy workout-wide Samsung toggle, so existing users keep the source they had before this
     * setting existed and other workout settings are not rewritten by a freeform choice.
     */
    fun preferredHeartRateSource(context: Context): FreeformHeartRateSource =
        storedHeartRateSource(context) ?: legacyHeartRateSource(context)

    /**
     * Selects the source for the live indicator without changing which sources are recorded.
     * Enablement stays independent so choosing a display source can never add or drop a collector.
     */
    fun setHeartRateSource(context: Context, source: FreeformHeartRateSource) {
        prefs(context).edit { putString(KEY_HEART_RATE_SOURCE, source.name) }
    }

    /** True when the user made an explicit source choice instead of inheriting the legacy default. */
    internal fun hasExplicitHeartRateSource(context: Context): Boolean =
        storedHeartRateSource(context) != null

    /**
     * Every heart-rate source enabled for the next recording. The two built-in watch sources are
     * mutually exclusive; external sources may be selected independently. Before this multi-source key existed, the selection was the one
     * legacy/explicit source, so that value is returned as the backward-compatible default.
     */
    fun enabledHeartRateSources(context: Context): Set<FreeformHeartRateSource> {
        val prefs = prefs(context)
        val hasPerSourceChoice = FreeformHeartRateSource.entries.any { source ->
            prefs.contains(enabledHeartRateSourceKey(source))
        }
        if (!hasPerSourceChoice) return setOf(preferredHeartRateSource(context))
        val sources = FreeformHeartRateSource.entries
            .filterTo(linkedSetOf()) { source ->
                prefs.getBoolean(enabledHeartRateSourceKey(source), false)
            }
        if (FreeformHeartRateSource.WATCH_SENSOR in sources &&
            FreeformHeartRateSource.SAMSUNG_HEALTH in sources) {
            val preferred = preferredHeartRateSource(context)
            sources.remove(if (preferred == FreeformHeartRateSource.SAMSUNG_HEALTH)
                FreeformHeartRateSource.WATCH_SENSOR else FreeformHeartRateSource.SAMSUNG_HEALTH)
        }
        return sources
    }

    fun isHeartRateSourceEnabled(
        context: Context,
        source: FreeformHeartRateSource,
    ): Boolean = source in enabledHeartRateSources(context)

    /**
     * Persists one source toggle, excluding the alternate built-in watch source when enabled. Writing an explicit false key also
     * records that the user opted into per-source choices, so an all-disabled selection stays
     * empty instead of silently returning the legacy default.
     *
     * When the very first toggle is written, the source inherited from the legacy single-source
     * setting is materialized first. Otherwise enabling a second source would silently drop the
     * one the user already had, because the legacy value is only an implicit default.
     */
    fun setHeartRateSourceEnabled(
        context: Context,
        source: FreeformHeartRateSource,
        enabled: Boolean,
    ) {
        val prefs = prefs(context)
        val hasPerSourceChoice = FreeformHeartRateSource.entries.any { candidate ->
            prefs.contains(enabledHeartRateSourceKey(candidate))
        }
        prefs.edit {
            if (!hasPerSourceChoice) {
                putBoolean(enabledHeartRateSourceKey(preferredHeartRateSource(context)), true)
            }
            if (enabled && source == FreeformHeartRateSource.WATCH_SENSOR) {
                putBoolean(enabledHeartRateSourceKey(FreeformHeartRateSource.SAMSUNG_HEALTH), false)
            } else if (enabled && source == FreeformHeartRateSource.SAMSUNG_HEALTH) {
                putBoolean(enabledHeartRateSourceKey(FreeformHeartRateSource.WATCH_SENSOR), false)
            }
            putBoolean(enabledHeartRateSourceKey(source), enabled)
        }
    }

    /**
     * Source used for the live indicator when several are enabled. The explicit live choice wins
     * only while it is enabled; otherwise the first enabled source in display order is used. This
     * selects an indicator stream, never a recording fallback inside another source's collector.
     */
    fun liveHeartRateSource(
        context: Context,
        enabledSources: Set<FreeformHeartRateSource> = enabledHeartRateSources(context),
    ): FreeformHeartRateSource? {
        val stored = storedHeartRateSource(context)?.takeIf { it in enabledSources }
        return stored ?: FreeformHeartRateSource.entries.firstOrNull { it in enabledSources }
    }

    /**
     * Resolves the persisted preference against the sources this watch can provide.
     *
     * An explicit choice is returned even when its source is currently unavailable. The service
     * reports that source as unavailable instead of silently recording another device, which keeps
     * the session's source snapshot truthful. Only the legacy default (no stored choice) falls back
     * to another available source when its preferred hardware is missing.
     */
    fun resolveHeartRateSource(
        context: Context,
        availableSources: Set<FreeformHeartRateSource>,
    ): FreeformHeartRateSource? {
        storedHeartRateSource(context)?.let { return it }
        val legacyDefault = legacyHeartRateSource(context)
        if (legacyDefault in availableSources) return legacyDefault
        return FreeformHeartRateSource.WATCH_SENSOR.takeIf { it in availableSources }
            ?: availableSources.firstOrNull()
    }

    /** True when every core motion sensor is selected; heart rate is not required. */
    fun hasCoreSensorsEnabled(context: Context): Boolean =
        enabledSensors(context).containsAll(CORE_SENSORS)

    /**
     * Restricts [baseConfig] to the persisted selection. A sensor enabled here is still omitted
     * when the caller's base configuration (for example a reduced detail level) does not include
     * it, so this API can only narrow capture. Pass [availableSensors] to also drop hardware the
     * watch does not expose.
     */
    fun resolveSensorConfig(
        context: Context,
        baseConfig: MotionCaptureSensorConfig = MotionCaptureSensorConfig(),
        availableSensors: Set<MotionSensorType>? = null,
    ): MotionCaptureSensorConfig {
        val selected = enabledSensors(context)
        val eligible = availableSensors?.let { selected intersect it } ?: selected
        return applySelection(baseConfig, eligible)
    }

    internal fun applySelection(
        baseConfig: MotionCaptureSensorConfig,
        selectedSensors: Set<MotionSensorType>,
    ): MotionCaptureSensorConfig {
        val enabled = baseConfig.enabledSensors.filter { it in selectedSensors }
        return baseConfig.copy(
            enabledSensors = enabled,
            observedSensors = baseConfig.observedSensors?.filter { it in enabled },
        )
    }

    private fun prefs(context: Context) =
        context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    private fun key(type: MotionSensorType): String = "$KEY_PREFIX${type.name}"

    private fun enabledHeartRateSourceKey(source: FreeformHeartRateSource): String =
        "$KEY_HR_SOURCE_ENABLED_PREFIX${source.name}"

    private fun legacyHeartRateSource(context: Context): FreeformHeartRateSource =
        if (SamsungHeartRatePreferences.isSamsungHeartRateEnabled(context)) {
            FreeformHeartRateSource.SAMSUNG_HEALTH
        } else {
            FreeformHeartRateSource.WATCH_SENSOR
        }

    private fun storedHeartRateSource(context: Context): FreeformHeartRateSource? =
        prefs(context).getString(KEY_HEART_RATE_SOURCE, null)
            ?.let { raw -> FreeformHeartRateSource.entries.firstOrNull { it.name == raw } }
}

/**
 * Runtime permissions a set of freeform heart-rate sources needs. The recording service and the
 * start surfaces share this list so a source is never started after its permission was denied and
 * the permission dialog requests the union for every enabled source.
 */
object FreeformHeartRatePermissions {
    fun requiredPermissions(sources: Set<FreeformHeartRateSource>): List<String> =
        sources.flatMap(::requiredPermissionsFor).distinct()

    fun missingPermissions(
        context: Context,
        sources: Set<FreeformHeartRateSource>,
    ): List<String> = requiredPermissions(sources).filter { permission ->
        ContextCompat.checkSelfPermission(context, permission) !=
            PackageManager.PERMISSION_GRANTED
    }

    fun hasPermissions(
        context: Context,
        sources: Set<FreeformHeartRateSource>,
    ): Boolean = missingPermissions(context, sources).isEmpty()

    fun requiredPermissionsFor(source: FreeformHeartRateSource): List<String> =
        when (source) {
            FreeformHeartRateSource.WATCH_SENSOR ->
                if (Build.VERSION.SDK_INT >= 36) {
                    listOf("android.permission.health.READ_HEART_RATE")
                } else {
                    listOf(Manifest.permission.BODY_SENSORS)
                }
            FreeformHeartRateSource.SAMSUNG_HEALTH -> if (Build.VERSION.SDK_INT >= 36) {
                listOf(
                    "com.samsung.android.hardware.sensormanager.permission.READ_ADDITIONAL_HEALTH_DATA",
                    "android.permission.health.READ_HEART_RATE",
                    Manifest.permission.ACTIVITY_RECOGNITION,
                )
            } else {
                listOf(
                    Manifest.permission.BODY_SENSORS,
                    Manifest.permission.ACTIVITY_RECOGNITION,
                )
            }
            FreeformHeartRateSource.POLAR_BLE,
            FreeformHeartRateSource.WHOOP_BLE ->
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                    listOf(
                        Manifest.permission.BLUETOOTH_SCAN,
                        Manifest.permission.BLUETOOTH_CONNECT,
                    )
                } else {
                    emptyList()
                }
        }
}
