package com.gabstra.myworkoutassistant.data

import android.Manifest
import android.app.Application
import android.content.Context
import androidx.core.content.edit
import com.gabstra.myworkoutassistant.repository.SamsungHeartRatePreferences
import com.gabstra.myworkoutassistant.shared.HeartRateSource
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureDetailLevel
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSensorConfig
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], application = Application::class)
class FreeformSensorPreferencesTest {

    private val context: Context
        get() = RuntimeEnvironment.getApplication()

    @Before
    fun clearPreferences() {
        context.getSharedPreferences(FreeformSensorPreferences.PREFS_NAME, Context.MODE_PRIVATE)
            .edit { clear() }
        SamsungHeartRatePreferences.setSamsungHeartRateEnabled(context, false)
    }

    @Test
    fun `running gps is on by default and can be disabled independently`() {
        assertTrue(FreeformSensorPreferences.isRunningGpsEnabled(context))
        FreeformSensorPreferences.setRunningGpsEnabled(context, false)
        FreeformSensorPreferences.setEnabled(context, MotionSensorType.GRAVITY, false)
        assertFalse(FreeformSensorPreferences.isRunningGpsEnabled(context))
        assertFalse(MotionSensorType.GRAVITY in FreeformSensorPreferences.enabledSensors(context))
    }

    @Test
    fun `defaults preserve the existing full capture`() {
        assertEquals(
            MotionCaptureSensorConfig().enabledSensors.toSet(),
            FreeformSensorPreferences.enabledSensors(context),
        )
        assertEquals(
            MotionCaptureSensorConfig().enabledSensors,
            FreeformSensorPreferences.resolveSensorConfig(context).enabledSensors,
        )
    }

    @Test
    fun `each toggle persists independently and narrows the resolved config`() {
        FreeformSensorPreferences.setEnabled(context, MotionSensorType.GRAVITY, false)
        FreeformSensorPreferences.setHeartRateEnabled(context, false)

        assertTrue(FreeformSensorPreferences.hasCoreSensorsEnabled(context))
        assertFalse(FreeformSensorPreferences.isEnabled(context, MotionSensorType.GRAVITY))
        assertFalse(FreeformSensorPreferences.isHeartRateEnabled(context))
        assertTrue(FreeformSensorPreferences.isEnabled(context, MotionSensorType.ACCELEROMETER))
        assertTrue(FreeformSensorPreferences.isEnabled(context, MotionSensorType.GYROSCOPE))
        assertTrue(FreeformSensorPreferences.isEnabled(context, MotionSensorType.ROTATION_VECTOR))
        assertTrue(
            FreeformSensorPreferences.isEnabled(context, MotionSensorType.LINEAR_ACCELERATION)
        )

        val resolved = FreeformSensorPreferences.resolveSensorConfig(
            context = context,
            baseConfig = MotionCaptureSensorConfig(),
        )
        assertFalse(MotionSensorType.GRAVITY in resolved.enabledSensors)
        assertFalse(MotionSensorType.HEART_RATE in resolved.enabledSensors)
        assertTrue(MotionSensorType.ACCELEROMETER in resolved.enabledSensors)
    }

    @Test
    fun `disabling a core sensor reports the core requirement as unmet`() {
        FreeformSensorPreferences.setEnabled(context, MotionSensorType.ROTATION_VECTOR, false)

        assertFalse(FreeformSensorPreferences.hasCoreSensorsEnabled(context))
    }

    @Test
    fun `workout presets preserve rep inputs and pressure is never captured by default`() {
        val lightweight = setOf(
            MotionSensorType.LINEAR_ACCELERATION, MotionSensorType.GRAVITY, MotionSensorType.HEART_RATE
        )
        val core = lightweight + MotionSensorType.ACCELEROMETER + MotionSensorType.GYROSCOPE
        val full = core + MotionSensorType.ROTATION_VECTOR
        assertEquals(lightweight, MotionCaptureDetailLevel.LIGHTWEIGHT.toSensorConfig().enabledSensors.toSet())
        assertEquals(core, MotionCaptureDetailLevel.CORE.toSensorConfig().enabledSensors.toSet())
        assertEquals(full, MotionCaptureDetailLevel.FULL.toSensorConfig().enabledSensors.toSet())
        assertFalse(MotionSensorType.PRESSURE in MotionCaptureSensorConfig().enabledSensors)
        assertFalse(MotionSensorType.PRESSURE in FreeformSensorPreferences.enabledSensors(context))
    }

