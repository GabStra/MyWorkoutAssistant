package com.gabstra.myworkoutassistant

import android.app.Activity
import android.app.Application
import android.content.Intent
import android.os.Bundle
import android.util.Log
import com.gabstra.myworkoutassistant.data.WearLocalDateAdapter
import com.gabstra.myworkoutassistant.data.WearLocalDateTimeAdapter
import com.gabstra.myworkoutassistant.data.WearLocalTimeAdapter
import com.gabstra.myworkoutassistant.shared.ErrorLog
import com.gabstra.myworkoutassistant.shared.datalayer.SyncUiGateRuntime
import com.gabstra.myworkoutassistant.sync.HistoricalHistoryRecoveryQueue
import com.gabstra.myworkoutassistant.sync.HistoricalHistoryRecoveryWorker
import com.gabstra.myworkoutassistant.sync.HistoryInventoryRequestWorker
import com.gabstra.myworkoutassistant.sync.SensorSessionSyncWorker
import com.google.gson.GsonBuilder
import com.google.gson.reflect.TypeToken
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import java.io.File
import java.io.FileWriter
import java.io.PrintWriter
import java.io.StringWriter
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.concurrent.atomic.AtomicInteger

class MyApplication : Application() {
    
    private val errorLogFile: File by lazy {
        File(filesDir, "error_logs.json")
    }
    
    private val gson = GsonBuilder()
        .setPrettyPrinting()
        .registerTypeAdapter(LocalDate::class.java, WearLocalDateAdapter())
        .registerTypeAdapter(LocalTime::class.java, WearLocalTimeAdapter())
        .registerTypeAdapter(LocalDateTime::class.java, WearLocalDateTimeAdapter())
        .create()
    
    /** Single CoroutineExceptionHandler for the app. Must be attached to each root scope/launch; not global. */
    val coroutineExceptionHandler = CoroutineExceptionHandler { _, throwable ->
        Log.e(TAG, "Uncaught exception in coroutine", throwable)
        logErrorToFile("Coroutine", throwable)
    }
    val applicationScope by lazy {
        CoroutineScope(SupervisorJob() + Dispatchers.Default + coroutineExceptionHandler)
    }
    
    override fun onCreate() {
        super.onCreate()
        SyncUiGateRuntime.install(this)
        HistoryInventoryRequestWorker.schedule(this)
        SensorSessionSyncWorker.schedulePeriodicSweep(this)
        if (HistoricalHistoryRecoveryQueue.pending(this).isNotEmpty()) {
            HistoricalHistoryRecoveryWorker.enqueue(this)
        }
        registerActivityLifecycleCallbacks(object : ActivityLifecycleCallbacks {
            override fun onActivityResumed(activity: Activity) {
                resumedActivities.incrementAndGet()
                isInForeground = true
            }

            override fun onActivityPaused(activity: Activity) {
                val remaining = resumedActivities.decrementAndGet()
                if (remaining <= 0) {
                    resumedActivities.set(0)
                    isInForeground = false
                }
            }

            override fun onActivityCreated(activity: Activity, savedInstanceState: Bundle?) = Unit
            override fun onActivityStarted(activity: Activity) = Unit
            override fun onActivityStopped(activity: Activity) = Unit
            override fun onActivitySaveInstanceState(activity: Activity, outState: Bundle) = Unit
            override fun onActivityDestroyed(activity: Activity) = Unit
        })
        
        // Set up global uncaught exception handler
        val defaultHandler = Thread.getDefaultUncaughtExceptionHandler()
        
        Thread.setDefaultUncaughtExceptionHandler { thread, throwable ->
            Log.e(TAG, "Uncaught exception in thread: ${thread.name}", throwable)
            throwable.printStackTrace()
            logErrorToFile(thread.name, throwable)
            try {
                // Optional: save workout state here if needed
            } catch (e: Exception) {
                Log.e(TAG, "Error in exception handler", e)
            }
            defaultHandler?.uncaughtException(thread, throwable)
        }
        // CEH must be attached per root scope/launch (ViewModels, services, etc.); there is no process-wide CEH.
    }
    
    fun logErrorToFile(threadName: String, throwable: Throwable) {
        try {
            val errorLog = ErrorLog(
                timestamp = LocalDateTime.now(),
                threadName = threadName,
                exceptionType = throwable.javaClass.name,
                message = throwable.message ?: "No message",
                stackTrace = getStackTrace(throwable)
            )
            
            // Read existing logs
            val existingLogs = readErrorLogs()
            
            // Add new log (keep last 1000 errors to prevent file from growing too large)
            val updatedLogs = (existingLogs + errorLog).takeLast(1000)
            
            // Write back to file
            val jsonString = gson.toJson(updatedLogs)
            FileWriter(errorLogFile).use { writer ->
                writer.write(jsonString)
            }
            
            Log.d(TAG, "Error logged to file: ${errorLogFile.absolutePath}")
            
            // Send broadcast to trigger sync
            try {
                val intent = Intent(ERROR_LOGGED_ACTION).apply {
                    putExtra("error_count", updatedLogs.size)
                    setPackage(packageName)
                }
                sendBroadcast(intent)
            } catch (e: Exception) {
                Log.e(TAG, "Failed to send error logged broadcast", e)
            }
        } catch (e: Exception) {
            Log.e(TAG, "Failed to log error to file", e)
        }
    }
    
    companion object {
        private const val TAG = "MyApplication"
        const val ERROR_LOGGED_ACTION = "com.gabstra.myworkoutassistant.ERROR_LOGGED"
        private val resumedActivities = AtomicInteger(0)
        @Volatile private var isInForeground = false

        fun isAppInForeground(): Boolean = isInForeground
    }
    
    private fun readErrorLogs(): List<ErrorLog> {
        return try {
            if (errorLogFile.exists() && errorLogFile.length() > 0) {
                val jsonString = errorLogFile.readText()
                val type = object : TypeToken<List<ErrorLog>>() {}.type
                gson.fromJson<List<ErrorLog>>(jsonString, type) ?: emptyList()
            } else {
                emptyList()
            }
        } catch (e: Exception) {
            Log.e(TAG, "Failed to read error logs", e)
            emptyList()
        }
    }
    
    fun getErrorLogs(): List<ErrorLog> {
        return readErrorLogs()
    }
    
    fun clearErrorLogs() {
        try {
            if (errorLogFile.exists()) {
                errorLogFile.delete()
            }
        } catch (e: Exception) {
            Log.e(TAG, "Failed to clear error logs", e)
        }
    }
    
    private fun getStackTrace(throwable: Throwable): String {
        val sw = StringWriter()
        val pw = PrintWriter(sw)
        throwable.printStackTrace(pw)
        return sw.toString()
    }
}
