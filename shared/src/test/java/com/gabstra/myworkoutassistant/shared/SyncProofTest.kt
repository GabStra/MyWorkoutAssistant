package com.gabstra.myworkoutassistant.shared

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.shared.sync.SyncProof
import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [30])
class SyncProofTest {
    @Test
    fun onlyMatchingProfilesCanSkipTheTransferAfterOneProfileChanges() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val first = Profiles.activeProfileId(context)
        val second = Profiles.create(context, "Second").id
        WorkoutStoreRepository.sharedFile(context).writeText("{}")
        for (id in listOf(first, second)) {
            Profiles.directory(context, id).mkdirs()
            File(Profiles.directory(context, id), "workout_store.json").writeText("{}")
            val marker = requireNotNull(SyncProof.begin(context, id))
            val receipt = SyncProof.Receipt(id, "sender", 1, "digest", "tx-$id", "watch")
            SyncProof.finish(context, receipt, "peer", requireNotNull(SyncProof.files(context, id)), marker)
        }
        fun capture() = requireNotNull(SyncProof.manifest(context) { _, _ -> true })
        val before = capture()
        check(before.fullyMatches(before.wire))
        AppDatabase.getDatabase(context, first).openHelper.writableDatabase
            .execSQL("INSERT OR REPLACE INTO retired_sync_sender VALUES ('old')")
        val after = capture()
        assertEquals(setOf(second), after.matchingProfiles(before.wire))
        assertEquals(setOf(second), before.matchingProfiles(after.wire))
        assertEquals(setOf(second), after.matchingProfiles(after.wire))
        check(!after.fullyMatches(after.wire))
        assertEquals(emptySet<String>(), after.matchingProfiles(null))
        assertEquals(emptySet<String>(), after.matchingProfiles("legacy"))
        WorkoutStoreRepository.sharedFile(context).writeText("changed")
        assertNull(SyncProof.manifest(context) { _, _ -> true })
    }

    @Test
    fun onlyStableAppliedSnapshotsSurviveFileChangesAndCommittedWrites() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        context.applicationInfo.sourceDir = "/installed/app.apk"
        val id = Profiles.activeProfileId(context)
        val db = AppDatabase.getDatabase(context, id).openHelper.writableDatabase
        Profiles.directory(context, id).mkdirs()
        File(Profiles.directory(context, id), "workout_store.json").writeText("{}")
        WorkoutStoreRepository.sharedFile(context).writeText("{}")
        val movement = File(context.filesDir, "exercise_movements/test.json.gz")
        movement.parentFile!!.mkdirs()
        movement.writeText("one")
        val receipt = SyncProof.Receipt(id, "sender", 1, "digest", "transaction", "watch")
        val files = requireNotNull(SyncProof.files(context, id))
        fun manifest() = SyncProof.manifest(context) { r, node -> r == receipt && node == "peer" }
        fun edit() = db.execSQL("INSERT OR REPLACE INTO retired_sync_sender VALUES ('old')")
        val stale = requireNotNull(SyncProof.begin(context, id))
        edit()
        SyncProof.finish(context, receipt, "peer", files, stale)
        assertNull(manifest())
        val marker = requireNotNull(SyncProof.begin(context, id))
        SyncProof.finish(context, receipt, "peer", files, marker)
        val confirmed = manifest()
        assertNotNull(confirmed)
        context.applicationInfo.sourceDir = "/updated/base.apk"
        assertEquals(confirmed, manifest())
        assertNull(SyncProof.manifest(context) { _, _ -> false })
        movement.writeText("two")
        assertNull(manifest())
        movement.writeText("one")
        db.beginTransaction()
        try { edit() } finally { db.endTransaction() }
        assertEquals(confirmed, manifest())
        edit()
        assertNull(manifest())
        val fresh = requireNotNull(SyncProof.begin(context, id))
        SyncProof.finish(context, receipt, "peer", files, fresh)
        assertEquals(confirmed, manifest())
        check(File(context.noBackupFilesDir, "sync-installation-v1").delete())
        assertNull(manifest())
    }
}
