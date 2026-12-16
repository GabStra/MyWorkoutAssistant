package com.gabstra.myworkoutassistant.sync

import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.WorkoutSchedule
import java.util.UUID

internal data class RowChanges<T>(val removed: Set<UUID>, val changed: List<T>)

internal fun <T> rowChanges(before: List<T>, after: List<T>, id: (T) -> UUID): RowChanges<T> {
    val existing = before.associateBy(id)
    val desired = after.mapTo(hashSetOf(), id)
    require(desired.size == after.size) { "Duplicate row identity" }
    return RowChanges(existing.keys - desired, after.filter { existing[id(it)] != it })
}

// Alarm intents carry just the schedule id; labels and workout details are read on delivery.
private fun WorkoutSchedule.alarmTiming() = takeIf {
    isEnabled && (specificDate?.let { !hasExecuted } ?: (daysOfWeek > 0))
}?.let { listOf(hour, minute, specificDate, if (specificDate == null) daysOfWeek else 0) }

internal suspend fun applySchedules(db: AppDatabase, schedules: List<WorkoutSchedule>, active: Boolean) {
    val sql = db.openHelper.writableDatabase
    check(sql.inTransaction())
    val dao = db.workoutScheduleDao()
    val before = dao.getAllSchedules()
    val changes = rowChanges(before, schedules) { it.id }
    changes.removed.forEach { dao.deleteById(it) }
    if (changes.changed.isNotEmpty()) dao.insertAll(*changes.changed.toTypedArray())
    if (!active) return

    // Persist the alarm work atomically with the changed rows. A crash before delivery
    // leaves the work for the next sync or system reschedule, not a false clean receipt.
    val previous = before.associateBy { it.id }
    val affected = changes.changed.filter { previous[it.id]?.alarmTiming() != it.alarmTiming() }
    for (id in changes.removed + affected.map { it.id }) {
        sql.execSQL("INSERT OR REPLACE INTO sync_alarm_pending VALUES (?, ?)",
            arrayOf(id.toString(), UUID.randomUUID().toString()))
    }
}
