package com.gabstra.myworkoutassistant.notifications

import org.robolectric.annotation.Config
import android.app.Application
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment

/** A refusal is what stops the notification prompt, so it has to survive later launches. */
@RunWith(RobolectricTestRunner::class)
@Config(application = Application::class)
class FirstLaunchNotificationPermissionTest {

    private val application = RuntimeEnvironment.getApplication()

    @Test
    fun markDenied_persistsTheRefusal() {
        assertFalse(FirstLaunchNotificationPermission.hasBeenDenied(application))

        FirstLaunchNotificationPermission.markDenied(application)

        assertTrue(FirstLaunchNotificationPermission.hasBeenDenied(application))
    }
}
