package com.gabstra.myworkoutassistant.receivers

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log
import androidx.room.withTransaction
import com.gabstra.myworkoutassistant.MyApplication
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.shared.sync.HistorySyncSnapshot
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import com.gabstra.myworkoutassistant.scheduling.WorkoutAlarmScheduler

class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_MY_PACKAGE_REPLACED) {
            val app = context.applicationContext as? MyApplication
            // Best effort only. Process death rolls back the index; negotiation checks it again.
            app?.applicationScope?.launch(Dispatchers.IO) {
                val state = app.getSharedPreferences("workout_state", Context.MODE_PRIVATE)
                val profiles = Profiles.profiles(app)
                for (profile in profiles) {
                    if (state.getBoolean("isWorkoutInProgress", false)) break
                    if (!Profiles.hasStoredData(app, profile.id)) continue
                    try {
                        val db = AppDatabase.getDatabase(app, profile.id)
                        db.withTransaction { HistorySyncSnapshot.warm(db) }
                        Log.d("DataLayerSync", "History inventory ready after package replacement")
                    } catch (e: Exception) {
                        if (e is kotlinx.coroutines.CancellationException) throw e
                        Log.w("DataLayerSync", "Deferring proof rebuild to inventory request", e)
                    }
                }
                try {
                    WorkoutStoreRepository.prepareSyncStores(app, profiles.map { it.id }) {
                        state.getBoolean("isWorkoutInProgress", false)
                    }
                    Log.d("DataLayerSync", "Finished post-update store preparation")
                } catch (e: Exception) {
                    if (e is kotlinx.coroutines.CancellationException) throw e
                    Log.w("DataLayerSync", "Deferring store validation to sync", e)
                }
            }
        }
        when (intent.action) {
            Intent.ACTION_BOOT_COMPLETED,
            Intent.ACTION_DATE_CHANGED,
            Intent.ACTION_MY_PACKAGE_REPLACED,
            Intent.ACTION_TIMEZONE_CHANGED,
            Intent.ACTION_TIME_CHANGED -> {
                val scheduler = WorkoutAlarmScheduler(context)
                scheduler.rescheduleAllWorkouts()
            }
        }
    }
}
