package com.gabstra.myworkoutassistant.sync

import android.app.Application
import androidx.room.withTransaction
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.WorkoutSchedule
import java.util.UUID
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], application = Application::class)
class SyncRowChangesTest {
    @After fun close() = AppDatabase.closeInstance()

    @Test fun alarmQueueCommitsOnlyWithRelevantChanges() = runBlocking {
        val db = AppDatabase.getDatabase(RuntimeEnvironment.getApplication(), UUID.randomUUID().toString())
        val dao = db.workoutScheduleDao()
        val a = WorkoutSchedule(workoutId = UUID.randomUUID(), hour = 9, minute = 10, daysOfWeek = 1)
        val b = a.copy(id = UUID.randomUUID())
        dao.insertAll(a, b)
        fun pending() = db.openHelper.writableDatabase.query("SELECT id FROM sync_alarm_pending").use {
            buildSet { while (it.moveToNext()) add(it.getString(0)) }
        }
        try {
            db.withTransaction {
                applySchedules(db, emptyList(), active = true)
                error("rollback")
            }
        } catch (_: IllegalStateException) {
            assertEquals(setOf(a, b), dao.getAllSchedules().toSet())
            assertTrue(pending().isEmpty())
        }
        val renamed = a.copy(label = "updated")
        db.withTransaction { applySchedules(db, listOf(renamed, b), active = true) }
        assertTrue(pending().isEmpty())
        val sql = db.openHelper.writableDatabase
        sql.execSQL("""CREATE TRIGGER protect_equal BEFORE INSERT ON workout_schedule
            WHEN NEW.id = '${a.id}' BEGIN SELECT RAISE(ABORT, 'unexpected rewrite'); END""")
        db.withTransaction { applySchedules(db, listOf(renamed, b.copy(hour = 12)), active = true) }
        assertEquals(setOf(b.id.toString()), pending())
        db.withTransaction { applySchedules(db, emptyList(), active = true) }
        assertEquals(setOf(a.id.toString(), b.id.toString()), pending())
        assertTrue(dao.getAllSchedules().isEmpty())
    }
}
