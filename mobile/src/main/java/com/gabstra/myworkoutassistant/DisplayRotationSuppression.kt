package com.gabstra.myworkoutassistant

import android.content.Context
import android.provider.Settings

/**
 * Keeps the display rotation suppressed for as long as any app activity is in the foreground;
 * the launcher and other apps keep the user's normal auto-rotate behavior.
 *
 * Requires the WRITE_SETTINGS appop (special access "Modify system settings"); without it this
 * is a no-op. A hard kill mid-suppression skips the restore, leaving the toggle off until
 * re-enabled in system settings.
 */
object DisplayRotationSuppression {
    private var savedRotation: Int? = null
    private var holders = 0

    @Synchronized
    fun acquire(context: Context) {
        holders++
        suppressIfPossible(context)
    }

    @Synchronized
    fun release(context: Context) {
        if (holders > 0) holders--
        if (holders > 0 || savedRotation == null) return
        try {
            Settings.System.putInt(
                context.contentResolver,
                Settings.System.ACCELEROMETER_ROTATION,
                savedRotation!!
            )
        } catch (_: SecurityException) {
        }
        savedRotation = null
    }

    private fun suppressIfPossible(context: Context) {
        if (savedRotation != null || !Settings.System.canWrite(context)) return
        try {
            val cr = context.contentResolver
            savedRotation = Settings.System.getInt(cr, Settings.System.ACCELEROMETER_ROTATION, 0)
            Settings.System.putInt(cr, Settings.System.ACCELEROMETER_ROTATION, 0)
        } catch (_: SecurityException) {
            savedRotation = null
        }
    }
}
