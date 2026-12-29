package com.gabstra.myworkoutassistant.sync

import android.app.Application
import androidx.room.withTransaction
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.HistoryRestore
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sync.CompletedHistoryDigest
import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.fromAppBackupToJSON
import com.gabstra.myworkoutassistant.shared.fromJSONtoAppBackup
import com.gabstra.myworkoutassistant.shared.withoutCompletedHeartRateSamples
import com.gabstra.myworkoutassistant.shared.sync.IncrementalTransfer
import com.gabstra.myworkoutassistant.shared.sync.DeltaReplay
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import com.gabstra.myworkoutassistant.shared.sync.SharedStoreTransfer
import com.gabstra.myworkoutassistant.shared.RestHistory
import com.gabstra.myworkoutassistant.shared.RestHistoryScope
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.sync.HistorySyncSnapshot
import java.time.LocalDate
import java.time.LocalTime
import java.util.UUID
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import org.robolectric.Shadows.shadowOf
import android.app.ActivityManager

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], application = Application::class)
class HistorySyncSnapshotTest {
    @After fun close() = AppDatabase.closeInstance()

    @Test fun restoreAuthorityAndLegacyRemapsDoNotAuthorizeUnrelatedChanges() = runBlocking {
        val profile = UUID.randomUUID().toString()
        val db = AppDatabase.getDatabase(RuntimeEnvironment.getApplication(), profile)
        val day = LocalDate.of(2026, 12, 14)
        val history = WorkoutHistory(
            UUID.randomUUID(), UUID.randomUUID(), day, LocalTime.NOON, day.atTime(LocalTime.NOON),
            100, listOf(70), isDone = true, hasBeenSentToHealth = false, globalId = UUID.randomUUID(),
        )
        val old = SetHistory(
            id = UUID.randomUUID(), workoutHistoryId = history.id, setId = UUID.randomUUID(),
            order = 0u, startTime = null, endTime = null, setData = WeightSetData(5, 10.0, 50.0),
            skipped = false, exerciseDefinitionIdSnapshot = UUID.randomUUID(), version = 3u,
        )
        val rebound = old.copy(exerciseDefinitionIdSnapshot = UUID.randomUUID())
        val changed = rebound.copy(setData = WeightSetData(8, 10.0, 80.0), version = 1u)
        db.workoutHistoryDao().insertAll(history)
        db.setHistoryDao().insertAll(old)
        val id = history.id.toString()
        val ids = setOf(history.id)
        fun payload(row: SetHistory, referencesOnly: Boolean): AppBackup {
            val children = listOf(row)
            return AppBackup(
                WorkoutStore(birthDateYear = 1990, weightKg = 72.0, progressionPercentageAmount = 2.0),
                listOf(history), children, emptyList(), emptyList(), emptyList(), emptyList(),
                ProfileId = profile, SyncSenderId = "phone", SyncGeneration = 2, IncludeWorkoutStore = true,
                PhoneCompletedHistoryDigests = mapOf(id to CompletedHistoryDigest.of(history, children, emptyList(), emptyList())),
                PhoneCompletedHistorySamplelessDigests = mapOf(id to CompletedHistoryDigest.withoutSamples(history, children, emptyList(), emptyList())),
                PhoneCompletedHistorySampleComponents = mapOf(id to CompletedHistoryDigest.sampleComponents(history)),
                PendingHistoryRestore = HistoryRestore(UUID.randomUUID(), ids.toList(), referencesOnly),
            ).withoutCompletedHeartRateSamples()
        }
        db.withTransaction {
            val local = HistorySyncSnapshot.load(db)
            suspend fun replacements(backup: AppBackup) = restoredHistoryReplacements(db, backup, local, ids)
            val legacy = payload(rebound, true)
            assertEquals(ids, replacements(legacy))
            assertTrue(replacements(legacy.copy(PendingHistoryRestore = null)).isEmpty())
            assertTrue(replacements(payload(changed, true)).isEmpty())
            assertTrue(replacements(legacy.copy(PhoneCompletedHistorySampleComponents = emptyMap())).isEmpty())
            val restore = payload(changed, false)
            assertEquals(ids, replacements(restore))
            assertTrue(runCatching { replacements(restore.copy(SetHistories = emptyList())) }.isFailure)
            mergeIncomingWorkoutHistory(db, restore, localSnapshot = local, replaceIds = ids)
            assertEquals(listOf(changed), db.setHistoryDao().getSetHistoriesByWorkoutHistoryId(history.id))
            assertEquals(listOf(70), db.workoutHistoryDao().getWorkoutHistoryById(history.id)?.heartBeatRecords)
        }
    }

