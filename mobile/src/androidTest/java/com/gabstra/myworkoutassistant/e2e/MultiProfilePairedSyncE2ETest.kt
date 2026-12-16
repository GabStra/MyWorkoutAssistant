package com.gabstra.myworkoutassistant.e2e

import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.gabstra.myworkoutassistant.shared.datalayer.SyncPhase
import com.gabstra.myworkoutassistant.shared.datalayer.SyncUiGateDevice
import com.gabstra.myworkoutassistant.shared.datalayer.SyncUiGateRuntime
import android.util.Log
import androidx.work.WorkInfo
import androidx.work.WorkManager
import com.gabstra.myworkoutassistant.e2e.fixtures.CrossDeviceSyncPhoneWorkoutStoreFixture
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.compressString
import com.gabstra.myworkoutassistant.shared.decompressToString
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementRef
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementStorage
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.sync.MobileSyncToWatchWorker
import com.gabstra.myworkoutassistant.sync.PhoneToWatchSyncCoordinator
import com.gabstra.myworkoutassistant.sync.pushProfileIndexToWatches
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.util.UUID
import java.io.FileOutputStream

/**
 * Production Data Layer sync for two isolated phone profiles; never touches the default profile.
 *
 * The phone-side manual-sync proof is deliberately narrow: WorkInfo exposes no inputData on any
 * supported WorkManager version, so the completion test only shows that the production UI action
 * enqueued a brand-new unique-work chain (request IDs absent from the stored baseline) that
 * SUCCEEDED. It never claims which profiles that chain targeted. Per-profile data correctness for
 * both run profiles is verified separately on the watch by
 * MultiProfilePairedSyncWearE2ETest.verifyBothProductionSyncedStoresAndCleanup.
 */
