package com.gabstra.myworkoutassistant.services

import android.Manifest
import android.app.Application
import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorManager
import androidx.core.content.edit
import com.gabstra.myworkoutassistant.data.FreeformSensorPreferences
import com.gabstra.myworkoutassistant.repository.SamsungHeartRatePreferences
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.shadows.ShadowSensor

/**
 * Pins the freeform start permission contract: the optional step permission is requested from
 * the normal home entry but never gates recording, because a denial only disables moving pace.
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], application = Application::class)
class FreeformStartPermissionTest {

    private val application: Application
        get() = RuntimeEnvironment.getApplication()
    private val context: Context
        get() = application

    @Before
    fun resetPreferences() {
        shadowOf(application).denyPermissions(Manifest.permission.ACTIVITY_RECOGNITION)
        context.getSharedPreferences(FreeformSensorPreferences.PREFS_NAME, Context.MODE_PRIVATE)
            .edit { clear() }
        SamsungHeartRatePreferences.setSamsungHeartRateEnabled(context, false)
    }

    private fun addStepDetector() {
        val sensorManager = context.getSystemService(Context.SENSOR_SERVICE) as SensorManager
        shadowOf(sensorManager).addSensor(ShadowSensor.newInstance(Sensor.TYPE_STEP_DETECTOR))
    }

    @Test
    fun `home start requests the optional movement permission without gating on it`() {
        addStepDetector()

        val request = FreeformRecordingService.missingFreeformStartPermissionRequest(context)
        val mandatory = FreeformRecordingService.missingFreeformStartPermissions(context)

        assertTrue(
            "the optional step permission must be requested at start",
            Manifest.permission.ACTIVITY_RECOGNITION in request,
        )
        assertFalse(
            "a denied step permission must never block the recording",
            Manifest.permission.ACTIVITY_RECOGNITION in mandatory,
        )
    }

    @Test
    fun `granting the movement permission removes it from the start request`() {
        addStepDetector()
        shadowOf(application).grantPermissions(Manifest.permission.ACTIVITY_RECOGNITION)

        val request = FreeformRecordingService.missingFreeformStartPermissionRequest(context)

        assertFalse(Manifest.permission.ACTIVITY_RECOGNITION in request)
    }

    @Test
    fun `no step sensor means the movement permission is not requested`() {
        val request = FreeformRecordingService.missingFreeformStartPermissionRequest(context)

        assertFalse(Manifest.permission.ACTIVITY_RECOGNITION in request)
    }

    @Test
    fun `gps disabled means the movement permission is not requested`() {
        addStepDetector()
        FreeformSensorPreferences.setRunningGpsEnabled(context, false)

        val request = FreeformRecordingService.missingFreeformStartPermissionRequest(context)

        assertFalse(Manifest.permission.ACTIVITY_RECOGNITION in request)
    }
}
