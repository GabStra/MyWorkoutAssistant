package com.gabstra.myworkoutassistant.sync

import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.sync.PhoneToWearContentDigest
import com.gabstra.myworkoutassistant.shared.profile.UserProfile
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files
import java.time.LocalDate
import java.util.UUID

class MobileSyncToWatchProfileFanoutTest {

    @Test
    fun `changing one personal profile leaves the other confirmed`() {
        val alice = UserProfile(id = "profile-alice", name = "Alice")
        val bob = UserProfile(id = "profile-bob", name = "Bob")
        fun backup(profile: UserProfile, weight: Double) = AppBackup(
            WorkoutStore = WorkoutStore(birthDateYear = 1990, weightKg = weight, progressionPercentageAmount = 0.0),
            WorkoutHistories = emptyList(), SetHistories = emptyList(), ExerciseInfos = emptyList(),
            WorkoutSchedules = emptyList(), WorkoutRecords = emptyList(), ExerciseSessionProgressions = emptyList(),
            ProfileId = profile.id, ProfileName = profile.name,
        )
        val confirmed = mapOf(
            alice.id to PhoneToWearContentDigest.of(backup(alice, 60.0)),
            bob.id to PhoneToWearContentDigest.of(backup(bob, 80.0)),
        )
        val current = mapOf(
            alice.id to PhoneToWearContentDigest.of(backup(alice, 61.0)),
            bob.id to PhoneToWearContentDigest.of(backup(bob, 80.0)),
        )
        val jobs = planProfileSyncJobsForTargets(
            listOf(alice, bob), listOf(WatchSyncTarget("watch", "install")),
            digestOf = { current[it.id] },
            isConfirmed = { _, profile, digest -> confirmed[profile.id] == digest },
        )
        assertEquals(listOf(alice.id), jobs.map { it.profileId })
    }

    @Test
    fun `global sync pins one ordered job per distinct profile without an active-profile fallback`() {
        val alice = UserProfile(id = "profile-alice", name = "Alice")
        val bob = UserProfile(id = "profile-bob", name = "Bob")
        val carol = UserProfile(id = "profile-carol", name = "Carol")

        val jobs = planProfileSyncJobs(listOf(alice, bob, carol, alice))

        assertEquals(listOf("profile-alice", "profile-bob", "profile-carol"), jobs.map { it.profileId })
        assertEquals(listOf("Alice", "Bob", "Carol"), jobs.map { it.profileName })
        assertEquals(listOf(false, false, true), jobs.map { it.isFinalJob })
        assertFalse(jobs.dropLast(1).any { it.isFinalJob })
        assertTrue(jobs.last().isFinalJob)
    }

    @Test
    fun `automatic plan schedules only profiles that are not confirmed on every watch`() {
        val alice = UserProfile(id = "profile-alice", name = "Alice")
        val bob = UserProfile(id = "profile-bob", name = "Bob")
        val carol = UserProfile(id = "profile-carol", name = "Carol")
        val digits = mapOf("profile-alice" to "cv-alice", "profile-bob" to "cv-bob", "profile-carol" to "cv-carol")
        val confirmed = setOf("profile-alice", "profile-carol")

        val jobs = planProfileSyncJobsForTargets(
            profiles = listOf(alice, bob, carol),
            targets = listOf(WatchSyncTarget("node-1", "install-1")),
            digestOf = { profile -> digits[profile.id] },
            isConfirmed = { _, profile, digest -> digits[profile.id] == digest && profile.id in confirmed },
        )

        assertEquals(listOf("profile-bob"), jobs.map { it.profileId })
        assertTrue(jobs.single().isFinalJob)
    }

    @Test
    fun `only the last actually scheduled transfer is final`() {
        val alice = UserProfile(id = "profile-alice", name = "Alice")
        val bob = UserProfile(id = "profile-bob", name = "Bob")
        val carol = UserProfile(id = "profile-carol", name = "Carol")
        val confirmed = setOf("profile-bob")

        val jobs = planProfileSyncJobsForTargets(
            profiles = listOf(alice, bob, carol),
            targets = listOf(WatchSyncTarget("node-1", "install-1")),
            digestOf = { profile -> "cv-${profile.id}" },
            isConfirmed = { _, profile, _ -> profile.id in confirmed },
        )

        assertEquals(listOf("profile-alice", "profile-carol"), jobs.map { it.profileId })
        assertEquals(listOf(false, true), jobs.map { it.isFinalJob })
    }

    @Test
    fun `unknown receiver sends every profile`() {
        val alice = UserProfile(id = "profile-alice", name = "Alice")
        val bob = UserProfile(id = "profile-bob", name = "Bob")

        val jobs = planProfileSyncJobsForTargets(
            profiles = listOf(alice, bob),
            targets = null,
            digestOf = { "cv-digest" },
            isConfirmed = { _, _, _ -> true },
        )

        assertEquals(listOf("profile-alice", "profile-bob"), jobs.map { it.profileId })
        assertEquals(listOf(false, true), jobs.map { it.isFinalJob })
    }