    @Test
    fun `selection only narrows the caller's base detail level`() {
        val core = MotionCaptureDetailLevel.CORE.toSensorConfig()

        val resolved = FreeformSensorPreferences.applySelection(
            baseConfig = core,
            selectedSensors = FreeformSensorPreferences.DEFAULT_ENABLED_SENSORS,
        )

        assertEquals(core.enabledSensors, resolved.enabledSensors)
    }

    @Test
    fun `hardware availability can remove a selected sensor`() {
        val resolved = FreeformSensorPreferences.resolveSensorConfig(
            context = context,
            baseConfig = MotionCaptureSensorConfig(),
            availableSensors = setOf(
                MotionSensorType.ACCELEROMETER,
                MotionSensorType.GYROSCOPE,
                MotionSensorType.ROTATION_VECTOR,
                MotionSensorType.HEART_RATE,
            ),
        )

        assertEquals(
            listOf(
                MotionSensorType.ACCELEROMETER,
                MotionSensorType.GYROSCOPE,
                MotionSensorType.ROTATION_VECTOR,
                MotionSensorType.HEART_RATE,
            ),
            resolved.enabledSensors,
        )
    }

    @Test
    fun `heart rate source defaults to the legacy Samsung setting`() {
        assertEquals(
            FreeformHeartRateSource.WATCH_SENSOR,
            FreeformSensorPreferences.preferredHeartRateSource(context),
        )

        SamsungHeartRatePreferences.setSamsungHeartRateEnabled(context, true)

        assertEquals(
            FreeformHeartRateSource.SAMSUNG_HEALTH,
            FreeformSensorPreferences.preferredHeartRateSource(context),
        )
    }

    @Test
    fun `explicit freeform source wins over the legacy setting`() {
        SamsungHeartRatePreferences.setSamsungHeartRateEnabled(context, true)
        FreeformSensorPreferences.setHeartRateSource(
            context,
            FreeformHeartRateSource.WATCH_SENSOR,
        )

        assertEquals(
            FreeformHeartRateSource.WATCH_SENSOR,
            FreeformSensorPreferences.preferredHeartRateSource(context),
        )

        FreeformSensorPreferences.setHeartRateSource(
            context,
            FreeformHeartRateSource.SAMSUNG_HEALTH,
        )
        SamsungHeartRatePreferences.setSamsungHeartRateEnabled(context, false)

        assertEquals(
            FreeformHeartRateSource.SAMSUNG_HEALTH,
            FreeformSensorPreferences.preferredHeartRateSource(context),
        )
    }

    @Test
    fun `explicit source is kept even when it is unavailable`() {
        FreeformSensorPreferences.setHeartRateSource(
            context,
            FreeformHeartRateSource.SAMSUNG_HEALTH,
        )

        // An explicit choice is never silently replaced by another recording source.
        assertEquals(
            FreeformHeartRateSource.SAMSUNG_HEALTH,
            FreeformSensorPreferences.resolveHeartRateSource(
                context,
                setOf(FreeformHeartRateSource.WATCH_SENSOR),
            ),
        )

        FreeformSensorPreferences.setHeartRateSource(
            context,
            FreeformHeartRateSource.POLAR_BLE,
        )
        assertEquals(
            FreeformHeartRateSource.POLAR_BLE,
            FreeformSensorPreferences.resolveHeartRateSource(
                context,
                setOf(
                    FreeformHeartRateSource.WATCH_SENSOR,
                    FreeformHeartRateSource.SAMSUNG_HEALTH,
                ),
            ),
        )
        assertEquals(
            FreeformHeartRateSource.POLAR_BLE,
            FreeformSensorPreferences.resolveHeartRateSource(context, emptySet()),
        )
    }

    @Test
    fun `legacy default falls back only to an available source`() {
        SamsungHeartRatePreferences.setSamsungHeartRateEnabled(context, true)

        assertEquals(
            FreeformHeartRateSource.SAMSUNG_HEALTH,
            FreeformSensorPreferences.resolveHeartRateSource(
                context,
                setOf(
                    FreeformHeartRateSource.WATCH_SENSOR,
                    FreeformHeartRateSource.SAMSUNG_HEALTH,
                ),
            ),
        )
        assertEquals(
            FreeformHeartRateSource.WATCH_SENSOR,
            FreeformSensorPreferences.resolveHeartRateSource(
                context,
                setOf(FreeformHeartRateSource.WATCH_SENSOR),
            ),
        )
        assertNull(FreeformSensorPreferences.resolveHeartRateSource(context, emptySet()))
    }

