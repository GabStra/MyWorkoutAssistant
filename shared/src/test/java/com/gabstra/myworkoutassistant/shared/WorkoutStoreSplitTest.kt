package com.gabstra.myworkoutassistant.shared

import android.content.Context
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSampleRate
import androidx.test.core.app.ApplicationProvider
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.io.File
import java.util.UUID

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [30])
class WorkoutStoreSplitTest {

    private lateinit var context: Context
    private lateinit var profileDirectory: File
    private lateinit var repository: WorkoutStoreRepository

    @Before
    fun setUp() {
        context = ApplicationProvider.getApplicationContext()
        profileDirectory = File(context.filesDir, "profiles/alice")
        repository = WorkoutStoreRepository(profileDirectory, context.filesDir)
    }

    @Test
    fun weeklySelectionsStayPersonalAndClearingDoesNotReviveLegacyRules() {
        val other = WorkoutStoreRepository(File(context.filesDir, "profiles/bob"), context.filesDir)
        val week = java.time.LocalDate.of(2026, 12, 14)
        val legacy = listOf(WeeklyProgressOverride(week, listOf(UUID.randomUUID())))
        val personal = listOf(WeeklyProgressOverride(week, emptyList()))
        repository.saveWorkoutStore(baseStore().copy(weeklyProgressOverrides = legacy))
        assertEquals(legacy, other.getWorkoutStore().effectiveWeeklyProgressOverrides)
        repository.saveWorkoutStore(repository.getWorkoutStore().copy(profileWeeklyProgressOverrides = personal))
        assertEquals(personal, repository.getWorkoutStore().effectiveWeeklyProgressOverrides)
        assertEquals(legacy, other.getWorkoutStore().effectiveWeeklyProgressOverrides)
        other.saveWorkoutStore(other.getWorkoutStore().copy(profileWeeklyProgressOverrides = emptyList()))
        assertTrue(other.getWorkoutStore().effectiveWeeklyProgressOverrides.isEmpty())
        assertEquals(personal, repository.getWorkoutStore().effectiveWeeklyProgressOverrides)
    }

    @Test
    fun cyclingPowerNameIsPersonalAndSurvivesBackupAndLegacyJson() {
        val store = baseStore().copy(cyclingPowerDeviceName = "ASSIOMA DUO", cyclingPowerDisplayMode = com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerDisplayMode.EXERCISE_AVERAGE)
        repository.saveWorkoutStore(store)
        assertNull(fromJSONToWorkoutStore(File(context.filesDir, "workout_store.json").readText()).cyclingPowerDeviceName)
        assertEquals("ASSIOMA DUO", repository.getWorkoutStore().cyclingPowerDeviceName)
        assertEquals(store.cyclingPowerDisplayMode, repository.getWorkoutStore().cyclingPowerDisplayMode)
        val backup = AppBackup(repository.getWorkoutStore(), emptyList(), emptyList(), emptyList(), emptyList(), emptyList(), emptyList(), ProfileId = "alice")
        assertEquals("ASSIOMA DUO", fromJSONtoAppBackup(fromAppBackupToJSON(backup)).WorkoutStore.cyclingPowerDeviceName)
        assertEquals(store.cyclingPowerDisplayMode, fromJSONtoAppBackup(fromAppBackupToJSON(backup)).WorkoutStore.cyclingPowerDisplayMode)
        assertNotEquals(
            com.gabstra.myworkoutassistant.shared.sync.PhoneToWearSyncPayloadIdentity.storeHash(baseStore()),
            com.gabstra.myworkoutassistant.shared.sync.PhoneToWearSyncPayloadIdentity.storeHash(store),
        )
        assertNull(fromJSONToWorkoutStore("""{"birthDateYear":1990,"weightKg":80,"progressionPercentageAmount":0}""").cyclingPowerDeviceName)
        assertEquals("", fromJSONToWorkoutStore(fromWorkoutStoreToJSON(store.copy(cyclingPowerDeviceName = ""))).cyclingPowerDeviceName)
    }

