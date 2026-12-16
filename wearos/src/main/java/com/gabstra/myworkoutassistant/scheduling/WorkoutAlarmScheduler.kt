package com.gabstra.myworkoutassistant.scheduling

import android.annotation.SuppressLint
import android.app.AlarmManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import androidx.core.net.toUri
import com.gabstra.myworkoutassistant.MyApplication
import com.gabstra.myworkoutassistant.receivers.WorkoutAlarmReceiver
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.WorkoutSchedule
import kotlin.coroutines.EmptyCoroutineContext
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import java.util.Calendar
import java.util.UUID

class WorkoutAlarmScheduler(private val context: Context) {
    private val alarmManager = context.getSystemService(Context.ALARM_SERVICE) as AlarmManager
    private val appCeh get() = (context.applicationContext as? MyApplication)?.coroutineExceptionHandler ?: EmptyCoroutineContext
    private val scope = CoroutineScope(Dispatchers.IO + appCeh)


    private fun getWorkoutSchedulePendingIntent(schedule: WorkoutSchedule, flags: Int) =
        alarmIntent(schedule.id, flags)

    private fun alarmIntent(id: UUID, flags: Int): PendingIntent? {
        val intent = Intent(context, WorkoutAlarmReceiver::class.java).apply {
            data = "myworkout://alarm/$id".toUri()
            putExtra("SCHEDULE_ID", id.toString())
        }
        return PendingIntent.getBroadcast(
            context,
            0,
            intent,
            flags
        )
    }

    @SuppressLint("ScheduleExactAlarm")
    fun scheduleWorkout(schedule: WorkoutSchedule) {
        if (schedule.specificDate == null && schedule.daysOfWeek <= 0) {
            return
        }

        val pendingIntent = getWorkoutSchedulePendingIntent(schedule,PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)!!

        // Calculate next alarm time
        val calendar = Calendar.getInstance().apply {
            set(Calendar.HOUR_OF_DAY, schedule.hour)
            set(Calendar.MINUTE, schedule.minute)
            set(Calendar.SECOND, 0)
            set(Calendar.MILLISECOND, 0)
            
            // If the time is in the past, add a day
            if (timeInMillis <= System.currentTimeMillis()) {
                add(Calendar.DAY_OF_YEAR, 1)
            }
            
            // If specific date is set, use that instead
            schedule.specificDate?.let {
                set(Calendar.YEAR, it.year)
                set(Calendar.MONTH, it.monthValue - 1)
                set(Calendar.DAY_OF_MONTH, it.dayOfMonth)
                
                // If specific date is in the past, don't schedule
                if (timeInMillis <= System.currentTimeMillis()) {
                    return
                }
            }
            
            // If days of week are specified, find the next valid day
            if (schedule.daysOfWeek > 0 && schedule.specificDate == null) {
                var daysAdded = 0
                var dayFound = false
                
                while (!dayFound && daysAdded < 7) {
                    val dayOfWeek = get(Calendar.DAY_OF_WEEK) - 1 // Convert to 0-based (0 = Sunday)
                    val isDayEnabled = (schedule.daysOfWeek and (1 shl dayOfWeek)) != 0
                    
                    if (isDayEnabled) {
                        dayFound = true
                    } else {
                        add(Calendar.DAY_OF_YEAR, 1)
                        daysAdded++
                    }
                }
            }
        }

        val alarmClockInfo = AlarmManager.AlarmClockInfo(
            calendar.timeInMillis,
            pendingIntent
        )
        alarmManager.setAlarmClock(alarmClockInfo, pendingIntent)
    }

    fun cancelSchedule(schedule: WorkoutSchedule) {
        val pendingIntent = getWorkoutSchedulePendingIntent(schedule,PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)!!
        alarmManager.cancel(pendingIntent)
    }
    
    suspend fun reconcilePending(database: AppDatabase) {
        if (database !== AppDatabase.getDatabase(context)) return
        val sql = database.openHelper.writableDatabase
        val pending = sql.query("SELECT id,token FROM sync_alarm_pending").use { rows ->
            buildMap { while (rows.moveToNext()) put(UUID.fromString(rows.getString(0)), rows.getString(1)) }
        }
        if (pending.isEmpty()) return
        val active = database.workoutScheduleDao().getActiveSchedules().associateBy { it.id }
        for ((id, token) in pending) {
            if (database !== AppDatabase.getDatabase(context)) return
            alarmIntent(id, PendingIntent.FLAG_NO_CREATE or PendingIntent.FLAG_IMMUTABLE)?.let { alarmManager.cancel(it) }
            if (alarmManager.canScheduleExactAlarms()) active[id]?.let(::scheduleWorkout)
            sql.execSQL("DELETE FROM sync_alarm_pending WHERE id=? AND token=?", arrayOf(id.toString(), token))
        }
    }

    fun rescheduleAllWorkouts() {
        if(!alarmManager.canScheduleExactAlarms()) return

        scope.launch {
            val database = AppDatabase.getDatabase(context)
            reconcilePending(database)
            val schedules = database.workoutScheduleDao().getActiveSchedules()
            
            schedules.forEach { schedule ->
                cancelSchedule(schedule)
                scheduleWorkout(schedule)
            }
        }
    }
}
