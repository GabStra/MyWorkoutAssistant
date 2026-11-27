package com.gabstra.myworkoutassistant.data

import android.content.Context
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(manifest = Config.NONE, sdk = [35], application = android.app.Application::class)
class WearProfileSwitchingTest {

    private lateinit var context: Context

    @Before
    fun setUp() {
        context = RuntimeEnvironment.getApplication()
        context.getSharedPreferences(
            WearProfileSwitching.WORKOUT_STATE_PREFERENCES,
            Context.MODE_PRIVATE,
        ).edit().clear().commit()
        // Local-choice/remote-selection flags live here; a test must never inherit another one's.
        context.getSharedPreferences("profile_sync", Context.MODE_PRIVATE)
            .edit().clear().commit()
    }

    @Test
    fun switchingProfilePersistsLocalChoice() = runBlocking {
        Profiles.index(context)
        val target = Profiles.create(context, "Alice")

        val result = WearProfileSwitching.switchProfile(context, target.id)

        assertEquals(ProfileSwitchResult.SWITCHED, result)
        assertEquals(target.id, Profiles.activeProfileId(context))
        assertTrue(Profiles.hasLocalProfileChoice(context))
    }

    @Test
    fun switchingIsRefusedWhileAWorkoutIsInProgress() = runBlocking {
        Profiles.index(context)
        val originalProfileId = Profiles.activeProfileId(context)
        val target = Profiles.create(context, "Alice")
        context.getSharedPreferences(
            WearProfileSwitching.WORKOUT_STATE_PREFERENCES,
            Context.MODE_PRIVATE,
        ).edit()
            .putBoolean(WearProfileSwitching.WORKOUT_IN_PROGRESS_KEY, true)
            .commit()

        val result = WearProfileSwitching.switchProfile(context, target.id)

        assertEquals(ProfileSwitchResult.ACTIVE_WORKOUT_IN_PROGRESS, result)
        assertEquals(originalProfileId, Profiles.activeProfileId(context))
        assertFalse(Profiles.hasLocalProfileChoice(context))
    }

    @Test
    fun switchingIsRefusedWhileAFreeformRecordingIsActive() = runBlocking {
        Profiles.index(context)
        val originalProfileId = Profiles.activeProfileId(context)
        val target = Profiles.create(context, "Alice")

        val result = WearProfileSwitching.switchProfile(
            context = context,
            profileId = target.id,
            isFreeformRecordingActive = { true },
        )

        assertEquals(ProfileSwitchResult.ACTIVE_FREEFORM_RECORDING, result)
        assertEquals(originalProfileId, Profiles.activeProfileId(context))
        assertFalse(Profiles.hasLocalProfileChoice(context))
    }

    @Test
    fun switchingProceedsWhenFreeformRecordingIsInactive() = runBlocking {
        Profiles.index(context)
        val target = Profiles.create(context, "Alice")

        val result = WearProfileSwitching.switchProfile(
            context = context,
            profileId = target.id,
            isFreeformRecordingActive = { false },
        )

        assertEquals(ProfileSwitchResult.SWITCHED, result)
        assertEquals(target.id, Profiles.activeProfileId(context))
        assertTrue(Profiles.hasLocalProfileChoice(context))
    }

    @Test
    fun switchingToUnknownProfileDoesNotChangeSelection() = runBlocking {
        Profiles.index(context)
        val originalProfileId = Profiles.activeProfileId(context)

        val result = WearProfileSwitching.switchProfile(context, "missing-profile")

        assertEquals(ProfileSwitchResult.UNKNOWN_PROFILE, result)
        assertEquals(originalProfileId, Profiles.activeProfileId(context))
    }

    @Test
    fun reloadRequiresAProfileChangeAndNoActiveSession() {
        assertTrue(shouldReloadProfileScopedData("profile-a", "profile-b", false))
        assertFalse(shouldReloadProfileScopedData("profile-a", "profile-a", false))
        assertFalse(shouldReloadProfileScopedData("profile-a", "profile-b", true))
    }
}
