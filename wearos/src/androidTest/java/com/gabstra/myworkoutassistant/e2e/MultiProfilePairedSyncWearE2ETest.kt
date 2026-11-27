package com.gabstra.myworkoutassistant.e2e

import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.gabstra.myworkoutassistant.shared.datalayer.SyncPhase
import com.gabstra.myworkoutassistant.shared.datalayer.SyncUiGateDevice
import com.gabstra.myworkoutassistant.shared.datalayer.SyncUiGateRuntime
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.util.UUID

/** Wear-side collision guard, receipt verification and narrowly-scoped cleanup. */
@RunWith(AndroidJUnit4::class)
class MultiProfilePairedSyncWearE2ETest {

    @Test
    fun armSyncUiGateForRun() {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        SyncUiGateRuntime.install(context)
        val runId = requiredRunId()
        val arguments = InstrumentationRegistry.getArguments()
        val token = requireNotNull(arguments.getString("gate_token")) {
            "Supply the runner-generated gate_token."
        }
        val timeoutMillis = arguments.getString("gate_timeout_ms")?.toLongOrNull()
            ?: DEFAULT_GATE_TIMEOUT_MS
        val result = SyncUiGateRuntime.arm(
            device = SyncUiGateDevice.WEAR,
            runId = runId,
            token = token,
            timeoutMillis = timeoutMillis,
            phases = GATE_PHASES,
        )
        check(result.armed) { "Wear sync UI gate was not armed: ${result.detail}" }
        println("SYNC_UI_GATE_ARMED device=wear run=$runId timeout_ms=$timeoutMillis")
    }

    @Test
    fun disarmSyncUiGate() {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        SyncUiGateRuntime.install(context)
        val runId = requiredRunId()
        check(SyncUiGateRuntime.disarm(SyncUiGateDevice.WEAR, runId)) {
            "Wear sync UI gate did not disarm cleanly."
        }
        println("SYNC_UI_GATE_DISARMED device=wear run=$runId")
    }

    @Test
    fun assertRunReceiptAbsent() {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        val receipt = context.filesDir.resolve("$RECEIPT_PREFIX${requiredRunId()}")
        check(!receipt.exists()) {
            "Refusing reused run_id because its Wear receipt already exists: ${receipt.name}"
        }
    }

    @Test
    fun assertTestProfilesAbsentBeforeProductionSync() {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        val runId = requiredRunId()
        profileIds(runId).forEach { id ->
            assertFalse("Refusing test profile collision on watch: $id", Profiles.profiles(context).any { it.id == id })
            val directory = Profiles.directory(context, id)
            check(!directory.exists()) { "Refusing pre-existing watch profile directory: $id" }
        }
    }