    @Test
    fun `reinstalled watch with a new install id resends even when the old install confirmed`() {
        val alice = UserProfile(id = "profile-alice", name = "Alice")
        val bob = UserProfile(id = "profile-bob", name = "Bob")
        val installedBeforeReset = mapOf("profile-alice" to "install-old", "profile-bob" to "install-old")
        val currentInstall = "install-new"

        val jobs = planProfileSyncJobsForTargets(
            profiles = listOf(alice, bob),
            targets = listOf(WatchSyncTarget("node-1", currentInstall)),
            digestOf = { "cv-digest" },
            isConfirmed = { target, profile, _ -> installedBeforeReset[profile.id] == target.installId },
        )

        // The new install has no confirmation, so both profiles must be sent.
        assertEquals(listOf("profile-alice", "profile-bob"), jobs.map { it.profileId })
    }

    @Test
    fun `a single unconfirmed watch keeps a profile scheduled`() {
        val alice = UserProfile(id = "profile-alice", name = "Alice")
        val confirmedOn = setOf("node-1")

        val jobs = planProfileSyncJobsForTargets(
            profiles = listOf(alice),
            targets = listOf(WatchSyncTarget("node-1", "install-1"), WatchSyncTarget("node-2", "install-2")),
            digestOf = { "cv-digest" },
            isConfirmed = { target, _, _ -> target.nodeId in confirmedOn },
        )

        assertEquals(listOf("profile-alice"), jobs.map { it.profileId })
    }

    @Test
    fun `a digest that cannot be formed fails safe by sending`() {
        val alice = UserProfile(id = "profile-alice", name = "Alice")

        val jobs = planProfileSyncJobsForTargets(
            profiles = listOf(alice),
            targets = listOf(WatchSyncTarget("node-1", "install-1")),
            digestOf = { null },
            isConfirmed = { _, _, _ -> true },
        )

        assertEquals(listOf("profile-alice"), jobs.map { it.profileId })
    }

    @Test
    fun `all profiles confirmed schedules no transfer`() {
        val alice = UserProfile(id = "profile-alice", name = "Alice")
        val bob = UserProfile(id = "profile-bob", name = "Bob")

        val jobs = planProfileSyncJobsForTargets(
            profiles = listOf(alice, bob),
            targets = listOf(WatchSyncTarget("node-1", "install-1")),
            digestOf = { "cv-digest" },
            isConfirmed = { _, _, _ -> true },
        )

        assertTrue(jobs.isEmpty())
    }

    @Test
    fun `last profile backup retains shared archived workout and profile settings`() {
        val root = Files.createTempDirectory("profile-sync-fanout").toFile()
        try {
            val archived = Workout(
                id = UUID.randomUUID(),
                name = "Archived A workout",
                description = "",
                workoutComponents = emptyList(),
                order = 0,
                creationDate = LocalDate.of(2026, 1, 1),
                isActive = false,
                globalId = UUID.randomUUID(),
                type = 0,
            )
            val phoneA = WorkoutStoreRepository(File(root, "phone/a"), root)
            val phoneB = WorkoutStoreRepository(File(root, "phone/b"), root)
            phoneA.saveWorkoutStore(store(archived, weightKg = 60.0))
            phoneB.saveWorkoutStore(store(archived, weightKg = 82.5))

            val profileAStore = phoneA.getWorkoutStore()
            val profileBStore = phoneB.getWorkoutStore()
            val profileBEligibleWorkouts = profileBStore.workouts.filter { it.isActive }
            assertTrue(profileBEligibleWorkouts.isEmpty()) // B has no history for A's archived workout.

            val watchA = WorkoutStoreRepository(File(root, "watch/a"), File(root, "watch-shared"))
            val watchB = WorkoutStoreRepository(File(root, "watch/b"), File(root, "watch-shared"))
            watchA.saveWorkoutStore(adjustedWorkoutStoreForPhoneSync(profileAStore))
            watchB.saveWorkoutStore(adjustedWorkoutStoreForPhoneSync(profileBStore))

            assertEquals(listOf(archived.id), watchA.getWorkoutStore().workouts.map { it.id })
            assertEquals(listOf(archived.id), watchB.getWorkoutStore().workouts.map { it.id })
            assertEquals(60.0, watchA.getWorkoutStore().weightKg, 0.0)
            assertEquals(82.5, watchB.getWorkoutStore().weightKg, 0.0)
        } finally {
            root.deleteRecursively()
        }
    }

    private fun store(workout: Workout, weightKg: Double) = WorkoutStore(
        workouts = listOf(workout),
        birthDateYear = 0,
        weightKg = weightKg,
        progressionPercentageAmount = 0.0,
    )
}
