package com.gabstra.myworkoutassistant.notifications

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import androidx.core.content.ContextCompat
import androidx.core.content.edit

/**
 * Gate for the one-time first-launch POST_NOTIFICATIONS request.
 *
 * Background phone-sync notifications only reach the user when POST_NOTIFICATIONS is granted:
 * it is a runtime permission since Android 13 and the Wear app's minSdk (34) is always above
 * that, so a denial silently drops every sync notification. MainActivity asks once per install
 * and remembers the ask, so a denial is never re-prompted and the app and syncs keep working
 * without notifications.
 */
internal object FirstLaunchNotificationPermission {
    private const val PREFS_NAME = "wear_notification_prompt_prefs"
    private const val KEY_FIRST_LAUNCH_PROMPTED = "first_launch_prompted"

    fun isGranted(context: Context): Boolean =
        ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) ==
            PackageManager.PERMISSION_GRANTED

    fun hasPromptedBefore(context: Context): Boolean =
        context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            .getBoolean(KEY_FIRST_LAUNCH_PROMPTED, false)

    fun shouldPrompt(granted: Boolean, hasPromptedBefore: Boolean): Boolean =
        !granted && !hasPromptedBefore

    fun markPrompted(context: Context) {
        context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE).edit {
            putBoolean(KEY_FIRST_LAUNCH_PROMPTED, true)
        }
    }
}
