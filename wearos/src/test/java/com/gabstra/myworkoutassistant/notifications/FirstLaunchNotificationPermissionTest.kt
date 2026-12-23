package com.gabstra.myworkoutassistant.notifications

import org.robolectric.annotation.Config
import android.app.Application
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment

/**
 * Covers the one-shot rule behind the first-launch POST_NOTIFICATIONS prompt: ask only while
 * the permission is missing and no ask was recorded, and persist the ask so a denial is never
 * repeated on later launches.
 */
@RunWith(RobolectricTestRunner::class)
@Config(application = Application::class)
class FirstLaunchNotificationPermissionTest {

    private val application = RuntimeEnvironment.getApplication()

    @Test
    fun shouldPrompt_whenPermissionMissingAndNeverAskedBefore() {
        assertTrue(FirstLaunchNotificationPermission.shouldPrompt(granted = false, hasPromptedBefore = false))
    }

    @Test
    fun shouldNotPrompt_whenPermissionAlreadyGranted() {
        assertFalse(FirstLaunchNotificationPermission.shouldPrompt(granted = true, hasPromptedBefore = false))
    }

    @Test
    fun shouldNotPrompt_againAfterDenial() {
        assertFalse(FirstLaunchNotificationPermission.shouldPrompt(granted = false, hasPromptedBefore = true))
    }

    @Test
    fun markPrompted_persistsTheAskOncePerInstall() {
        assertFalse(FirstLaunchNotificationPermission.hasPromptedBefore(application))

        FirstLaunchNotificationPermission.markPrompted(application)

        assertTrue(FirstLaunchNotificationPermission.hasPromptedBefore(application))
    }

}
