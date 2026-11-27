package com.gabstra.myworkoutassistant.services

import android.content.Context
import android.provider.Settings

/**
 * Best-effort rotation suppressant for as long as ANY app activity is in the foreground.
 * Reference-counted because two activities can overlap during transitions (e.g. the workout
 * alarm over MainActivity) and neither may drop the hold while the other is still visible;
 * the launcher and other apps keep the user's normal behavior.
 *
 * LIMIT (verified on both test watches, SM-R860 + SM-L310): Samsung One UI Watch ignores
 * ACCELEROMETER_ROTATION and every app orientation request (ignoreOrientationRequest=true) and
 * computes rotation from the wrist sensor. There the only honored switch is the display
 * override `wm fixed-to-user-rotation enabled` (SET_ORIENTATION, shell-only), applied by
 * scripts/apply_wear_rotation_lock.ps1. This object remains for Wear builds that do honor the
 * toggle. Requires the WRITE_SETTINGS appop; without it it is a no-op. A hard kill
 * mid-suppression skips the restore, leaving the toggle off until re-enabled.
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

    /** Re-apply after the grant lands while a hold is already active (called on resume). */
    @Synchronized
    fun refresh(context: Context) {
        if (holders > 0) suppressIfPossible(context)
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