@RunWith(AndroidJUnit4::class)
class MultiProfilePairedSyncE2ETest {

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
            device = SyncUiGateDevice.PHONE,
            runId = runId,
            token = token,
            timeoutMillis = timeoutMillis,
            phases = GATE_PHASES,
        )
        check(result.armed) { "Phone sync UI gate was not armed: ${result.detail}" }
        println("SYNC_UI_GATE_ARMED device=phone run=$runId timeout_ms=$timeoutMillis")
    }

    @Test
    fun disarmSyncUiGate() {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        SyncUiGateRuntime.install(context)
        val runId = requiredRunId()
        check(SyncUiGateRuntime.disarm(SyncUiGateDevice.PHONE, runId)) {
            "Phone sync UI gate did not disarm cleanly."
        }
        println("SYNC_UI_GATE_DISARMED device=phone run=$runId")
    }

    @Test
    fun prepareTwoProfilesForManualSyncVisualCapture() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        val runId = requiredRunId()
        val originalActive = Profiles.activeProfileId(context)
        val ids = profileIds(runId)
        var mutationStarted = false
        val movementRef = CrossDeviceSyncPhoneWorkoutStoreFixture.movementRef()
        val movementJson = CrossDeviceSyncPhoneWorkoutStoreFixture.MOVEMENT_JSON.trimIndent()
        try {
            assertTargetsAbsent(context, ids)
            ensureFixtureMovementPayload(context, movementRef, movementJson)
            ids.forEachIndexed { index, id ->
                val directory = Profiles.directory(context, id)
                check(directory.mkdir()) { "Could not exclusively create profile directory for $id." }
                mutationStarted = true
                writeOwnershipMarker(context, id, runId)
                check(Profiles.ensureProfile(context, id, profileName(runId, index)))
                val store = CrossDeviceSyncPhoneWorkoutStoreFixture.createWorkoutStore().copy(
                    birthDateYear = 1980 + index,
                )
                WorkoutStoreRepository(Profiles.directory(context, id), context.filesDir)
                    .saveWorkoutStore(store)
            }
            pushProfileIndexToWatches(context)
            assertEquals("Phone selection changed during isolated sync", originalActive, Profiles.activeProfileId(context))
            Log.i(STATUS_TAG, "PHONE_PROFILES_READY run=$runId profiles=${ids.joinToString(",")}")
            Unit
        } catch (failure: Throwable) {
            if (mutationStarted) runCatching { cleanupPhoneProfiles(context, runId) }
                .exceptionOrNull()?.let(failure::addSuppressed)
            throw failure
        }
    }

    @Test
    fun captureManualSyncWorkBaseline() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        val runId = requiredRunId()
        // getWorkInfosForUniqueWorkFlow already emits the current List<WorkInfo>; first() returns
        // immediately once WorkManager reads its database. The timeout only guards a wedged init.
        val baselineIds = withTimeout(30_000) {
            WorkManager.getInstance(context)
                .getWorkInfosForUniqueWorkFlow(MobileSyncToWatchWorker.UNIQUE_WORK_NAME)
                .first()
        }.map { it.id.toString() }.toSet()
        Log.i(STATUS_TAG, "PHONE_MANUAL_SYNC_BASELINE run=$runId work_ids=${baselineIds.joinToString(",")}")
        context.getSharedPreferences(PREFERENCES, android.content.Context.MODE_PRIVATE)
            .edit()
            // Stored as a joined string so an empty baseline stays distinguishable from a missing
            // key (getStringSet can round-trip empty sets inconsistently across devices).
            .putString(baselineKey(runId), baselineIds.joinToString(","))
            .commit()
        Unit
    }

    /** Isolated package path: trigger the same production worker without health-data permissions. */
    @Test
    fun rejectIsolatedStaleSnapshot() = rejectIsolatedBackup(stale = true)

    @Test
    fun rejectIsolatedMissingCompletion() = rejectIsolatedBackup(stale = false)

    private fun rejectIsolatedBackup(stale: Boolean) = runBlocking {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == "com.gabstra.myworkoutassistant.syncsafe")
        val id = profileIds(requiredRunId()).first()
        val profile = Profiles.profiles(context).first { it.id == id }
        val store = WorkoutStoreRepository(Profiles.directory(context, id), context.filesDir).getWorkoutStore()
        val sender = requireNotNull(context.getSharedPreferences("phone_sync_capture_generation", 0).getString("sender", null))
        val backup = com.gabstra.myworkoutassistant.shared.AppBackup(
            WorkoutStore = store, WorkoutHistories = emptyList(), SetHistories = emptyList(),
            ExerciseInfos = emptyList(), WorkoutSchedules = emptyList(), WorkoutRecords = emptyList(),
            ExerciseSessionProgressions = emptyList(), ProfileId = id, ProfileName = profile.name,
            IncludeWorkoutStore = true,
            ExerciseMovements = com.gabstra.myworkoutassistant.shared.motion.collectExerciseMovementBackups(context, store),
            SyncSenderId = sender, SyncGeneration = if (stale) 1L else Long.MAX_VALUE,
        )
        val failure = runCatching {
            withTimeout(90_000) {
                com.gabstra.myworkoutassistant.sendAppBackup(
                    com.google.android.gms.wearable.Wearable.getDataClient(context), backup, context
                )
            }
        }.exceptionOrNull() ?: error("An unsafe snapshot was acknowledged")
        val detail = generateSequence(failure as Throwable?) { it.cause }.mapNotNull { it.message }.joinToString(" | ")
        val expected = if (stale) "Older sync snapshot rejected" else "Phone snapshot does not contain completed watch histories"
        check(expected in detail) { "Wrong failure: $detail" }
    }

    @Test
    fun triggerIsolatedManualSyncAndWait() {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == "com.gabstra.myworkoutassistant.syncsafe")
        runBlocking {
            val profiles = Profiles.profiles(context).distinctBy { it.id }
            val expected = profiles.mapIndexed { index, profile -> "${profile.name} · ${index + 1}/${profiles.size}" }
            val observed = linkedMapOf<String, MutableList<Float>>()
            val collector = launch {
                PhoneToWatchSyncCoordinator.manualSyncUiState.collect { state ->
                    if (state?.phase == SyncPhase.TRANSFERRING) {
                        observed.getOrPut(requireNotNull(state.profileName)) { mutableListOf() }.add(state.progress)
                    }
                }
            }
            try {
                assertTrue("Manual sync must reach Wear", PhoneToWatchSyncCoordinator.requestManualSyncToWatch(context))
                waitForManualSyncCompletion()
                withTimeout(15_000) {
                    PhoneToWatchSyncCoordinator.manualSyncUiState.first { it?.phase == SyncPhase.COMPLETED }
                }
                println("PROFILE_PROGRESS $observed")
                assertEquals(expected, observed.keys.toList())
                observed.forEach { (name, ticks) ->
                    assertEquals("Incomplete profile: $name, ticks=$ticks", 1f, ticks.last(), 0.0001f)
                    assertTrue("Regressed within $name", ticks.zipWithNext().all { (a, b) -> b >= a })
                }
            } finally {
                collector.cancelAndJoin()
            }
        }
    }

    @Test
    fun waitForManualSyncCompletion() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        val workManager = WorkManager.getInstance(context)
        val runId = requiredRunId()
        val baselineKey = baselineKey(runId)
        val prefs = context.getSharedPreferences(PREFERENCES, android.content.Context.MODE_PRIVATE)
        val baselineIds = (prefs.getString(baselineKey, null)
            ?: error("Manual sync baseline missing for run=$runId; refusing to accept uncorrelated work.")
        )
            .split(',')
            .filter { it.isNotBlank() }
            .toSet()
        val uniqueChainFlow = workManager
            .getWorkInfosForUniqueWorkFlow(MobileSyncToWatchWorker.UNIQUE_WORK_NAME)
        // Step 1: the manual UI action must have produced freshly enqueued work on the production
        // unique chain — request IDs that did not exist in the baseline snapshot taken immediately
        // before the tap, tagged by MobileSyncToWatchWorker. Old completed IDs from that snapshot
        // can never satisfy this, and per-profile pushes use a different unique name without the
        // tag, so they never appear in this flow at all.
        withTimeout(NEW_WORK_TIMEOUT_MS) {
            uniqueChainFlow.first { infos -> infos.any { it.isFreshUniqueChainWork(baselineIds) } }
        }
        // Step 2: every fresh chain entry must reach a true terminal outcome. WorkInfo.State.
        // isFinished counts BLOCKED as finished, but the per-profile chain here is built with
        // then(...), so a not-yet-started sibling legitimately sits in BLOCKED; only
        // SUCCEEDED/FAILED/CANCELLED close the run.
        val terminalWork = withTimeout(COMPLETION_TIMEOUT_MS) {
            uniqueChainFlow.first { infos ->
                val fresh = infos.filter { it.isFreshUniqueChainWork(baselineIds) }
                fresh.isNotEmpty() && fresh.all { it.state.isTerminalOutcome }
            }.filter { it.isFreshUniqueChainWork(baselineIds) }
        }
        assertTrue(
            "Manual sync produced no new unique-chain work; baseline IDs=$baselineIds",
            terminalWork.isNotEmpty(),
        )
        val failures = terminalWork.filter { it.state != WorkInfo.State.SUCCEEDED }
        assertTrue("Fresh manual-sync work did not all succeed: $failures", failures.isEmpty())
        val requestIds = terminalWork.map { it.id.toString() }
        Log.i(STATUS_TAG, "PHONE_MANUAL_SYNC_SUCCEEDED run=$runId work_ids=${requestIds.joinToString(",")}")
        prefs.edit()
            .remove(baselineKey)
            .commit()
        Unit
    }

    @Test
    fun cleanupOnlyRunOwnedPhoneProfiles() {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        cleanupPhoneProfiles(context, requiredRunId())
    }

    private fun ensureFixtureMovementPayload(
        context: android.content.Context,
        movementRef: ExerciseMovementRef,
        movementJson: String,
    ) {
        val expectedBytes = movementJson.toByteArray(Charsets.UTF_8)
        val payloadFile = movementPayloadFile(context, movementRef)
        val legacyFile = legacyMovementPayloadFile(context, movementRef)

        // Never adopt or replace an invalid physical payload, even if a second legacy file happens
        // to contain the expected data.
        if (payloadFile.exists()) {
            val storedJson = ExerciseMovementStorage.readMovementJson(context, movementRef)
            check(storedJson?.toByteArray(Charsets.UTF_8)?.contentEquals(expectedBytes) == true) {
                "Existing movement payload ${movementRef.movementId} is invalid or differs from the paired-sync fixture."
            }
            val compressedJson = runCatching { decompressToString(payloadFile.readBytes()) }.getOrNull()
            check(compressedJson?.toByteArray(Charsets.UTF_8)?.contentEquals(expectedBytes) == true) {
                "Existing compressed movement payload ${movementRef.movementId} is invalid or differs from the fixture."
            }
            return
        }

        if (legacyFile.exists()) {
            val storedJson = ExerciseMovementStorage.readMovementJson(context, movementRef)
            check(storedJson?.toByteArray(Charsets.UTF_8)?.contentEquals(expectedBytes) == true) {
                "Existing legacy movement payload ${movementRef.movementId} is invalid or differs from the paired-sync fixture."
            }
            return
        }

        check(ExerciseMovementStorage.readMovementJson(context, movementRef) == null) {
            "Movement payload ${movementRef.movementId} appeared during fixture setup; refusing to replace it."
        }
        val parent = payloadFile.parentFile
            ?: error("Movement payload has no parent directory: ${payloadFile.absolutePath}")
        check(parent.isDirectory || parent.mkdirs()) {
            "Could not create movement payload directory: ${parent.absolutePath}"
        }
        // Validate exact compressed bytes before publication. O_EXCL gives this direct final-file
        // create a no-replace guarantee on Android filesystems. A crash during writing intentionally
        // leaves a partial final file, which subsequent runs reject rather than guessing ownership.
        val compressedBytes = compressString(movementJson)
        check(decompressToString(compressedBytes).toByteArray(Charsets.UTF_8).contentEquals(expectedBytes)) {
            "Compressed fixture movement did not round-trip exactly."
        }
        val descriptor = try {
            android.system.Os.open(
                payloadFile.absolutePath,
                android.system.OsConstants.O_WRONLY or
                    android.system.OsConstants.O_CREAT or
                    android.system.OsConstants.O_EXCL,
                0x180, // 0600: app-private fixture payload.
            )
        } catch (alreadyExists: android.system.ErrnoException) {
            if (alreadyExists.errno != android.system.OsConstants.EEXIST) throw alreadyExists
            // A concurrent publisher won. Validate it via the production reader and don't touch it.
            val storedJson = ExerciseMovementStorage.readMovementJson(context, movementRef)
            check(storedJson?.toByteArray(Charsets.UTF_8)?.contentEquals(expectedBytes) == true) {
                "Concurrent movement payload ${movementRef.movementId} is invalid or differs from fixture."
            }
            return
        }
        FileOutputStream(descriptor).use { output ->
            output.write(compressedBytes)
            output.fd.sync()
        }
        val storedJson = ExerciseMovementStorage.readMovementJson(context, movementRef)
        val publishedCompressedJson = if (payloadFile.isFile) {
            runCatching { decompressToString(payloadFile.readBytes()) }.getOrNull()
        } else {
            null
        }
        check(storedJson?.toByteArray(Charsets.UTF_8)?.contentEquals(expectedBytes) == true &&
            publishedCompressedJson?.toByteArray(Charsets.UTF_8)?.contentEquals(expectedBytes) == true
        ) {
            "Published movement payload ${movementRef.movementId} is missing, invalid, or differs from fixture."
        }
    }

    private fun movementPayloadFile(context: android.content.Context, movementRef: ExerciseMovementRef) =
        java.io.File(context.filesDir, "exercise_movements/${movementRef.contentHash.lowercase()}.json.gz")

    private fun legacyMovementPayloadFile(context: android.content.Context, movementRef: ExerciseMovementRef) =
        java.io.File(context.filesDir, "exercise_movements/${movementFileName(movementRef)}.json")

    private fun movementFileName(movementRef: ExerciseMovementRef): String {
        val safeName = movementRef.movementId
            .map { if (it.isLetterOrDigit() || it == '.' || it == '_' || it == '-') it else '_' }
            .joinToString("")
            .trim('_', '.', '-')
            .take(80)
            .ifBlank { "movement" }
        val suffix = ExerciseMovementRef.contentHashFor("${movementRef.format}:${movementRef.movementId}").take(12)
        return "$safeName-$suffix"
    }

    private fun cleanupPhoneProfiles(context: android.content.Context, runId: String) {
        val ids = profileIds(runId)
        check(Profiles.activeProfileId(context) !in ids) { "Refusing cleanup while a test profile is active." }
        ids.forEachIndexed { index, id ->
            val profile = Profiles.profiles(context).firstOrNull { it.id == id } ?: return@forEachIndexed
            check(profile.name == profileName(runId, index) && ownsProfile(context, id, runId)) {
                "Refusing cleanup: run-specific ownership marker is missing or differs."
            }
            check(Profiles.delete(context, id)) { "Could not delete owned profile $id." }
        }
        runBlocking { pushProfileIndexToWatches(context) }
    }

    private fun writeOwnershipMarker(context: android.content.Context, id: String, runId: String) {
        val directory = Profiles.directory(context, id)
        check(directory.isDirectory && directory.list()?.isEmpty() == true) {
            "Refusing to mark a directory not exclusively created by this test."
        }
        directory.resolve(OWNERSHIP_MARKER).writeText("$runId:$id")
    }

    @Test
    fun assertTestProfilesAbsentBeforeRun() {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        assertTargetsAbsent(context, profileIds(requiredRunId()))
    }

    private fun assertTargetsAbsent(context: android.content.Context, ids: List<String>) {
        val existingIds = Profiles.profiles(context).map { it.id }.toSet()
        ids.forEach { id ->
            check(id !in existingIds) { "Refusing run-id collision: profile already exists: $id" }
            check(!Profiles.directory(context, id).exists()) {
                "Refusing run-id collision: profile directory already exists: $id"
            }
        }
    }

    private fun ownsProfile(context: android.content.Context, id: String, runId: String) =
        Profiles.directory(context, id).resolve(OWNERSHIP_MARKER).let {
            it.isFile && it.readText() == "$runId:$id"
        }

    private fun requiredRunId() = requireNotNull(
        InstrumentationRegistry.getArguments().getString("run_id")
    ) { "Supply the runner-generated run_id." }

    private fun profileIds(runId: String) = (0..1).map { index ->
        UUID.nameUUIDFromBytes("paired-sync:$runId:$index".toByteArray()).toString()
    }

    private fun profileName(runId: String, index: Int) = "E2E-$runId-${index + 1}"

    private fun baselineKey(runId: String) = "manual_sync_baseline_$runId"

    /**
     * Freshness on the unique-work chain only. WorkInfo cannot expose inputData and the worker
     * publishes no outputData, so the manual flag and target profile IDs are intentionally NOT
     * asserted here — claiming them from WorkInfo would be a false assertion. The paired script
     * attributes the sync to both run profiles through the Wear-side verifier instead.
     */
    private fun WorkInfo.isFreshUniqueChainWork(baselineIds: Set<String>) =
        id.toString() !in baselineIds && tags.contains(MobileSyncToWatchWorker.SYNC_TAG)

    private val WorkInfo.State.isTerminalOutcome: Boolean
        get() = this == WorkInfo.State.SUCCEEDED ||
            this == WorkInfo.State.FAILED ||
            this == WorkInfo.State.CANCELLED

    private companion object {
        const val OWNERSHIP_MARKER = ".multi_profile_sync_e2e_owner"
        const val STATUS_TAG = "MultiProfileSyncE2E"
        const val PREFERENCES = "multi_profile_sync_e2e"
        const val NEW_WORK_TIMEOUT_MS = 180_000L
        const val DEFAULT_GATE_TIMEOUT_MS = 90_000L
        // Arm every phase the staged loader can naturally publish. Each gate is captured and
        // released independently; phases that never occur are reported by the harness, not forced.
        val GATE_PHASES = SyncPhase.STAGED_UI_PHASES
        const val COMPLETION_TIMEOUT_MS = 300_000L
    }
}
