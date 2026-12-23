package com.gabstra.myworkoutassistant.data

import android.Manifest
import android.app.Application
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], application = Application::class)
class StartupPermissionsTest {

    private val context = RuntimeEnvironment.getApplication()

    @Test
    fun `startup asks for every feature permission and notifications only until first prompted`() {
        val first = missingStartupPermissions(context, notificationsPromptedBefore = false)
        val later = missingStartupPermissions(context, notificationsPromptedBefore = true)

        assertTrue(Manifest.permission.BODY_SENSORS in first)
        assertTrue(Manifest.permission.ACTIVITY_RECOGNITION in first)
        assertTrue(Manifest.permission.ACCESS_FINE_LOCATION in first)
        assertTrue(Manifest.permission.BLUETOOTH_CONNECT in first)
        assertTrue(Manifest.permission.POST_NOTIFICATIONS in first)
        assertTrue(Manifest.permission.BODY_SENSORS in later)
        assertFalse(Manifest.permission.POST_NOTIFICATIONS in later)
    }
}