    @Test
    fun `external sources map to the shared controller source`() {
        assertEquals(
            HeartRateSource.POLAR_BLE,
            FreeformHeartRateSource.POLAR_BLE.toHeartRateSource(),
        )
        assertEquals(
            HeartRateSource.WHOOP_BLE,
            FreeformHeartRateSource.WHOOP_BLE.toHeartRateSource(),
        )
        assertTrue(FreeformHeartRateSource.POLAR_BLE.isExternalDevice)
        assertTrue(FreeformHeartRateSource.WHOOP_BLE.isExternalDevice)
        assertFalse(FreeformHeartRateSource.WATCH_SENSOR.isExternalDevice)
    }

    @Test
    fun `explicit external preference persists independently of availability`() {
        FreeformSensorPreferences.setHeartRateSource(
            context,
            FreeformHeartRateSource.WHOOP_BLE,
        )

        assertEquals(
            FreeformHeartRateSource.WHOOP_BLE,
            FreeformSensorPreferences.preferredHeartRateSource(context),
        )
        assertTrue(FreeformSensorPreferences.hasExplicitHeartRateSource(context))
    }

    @Test
    fun `external heart-rate sources remain independent from built-in sources`() {
        FreeformSensorPreferences.setHeartRateSourceEnabled(
            context,
            FreeformHeartRateSource.WATCH_SENSOR,
            true,
        )
        FreeformSensorPreferences.setHeartRateSourceEnabled(
            context,
            FreeformHeartRateSource.SAMSUNG_HEALTH,
            true,
        )
        FreeformSensorPreferences.setHeartRateSourceEnabled(
            context,
            FreeformHeartRateSource.POLAR_BLE,
            true,
        )

        assertEquals(
            setOf(
                FreeformHeartRateSource.WATCH_SENSOR,
                FreeformHeartRateSource.SAMSUNG_HEALTH,
                FreeformHeartRateSource.POLAR_BLE,
            ),
            FreeformSensorPreferences.enabledHeartRateSources(context),
        )

        // Disabling one source never disables the others.
        FreeformSensorPreferences.setHeartRateSourceEnabled(
            context,
            FreeformHeartRateSource.SAMSUNG_HEALTH,
            false,
        )
        assertEquals(
            setOf(
                FreeformHeartRateSource.WATCH_SENSOR,
                FreeformHeartRateSource.POLAR_BLE,
            ),
            FreeformSensorPreferences.enabledHeartRateSources(context),
        )
        assertFalse(
            FreeformSensorPreferences.isHeartRateSourceEnabled(
                context,
                FreeformHeartRateSource.SAMSUNG_HEALTH,
            )
        )
    }

    @Test
    fun `an explicitly empty selection stays empty instead of inheriting the legacy default`() {
        FreeformSensorPreferences.setHeartRateSourceEnabled(
            context,
            FreeformHeartRateSource.WATCH_SENSOR,
            false,
        )

        assertTrue(FreeformSensorPreferences.enabledHeartRateSources(context).isEmpty())
        assertNull(FreeformSensorPreferences.liveHeartRateSource(context))
    }

    @Test
    fun `legacy setting seeds the first multi-source read`() {
        SamsungHeartRatePreferences.setSamsungHeartRateEnabled(context, true)

        assertEquals(
            setOf(FreeformHeartRateSource.SAMSUNG_HEALTH),
            FreeformSensorPreferences.enabledHeartRateSources(context),
        )

        // The first explicit toggle materializes the inherited source instead of replacing it.
        FreeformSensorPreferences.setHeartRateSourceEnabled(
            context,
            FreeformHeartRateSource.WATCH_SENSOR,
            true,
        )
        assertEquals(
            setOf(
                FreeformHeartRateSource.WATCH_SENSOR,
                FreeformHeartRateSource.SAMSUNG_HEALTH,
            ),
            FreeformSensorPreferences.enabledHeartRateSources(context),
        )

        // Once per-source keys exist, the legacy toggle no longer influences the selection.
        SamsungHeartRatePreferences.setSamsungHeartRateEnabled(context, false)
        assertEquals(
            setOf(
                FreeformHeartRateSource.WATCH_SENSOR,
                FreeformHeartRateSource.SAMSUNG_HEALTH,
            ),
            FreeformSensorPreferences.enabledHeartRateSources(context),
        )
    }

