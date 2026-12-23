package com.gabstra.myworkoutassistant.notifications

import android.content.Context
import androidx.core.content.edit

/**
 * Remembers a refused first-launch POST_NOTIFICATIONS request.
 *
 * Background phone-sync notifications only reach the user when POST_NOTIFICATIONS is granted:
 * it is a runtime permission since Android 13 and the Wear app's minSdk (34) is always above
 * that, so a denial silently drops every sync notification. A refusal is remembered and never
 * re-prompted, while a dismissed prompt is asked again. The app and syncs keep working without
 * notifications.
 */
internal object FirstLaunchNotificationPermission {
    private const val PREFS_NAME = "wear_notification_prompt_prefs"
    private const val KEY_DENIED = "notifications_denied"

    fun hasBeenDenied(context: Context): Boolean =
        context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            .getBoolean(KEY_DENIED, false)

    fun markDenied(context: Context) {
        context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE).edit {
            putBoolean(KEY_DENIED, true)
        }
    }
}