    @Test
    fun motionRateIsProfileScopedAndSurvivesBackup() {
        val alice = WorkoutStoreRepository(File(context.filesDir, "profiles/alice"), context.filesDir)
        val bob = WorkoutStoreRepository(File(context.filesDir, "profiles/bob"), context.filesDir)
        alice.saveWorkoutStore(baseStore().copy(motionCaptureSampleRate = MotionCaptureSampleRate.HZ_25))
        bob.saveWorkoutStore(baseStore())

        assertEquals(MotionCaptureSampleRate.HZ_25, alice.getWorkoutStore().motionCaptureSampleRate)
        assertEquals(MotionCaptureSampleRate.HZ_50, bob.getWorkoutStore().motionCaptureSampleRate)
        assertEquals(MotionCaptureSampleRate.HZ_50, fromJSONToWorkoutStore(File(context.filesDir, "workout_store.json").readText()).motionCaptureSampleRate)
        val backup = AppBackup(alice.getWorkoutStore(), emptyList(), emptyList(), emptyList(), emptyList(), emptyList(), emptyList(), ProfileId = "alice")
        assertEquals(MotionCaptureSampleRate.HZ_25, fromJSONtoAppBackup(fromAppBackupToJSON(backup)).WorkoutStore.motionCaptureSampleRate)
        assertEquals(MotionCaptureSampleRate.HZ_50, fromJSONToWorkoutStore("""{"birthDateYear":1990,"weightKg":80,"progressionPercentageAmount":0}""").motionCaptureSampleRate)
    }

    @Test
    fun sharedContentAndPersonalSettingsArePersistedToSeparateFiles() {
        val plan = WorkoutPlan(id = UUID.randomUUID(), name = "Push", workoutIds = emptyList(), order = 0)
        val visibleWorkoutIds = listOf(UUID.randomUUID())
        repository.saveWorkoutStore(
            WorkoutStore(
                workouts = emptyList(),
                equipments = emptyList(),
                accessoryEquipments = emptyList(),
                workoutPlans = listOf(plan),
                birthDateYear = 1990,
                weightKg = 82.5,
                progressionPercentageAmount = 2.0,
                visibleWorkoutIds = visibleWorkoutIds,
            )
        )

        val shared = fromJSONToWorkoutStore(File(context.filesDir, "workout_store.json").readText())
        assertEquals(listOf(plan), shared.workoutPlans)
        assertEquals(0L, shared.birthDateYear.toLong())
        assertEquals(0.0, shared.weightKg, 0.0)
        assertNull(shared.visibleWorkoutIds)

        val personal = fromJSONToWorkoutStore(File(profileDirectory, "workout_store.json").readText())
        assertTrue(personal.workoutPlans.isEmpty())
        assertEquals(1990, personal.birthDateYear)
        assertEquals(82.5, personal.weightKg, 0.0)
        assertEquals(visibleWorkoutIds, personal.visibleWorkoutIds)

        val merged = repository.getWorkoutStore()
        assertEquals(listOf(plan), merged.workoutPlans)
        assertEquals(1990, merged.birthDateYear)
        assertEquals(82.5, merged.weightKg, 0.0)
        assertEquals(visibleWorkoutIds, merged.visibleWorkoutIds)
    }

    @Test
    fun oneProfileDoesNotSeeAnotherProfilesMetrics() {
        val alice = WorkoutStoreRepository(File(context.filesDir, "profiles/alice"), context.filesDir)
        val bob = WorkoutStoreRepository(File(context.filesDir, "profiles/bob"), context.filesDir)

        alice.saveWorkoutStore(baseStore().copy(weightKg = 60.0, birthDateYear = 1995))
        bob.saveWorkoutStore(baseStore().copy(weightKg = 82.5, birthDateYear = 1990))

        assertEquals(60.0, alice.getWorkoutStore().weightKg, 0.0)
        assertEquals(82.5, bob.getWorkoutStore().weightKg, 0.0)
        assertEquals(1995, alice.getWorkoutStore().birthDateYear)
        assertEquals(1990, bob.getWorkoutStore().birthDateYear)
    }

    private fun baseStore() = WorkoutStore(
        workouts = emptyList(),
        equipments = emptyList(),
        accessoryEquipments = emptyList(),
        workoutPlans = emptyList(),
        birthDateYear = 0,
        weightKg = 0.0,
        progressionPercentageAmount = 0.0,
    )

    @Test
    fun appBackupKeepsItsProfileIdAcrossJson() {
        val backup = AppBackup(
            baseStore(),
            emptyList(),
            emptyList(),
            emptyList(),
            emptyList(),
            emptyList(),
            emptyList(),
            ProfileId = "bob",
            ProfileName = "Bob",
        )

        val roundTripped = fromJSONtoAppBackup(fromAppBackupToJSON(backup))

        assertEquals("bob", roundTripped.ProfileId)
        // The name is what makes the backup restorable after a reinstall.
        assertEquals("Bob", roundTripped.ProfileName)
    }