    @Test
    fun `legacy explicit source survives migration to independent source switches`() {
        FreeformSensorPreferences.setHeartRateSource(context, FreeformHeartRateSource.WHOOP_BLE)

        assertEquals(
            setOf(FreeformHeartRateSource.WHOOP_BLE),
            FreeformSensorPreferences.enabledHeartRateSources(context),
        )

        FreeformSensorPreferences.setHeartRateSourceEnabled(
            context, FreeformHeartRateSource.WATCH_SENSOR, true,
        )
        assertEquals(
            setOf(FreeformHeartRateSource.WHOOP_BLE, FreeformHeartRateSource.WATCH_SENSOR),
            FreeformSensorPreferences.enabledHeartRateSources(context),
        )
    }

    @Test
    fun `live source follows the explicit choice while it is enabled`() {
        FreeformSensorPreferences.setHeartRateSourceEnabled(
            context,
            FreeformHeartRateSource.WATCH_SENSOR,
            true,
        )
        FreeformSensorPreferences.setHeartRateSourceEnabled(
            context,
            FreeformHeartRateSource.WHOOP_BLE,
            true,
        )
        FreeformSensorPreferences.setHeartRateSource(
            context,
            FreeformHeartRateSource.WHOOP_BLE,
        )

        assertEquals(
            FreeformHeartRateSource.WHOOP_BLE,
            FreeformSensorPreferences.liveHeartRateSource(context),
        )

        FreeformSensorPreferences.setHeartRateSourceEnabled(
            context,
            FreeformHeartRateSource.WHOOP_BLE,
            false,
        )
        assertEquals(
            FreeformHeartRateSource.WATCH_SENSOR,
            FreeformSensorPreferences.liveHeartRateSource(context),
        )
    }

    @Test
    fun `permission union covers every enabled source and de-duplicates`() {
        val permissions = FreeformHeartRatePermissions.requiredPermissions(
            context,
            setOf(
                FreeformHeartRateSource.WATCH_SENSOR,
                FreeformHeartRateSource.SAMSUNG_HEALTH,
                FreeformHeartRateSource.POLAR_BLE,
                FreeformHeartRateSource.WHOOP_BLE,
            )
        )

        assertEquals(permissions.size, permissions.distinct().size)
        assertTrue(
            permissions.containsAll(
                FreeformHeartRatePermissions.requiredPermissions(
                    context,
                    setOf(FreeformHeartRateSource.POLAR_BLE)
                )
            )
        )
        assertTrue(
            permissions.containsAll(
                FreeformHeartRatePermissions.requiredPermissions(
                    context,
                    setOf(FreeformHeartRateSource.SAMSUNG_HEALTH)
                )
            )
        )
    }
    @Test
    @Config(sdk = [36])
    fun `android 16 watch requests the permission Samsung enforces for a target 35 app`() {
        val permissions = FreeformHeartRatePermissions.requiredPermissions(
            context,
            setOf(FreeformHeartRateSource.SAMSUNG_HEALTH),
        )

        assertEquals(
            listOf(Manifest.permission.BODY_SENSORS, Manifest.permission.ACTIVITY_RECOGNITION),
            permissions,
        )
    }

    @Test
    fun `watch sensor and Samsung Health stay enabled together and can be turned off alone`() {
        val watch = FreeformHeartRateSource.WATCH_SENSOR
        val samsung = FreeformHeartRateSource.SAMSUNG_HEALTH
        FreeformSensorPreferences.setHeartRateSourceEnabled(context, samsung, true)
        FreeformSensorPreferences.setHeartRateSourceEnabled(context, watch, true)
        assertEquals(setOf(watch, samsung), FreeformSensorPreferences.enabledHeartRateSources(context))

        FreeformSensorPreferences.setHeartRateSourceEnabled(context, samsung, false)
        assertEquals(setOf(watch), FreeformSensorPreferences.enabledHeartRateSources(context))
    }

}