    @Test fun sectionReferencesRejectScheduleDriftAndKeepChangedLists() = runBlocking {
        val app = RuntimeEnvironment.getApplication()
        val profile = UUID.randomUUID().toString()
        val db = AppDatabase.getDatabase(app, profile)
        val row = com.gabstra.myworkoutassistant.shared.WorkoutSchedule(
            workoutId = UUID.randomUUID(), hour = 9, minute = 10,
        )
        db.workoutScheduleDao().insertAll(row)
        val offer = IncrementalTransfer.offer(app, db, sections = true)
        val store = WorkoutStore(birthDateYear = 1990, weightKg = 72.0, progressionPercentageAmount = 2.0)
        fun send(minute: Int): SharedStoreTransfer.Body {
            val backup = AppBackup(
                store, emptyList(), emptyList(), emptyList(), listOf(row.copy(minute = minute)),
                emptyList(), emptyList(), ProfileId = profile, SyncSenderId = "phone", SyncGeneration = 2,
                OmitCompletedHeartRateSamples = true,
            )
            val json = fromAppBackupToJSON(backup)
            val packet = requireNotNull(SharedStoreTransfer.incremental(
                json, store, fromJSONtoAppBackup(json), byteArrayOf(), offer, byteArrayOf(),
            ))
            return SharedStoreTransfer.open(packet.bytes.inputStream(), profile)
        }
        val unchanged = send(10)
        val delta = unchanged.readBackup()
        val refs = requireNotNull(unchanged.sections)
        assertTrue(refs.schedules && delta.WorkoutSchedules.isEmpty())
        db.withTransaction { refs.verify(db, delta) }
        val changed = send(11)
        assertTrue(!requireNotNull(changed.sections).schedules)
        assertEquals(11, changed.readBackup().WorkoutSchedules.single().minute)
        db.workoutScheduleDao().deleteAll()
        val failure = runCatching { db.withTransaction { refs.verify(db, delta) } }.exceptionOrNull()
        assertTrue(failure is IllegalStateException)
    }

    @Test fun mixedDeltaRetainsSamplesAndRejectsSameVersionChildChange() = runBlocking {
        val application = RuntimeEnvironment.getApplication()
        shadowOf(application.getSystemService(ActivityManager::class.java)).setIsLowRamDevice(true)
        val profile = UUID.randomUUID().toString()
        val db = AppDatabase.getDatabase(application, profile)
        val date = LocalDate.of(2026, 12, 14)
        val existing = WorkoutHistory(
            UUID.randomUUID(), UUID.randomUUID(), date, LocalTime.NOON, date.atTime(LocalTime.NOON),
            100, listOf(70), isDone = true, hasBeenSentToHealth = false, globalId = UUID.randomUUID(),
        )
        val added = existing.copy(id = UUID.randomUUID())
        val rest = RestHistory(
            UUID.randomUUID(), existing.id, RestHistoryScope.INTRA_EXERCISE, setData = RestSetData(20, 0),
            startTime = null, endTime = null, restSetId = UUID.randomUUID(), order = 0u,
        )
        val addedRest = rest.copy(id = UUID.randomUUID(), workoutHistoryId = added.id)
        db.workoutHistoryDao().insertAll(existing)
        db.restHistoryDao().insert(rest)
        val proofs = db.withTransaction { HistorySyncSnapshot.load(db).proofs }
        val offer = IncrementalTransfer.offer(application, db)
        val store = WorkoutStore(birthDateYear = 1990, weightKg = 80.0, progressionPercentageAmount = 2.5)
        val backup = AppBackup(
            store, listOf(existing, added), emptyList(), emptyList(), emptyList(), emptyList(), emptyList(),
            RestHistories = listOf(rest, addedRest), ProfileId = profile, SyncSenderId = "phone", SyncGeneration = 2,
            PhoneCompletedHistoryIds = listOf(existing.id, added.id),
            PhoneCompletedHistorySamplelessDigests = proofs.mapValues { it.value.sampleless },
        ).withoutCompletedHeartRateSamples()
        val json = fromAppBackupToJSON(backup)
        val packet = requireNotNull(SharedStoreTransfer.incremental(json, store, fromJSONtoAppBackup(json), byteArrayOf(), offer))
        val body = SharedStoreTransfer.open(packet.bytes.inputStream())
        val delta = body.gzip.bufferedReader().use { fromJSONtoAppBackup(it) }
        assertEquals(listOf(added.id), delta.WorkoutHistories.map { it.id })
        assertEquals(listOf(addedRest.id), delta.RestHistories?.map { it.id })
        fun transfer(next: AppBackup): ByteArray {
            val request = DeltaReplay.request(profile)
            val reply = DeltaReplay.offerReply(request, offer)
            val inventory = DeltaReplay.resolveOffer(profile, reply)
            assertTrue(inventory.contentEquals(offer))
            val payload = fromAppBackupToJSON(next)
            return requireNotNull(SharedStoreTransfer.incremental(
                payload, store, fromJSONtoAppBackup(payload), byteArrayOf(), inventory, DeltaReplay.advertisedPacket(profile),
            )).bytes
        }
        val first = transfer(backup)
        assertEquals(delta, SharedStoreTransfer.open(first.inputStream(), profile).readBackup())
        val repeat = transfer(backup.copy(SyncGeneration = 3))
        assertTrue(repeat.size < first.size)
        val replay = SharedStoreTransfer.open(repeat.inputStream(), profile)
        assertEquals(delta.copy(SyncGeneration = 3), replay.readBackup())
        assertThrows(IllegalStateException::class.java) {
            SharedStoreTransfer.open(repeat.inputStream(), UUID.randomUUID().toString())
        }
        val corrupt = repeat.copyOf().apply { this[12] = 5 }
        assertThrows(IllegalArgumentException::class.java) { SharedStoreTransfer.open(corrupt.inputStream(), profile) }
        val edited = added.copy(duration = 101)
        val changed = transfer(backup.copy(WorkoutHistories = listOf(existing, edited), SyncGeneration = 4))
        assertTrue(changed.size > repeat.size)
        assertEquals(101, SharedStoreTransfer.open(changed.inputStream(), profile).readBackup().WorkoutHistories.single().duration)
        assertThrows(IllegalArgumentException::class.java) { SharedStoreTransfer.open(repeat.inputStream(), profile) }
        val refs = requireNotNull(replay.references)
        db.withTransaction {
            refs.verify(db, delta)
            val local = HistorySyncSnapshot.forMerge(db, delta)
            assertEquals(proofs, local.proofs)
            assertEquals(emptyList<WorkoutHistory>(), local.histories)
            assertEquals(emptyList<RestHistory>(), local.rests)
            mergeIncomingWorkoutHistory(db, delta, localSnapshot = local)
            refs.verify(db, delta)
        }
        assertEquals(listOf(70), db.workoutHistoryDao().getWorkoutHistoryById(existing.id)?.heartBeatRecords)
        assertEquals(2, db.restHistoryDao().getAll().size)
        db.restHistoryDao().insert(rest.copy(order = 3u))
        val failure = runCatching {
            db.withTransaction {
                db.workoutHistoryDao().update(added.copy(duration = 999))
                refs.verify(db, delta)
            }
        }.exceptionOrNull()
        assertEquals("Referenced session changed during transfer; retry with full snapshot", failure?.message)
        assertEquals(100, db.workoutHistoryDao().getWorkoutHistoryById(added.id)?.duration)
        val repaired = db.withTransaction { HistorySyncSnapshot.forMerge(db, delta) }
        assertEquals(2, repaired.proofs.size)
        assertNotEquals(proofs[existing.id.toString()], repaired.proofs[existing.id.toString()])
    }

