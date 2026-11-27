package com.gabstra.myworkoutassistant.data

import android.content.Context
import com.gabstra.myworkoutassistant.services.FreeformRecordingService
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** Why a profile switch was accepted or rejected. */
enum class ProfileSwitchResult {
    SWITCHED,
    ACTIVE_WORKOUT_IN_PROGRESS,
    ACTIVE_FREEFORM_RECORDING,
    UNKNOWN_PROFILE,
}

/**
 * Owns the watch-side profile switch.
 *
 * The persisted active profile is the source of truth. The ViewModel observes the profile index
 * so a change reloads the profile-scoped store/database even when the Activity recreation is
 * delayed (for example while the best-effort phone binding publish is slow).
 *
 * A switch is refused while a workout or freeform recording is running: everything loaded in
 * memory belongs to the previous profile and must not be rebound underneath an active session.
 * Freeform recordings outlive the Activity, so the persisted workout flag alone is not enough.
 */
object WearProfileSwitching {
    const val WORKOUT_STATE_PREFERENCES = "workout_state"
    const val WORKOUT_IN_PROGRESS_KEY = "isWorkoutInProgress"

    fun isWorkoutInProgress(context: Context): Boolean =
        context.applicationContext
            .getSharedPreferences(WORKOUT_STATE_PREFERENCES, Context.MODE_PRIVATE)
            .getBoolean(WORKOUT_IN_PROGRESS_KEY, false)

    /** True while the process-wide freeform service still owns an active recording session. */
    fun isFreeformRecordingActive(): Boolean = FreeformRecordingService.state.value.isActive

    /** Any session that ties loaded data to the current profile and blocks switching. */
    fun isSessionInProgress(context: Context): Boolean =
        isWorkoutInProgress(context) || isFreeformRecordingActive()

    suspend fun switchProfile(
        context: Context,
        profileId: String,
        isFreeformRecordingActive: () -> Boolean = WearProfileSwitching::isFreeformRecordingActive,
    ): ProfileSwitchResult {
        if (isWorkoutInProgress(context)) {
            return ProfileSwitchResult.ACTIVE_WORKOUT_IN_PROGRESS
        }
        if (isFreeformRecordingActive()) {
            return ProfileSwitchResult.ACTIVE_FREEFORM_RECORDING
        }
        val switched = withContext(Dispatchers.IO) {
            Profiles.setLocallyChosenProfile(context.applicationContext, profileId)
        }
        if (!switched) return ProfileSwitchResult.UNKNOWN_PROFILE
        return ProfileSwitchResult.SWITCHED
    }
}

/**
 * A reload is only valid when the profile actually changed and no session still owns the
 * previous profile's in-memory state.
 */
internal fun shouldReloadProfileScopedData(
    loadedProfileId: String?,
    nextProfileId: String,
    hasActiveSession: Boolean,
): Boolean = nextProfileId != loadedProfileId && !hasActiveSession