    @Test
    fun prepareIsolatedCompletionJournal() = kotlinx.coroutines.runBlocking {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == "com.gabstra.myworkoutassistant.syncsafe")
        val runId = requiredRunId()
        val profile = profileIds(runId).first()
        val store = WorkoutStoreRepository(Profiles.directory(context, profile), context.filesDir).getWorkoutStore()
        val workout = store.workouts.first()
        val journalId = UUID.nameUUIDFromBytes("$runId-journal".toByteArray())
        val dao = com.gabstra.myworkoutassistant.shared.AppDatabase.getDatabase(context, profile).workoutHistoryDao()
        check(dao.getCompletionSyncJournal().none { it.historyId == journalId })
        dao.saveCompletionSyncJournal(com.gabstra.myworkoutassistant.shared.CompletionSyncJournal(
            journalId, com.google.gson.JsonParser.parseString(
                com.gabstra.myworkoutassistant.shared.fromWorkoutStoreToJSON(store)
            ).asJsonObject.getAsJsonArray("workouts")[0].toString()
        ))
    }

    @Test
    fun clearIsolatedCompletionJournal() = kotlinx.coroutines.runBlocking {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == "com.gabstra.myworkoutassistant.syncsafe")
        val runId = requiredRunId()
        val profile = profileIds(runId).first()
        val journalId = UUID.nameUUIDFromBytes("$runId-journal".toByteArray())
        val dao = com.gabstra.myworkoutassistant.shared.AppDatabase.getDatabase(context, profile).workoutHistoryDao()
        check(dao.getCompletionSyncJournal().any { it.historyId == journalId }) { "Pending journal was lost" }
        dao.deleteCompletionSyncJournal(listOf(journalId))
    }

    @Test
    fun verifyBothProductionSyncedStoresAndCleanup() {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        val runId = requiredRunId()
        val ids = profileIds(runId)
        try {
            verifyReceivedProfiles(context, runId)
            if (context.packageName == "com.gabstra.myworkoutassistant.syncsafe") {
                kotlinx.coroutines.runBlocking {
                    val fences = ids.map { id ->
                        com.gabstra.myworkoutassistant.shared.AppDatabase.getDatabase(context, id)
                            .workoutHistoryDao().getIncomingSyncFence()
                            ?: error("Sync did not persist a sender/generation fence for profile $id")
                    }
                    check(fences.all { it.sender.isNotBlank() && it.generation > 0 })
                    check(fences.map { it.sender }.distinct().size == 1)
                    println("WEAR_VERSIONED_SYNC_FENCES verified=${fences.size}")
                }
            }
            assertFalse("Wear selection must not move onto a temporary profile", Profiles.activeProfileId(context) in ids)
            val receipt = System.currentTimeMillis()
            context.filesDir.resolve("$RECEIPT_PREFIX$runId").writeText(receipt.toString())
            android.util.Log.i(STATUS_TAG, "WEAR_RECEIPT run=$runId timestamp_ms=$receipt")
            println("WEAR_RECEIPT run=$runId timestamp_ms=$receipt")
        } finally {
            cleanupOwnedProfiles(context, runId)
        }
    }

    @Test
    fun cleanupOwnedProfilesAfterFailedPairedRun() {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        cleanupOwnedProfiles(context, requiredRunId())
    }

    /**
     * Negative regression for the cleanup ownership proof. A profile that merely copies the
     * run-derived name, an arbitrary id, a matching identity contradicted by a foreign marker,
     * or the same id under a different run id must never be treated as run-owned.
     */
    @Test
    fun cleanupOwnershipProofRejectsLookalikeProfiles() {
        val runId = "gated_profiles_cleanup_proof_fixture"
        val index = 0
        val id = profileIds(runId)[index]
        val name = profileName(runId, index)
        val unrelatedId = "00000000-0000-0000-0000-000000000000"

        assertTrue(runOwnsCleanupTarget(name, id, runId, index, OwnershipMarkerState.ABSENT))
        assertTrue(runOwnsCleanupTarget(name, id, runId, index, OwnershipMarkerState.MATCHING))
        assertFalse(
            "A foreign profile that copies the run-derived name must be refused.",
            runOwnsCleanupTarget(name, unrelatedId, runId, index, OwnershipMarkerState.ABSENT),
        )
        assertFalse(
            "A run-derived id carrying a foreign name must be refused.",
            runOwnsCleanupTarget("Somebody Else", id, runId, index, OwnershipMarkerState.ABSENT),
        )
        assertFalse(
            "A matching identity contradicted by a foreign marker must be refused.",
            runOwnsCleanupTarget(name, id, runId, index, OwnershipMarkerState.CONFLICTING),
        )
        assertFalse(
            "The same candidate id under a different run id must be refused.",
            runOwnsCleanupTarget(name, id, "another_run", index, OwnershipMarkerState.ABSENT),
        )
    }

    @Test
    fun verifyPersistedReceipt() {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        val runId = requiredRunId()
        val receipt = context.filesDir.resolve("$RECEIPT_PREFIX$runId")
        check(receipt.isFile) { "Persisted Wear receipt is missing for run=$runId." }
        val timestamp = receipt.readText().trim()
        check(timestamp.matches(Regex("\\d+"))) { "Persisted Wear receipt timestamp is invalid: '$timestamp'." }
        println("WEAR_PERSISTED_RECEIPT run=$runId timestamp_ms=$timestamp")
        android.util.Log.i(STATUS_TAG, "WEAR_PERSISTED_RECEIPT run=$runId timestamp_ms=$timestamp")
    }

    @Test
    fun removeRunOwnedReceipt() {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        val receipt = context.filesDir.resolve("$RECEIPT_PREFIX${requiredRunId()}")
        if (!receipt.exists()) return
        val content = receipt.readText().trim()
        check(content.matches(Regex("\\d+"))) {
            "Refusing to remove a Wear receipt without valid run-specific timestamp proof."
        }
        check(receipt.delete()) { "Failed to remove this run's Wear receipt." }
    }

    /**
     * Deletes only profiles this run provably owns.
     *
     * A phone-created profile carries an ownership marker. A profile received through the
     * production sync path is created by the sync itself, so it legitimately has no marker and
     * its payload may still be partial when a paired run aborts. It is instead proven by
     * run-scoped identity: its id and its name are both pure functions of the unique harness
     * run id and index. An unrelated profile can only satisfy that pair after being deliberately
     * created for this exact run id, and the pre-sync collision guard already asserts the pair is
     * absent before the run starts. A marker, if present, must not contradict that identity.
     */
    private fun cleanupOwnedProfiles(context: android.content.Context, runId: String) {
        val ids = profileIds(runId)
        check(Profiles.activeProfileId(context) !in ids) {
            "Refusing to delete a test-owned profile that is currently active on Wear."
        }
        ids.forEachIndexed { index, id ->
            val profile = Profiles.profiles(context).firstOrNull { it.id == id } ?: return@forEachIndexed
            val marker = Profiles.directory(context, id).resolve(OWNERSHIP_MARKER)
            val markerState = when {
                !marker.exists() -> OwnershipMarkerState.ABSENT
                marker.isFile && marker.readText() == "$runId:$id" -> OwnershipMarkerState.MATCHING
                else -> OwnershipMarkerState.CONFLICTING
            }
            check(
                runOwnsCleanupTarget(
                    candidateName = profile.name,
                    candidateId = profile.id,
                    runId = runId,
                    index = index,
                    markerState = markerState,
                )
            ) {
                "Refusing cleanup for $id: run-specific ownership proof is missing or mismatched."
            }
            check(Profiles.delete(context, id)) { "Failed to remove test-owned Wear profile $id." }
        }
    }

    /**
     * Pure ownership predicate used by [cleanupOwnedProfiles]. Both the candidate id and the
     * candidate name must equal the values derived from this run's id and index; a conflicting
     * marker proves the directory is not this run's to delete.
     */
    private fun runOwnsCleanupTarget(
        candidateName: String,
        candidateId: String,
        runId: String,
        index: Int,
        markerState: OwnershipMarkerState,
    ): Boolean {
        if (candidateId != profileIds(runId)[index]) return false
        if (candidateName != profileName(runId, index)) return false
        return markerState != OwnershipMarkerState.CONFLICTING
    }

    private fun verifyReceivedProfiles(context: android.content.Context, runId: String) {
        val ids = profileIds(runId)
        ids.forEachIndexed { index, id ->
            val profile = Profiles.profiles(context).singleOrNull { it.id == id }
                ?: error("Phone profile $id was not delivered to Wear.")
            assertEquals(profileName(runId, index), profile.name)
            val directory = Profiles.directory(context, id)
            check(!directory.resolve(OWNERSHIP_MARKER).exists()) {
                "Unexpected existing ownership marker for received profile $id."
            }
            directory.resolve(OWNERSHIP_MARKER).writeText("$runId:$id")
            val store = WorkoutStoreRepository(directory, context.filesDir).getWorkoutStore()
            assertEquals("Wrong profile-specific sync payload", 1980 + index, store.birthDateYear)
            assertTrue("Expected the production workout payload", store.workouts.isNotEmpty())
        }
    }

    private fun requiredRunId() = requireNotNull(
        InstrumentationRegistry.getArguments().getString("run_id")
    ) { "Supply the runner-generated run_id." }

    private fun profileIds(runId: String) = (0..1).map { index ->
        UUID.nameUUIDFromBytes("paired-sync:$runId:$index".toByteArray()).toString()
    }

    private fun profileName(runId: String, index: Int) = "E2E-$runId-${index + 1}"

    /** Provenance of an optional per-profile ownership marker. */
    private enum class OwnershipMarkerState { ABSENT, MATCHING, CONFLICTING }

    private companion object {
        const val OWNERSHIP_MARKER = ".multi_profile_sync_e2e_owner"
        const val RECEIPT_PREFIX = ".multi_profile_sync_receipt_"
        const val STATUS_TAG = "MultiProfileSyncE2E"
        const val DEFAULT_GATE_TIMEOUT_MS = 90_000L
        // Arm every phase the staged loader can naturally publish. Each gate is captured and
        // released independently; phases that never occur are reported by the harness, not forced.
        val GATE_PHASES = SyncPhase.STAGED_UI_PHASES
    }
}