    @Test fun proofsSurviveReopenAndTrackSameVersionEditsMovesAndRollback() = runBlocking {
        // Use Room's rollback journal: Android's native WAL bridge cannot open the
        // Robolectric auxiliary files on Windows.
        val application = RuntimeEnvironment.getApplication()
        shadowOf(application.getSystemService(ActivityManager::class.java)).setIsLowRamDevice(true)
        val profile = UUID.randomUUID().toString()
        fun database() = AppDatabase.getDatabase(application, profile)
        suspend fun snapshot() = database().withTransaction { HistorySyncSnapshot.load(database()) }
        val date = LocalDate.of(2026, 12, 14)
        val first = WorkoutHistory(
            UUID.randomUUID(), UUID.randomUUID(), date, LocalTime.NOON, date.atTime(LocalTime.NOON),
            100, listOf(70), isDone = true, hasBeenSentToHealth = false, globalId = UUID.randomUUID(),
        )
        val other = first.copy(id = UUID.randomUUID())
        database().workoutHistoryDao().insertAll(first, other)
        val child = RestHistory(
            UUID.randomUUID(), first.id, RestHistoryScope.INTRA_EXERCISE, setData = RestSetData(20, 0),
            startTime = null, endTime = null, restSetId = UUID.randomUUID(), order = 0u,
        )
        database().restHistoryDao().insert(child)
        val original = snapshot()
        assertEquals(0, original.reused)
        AppDatabase.closeInstance()
        assertEquals(2, snapshot().reused)
        database().restHistoryDao().insert(child.copy(workoutHistoryId = other.id))
        val moved = snapshot()
        assertEquals(0, moved.reused)
        for (id in original.proofs.keys) assertNotEquals(original.proofs[id], moved.proofs[id])
        database().workoutHistoryDao().update(first.copy(heartBeatRecords = listOf(90)))
        val changed = snapshot()
        assertEquals(1, changed.reused)
        assertNotEquals(moved.proofs[first.id.toString()], changed.proofs[first.id.toString()])
        try {
            database().withTransaction {
                database().workoutHistoryDao().update(first)
                error("rollback")
            }
        } catch (e: IllegalStateException) {
            assertEquals("rollback", e.message)
        }
        val restored = snapshot()
        assertEquals(2, restored.reused)
        assertEquals(changed.proofs, restored.proofs)
    }
}