    @Test
    fun backupWithoutAProfileIdStaysCompatible() {
        val legacyJson = fromAppBackupToJSON(
            AppBackup(
                baseStore(),
                emptyList(),
                emptyList(),
                emptyList(),
                emptyList(),
                emptyList(),
                emptyList(),
            )
        )

        assertEquals(null, fromJSONtoAppBackup(legacyJson).ProfileId)
    }

    @Test
    fun whichPlansTheWatchOffersIsPerProfileAndNeverShared() {
        val alice = WorkoutStoreRepository(File(context.filesDir, "profiles/alice"), context.filesDir)
        val bob = WorkoutStoreRepository(File(context.filesDir, "profiles/bob"), context.filesDir)
        val planId = UUID.randomUUID()

        alice.saveWorkoutStore(baseStore().copy(visibleWorkoutPlanIds = listOf(planId)))
        bob.saveWorkoutStore(baseStore())

        assertEquals(listOf(planId), alice.getWorkoutStore().visibleWorkoutPlanIds)
        assertNull(bob.getWorkoutStore().visibleWorkoutPlanIds)

        // The shared file must not carry one profile's selection.
        val shared = fromJSONToWorkoutStore(File(context.filesDir, "workout_store.json").readText())
        assertNull(shared.visibleWorkoutPlanIds)
    }

    @Test
    fun whichWorkoutsTheWatchOffersIsPerProfileAndNeverShared() {
        val alice = WorkoutStoreRepository(File(context.filesDir, "profiles/alice"), context.filesDir)
        val bob = WorkoutStoreRepository(File(context.filesDir, "profiles/bob"), context.filesDir)
        val workoutIds = listOf(UUID.randomUUID(), UUID.randomUUID())

        alice.saveWorkoutStore(baseStore().copy(visibleWorkoutIds = workoutIds))
        bob.saveWorkoutStore(baseStore().copy(visibleWorkoutIds = emptyList()))

        assertEquals(workoutIds, alice.getWorkoutStore().visibleWorkoutIds)
        // An empty selection means none and must survive storage instead of becoming the default.
        assertEquals(emptyList<UUID>(), bob.getWorkoutStore().visibleWorkoutIds)

        val shared = fromJSONToWorkoutStore(File(context.filesDir, "workout_store.json").readText())
        assertNull(shared.visibleWorkoutIds)
    }

    @Test
    fun fullBackupCarriesEveryProfileThroughJson() {
        val visibleWorkoutIds = listOf(UUID.randomUUID())
        val personalStore = baseStore().copy(
            weightKg = 70.0,
            birthDateYear = 1990,
            visibleWorkoutIds = visibleWorkoutIds,
        )
        val fullBackup = FullBackup(
            createdAtEpochMs = 1L,
            sharedStore = baseStore(),
            activeProfileId = "p1",
            profiles = listOf(
                ProfileBackup(
                    profileId = "p1",
                    profileName = "Alice",
                    backup = AppBackup(
                        personalStore,
                        emptyList(),
                        emptyList(),
                        emptyList(),
                        emptyList(),
                        emptyList(),
                        emptyList(),
                        ProfileId = "p1",
                        ProfileName = "Alice",
                    ),
                ),
            ),
            settings = FullBackupSettings(mobileLlmEnabled = true, healthConnectProfileId = "p1"),
            motionCaptureFiles = listOf(
                MotionCaptureFileBackup("motion_capture/sessions/a/events.csv", "H4sIAAAA"),
            ),
        )

        val roundTripped = fromJSONToFullBackup(fromFullBackupToJSON(fullBackup))

        assertEquals("p1", roundTripped.activeProfileId)
        assertEquals(1, roundTripped.profiles.size)
        assertEquals("Alice", roundTripped.profiles[0].profileName)
        // The nested AppBackup must survive the envelope, not just the top-level fields.
        assertEquals(70.0, roundTripped.profiles[0].backup.WorkoutStore.weightKg, 0.0)
        assertEquals(visibleWorkoutIds, roundTripped.profiles[0].backup.WorkoutStore.visibleWorkoutIds)
        assertEquals("p1", roundTripped.profiles[0].backup.ProfileId)
        assertEquals("p1", roundTripped.settings?.healthConnectProfileId)
        assertEquals(1, roundTripped.motionCaptureFiles.size)
        assertEquals(
            "motion_capture/sessions/a/events.csv",
            roundTripped.motionCaptureFiles[0].relativePath,
        )
    }
}
