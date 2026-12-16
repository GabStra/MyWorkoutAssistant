package com.gabstra.myworkoutassistant.sync

import android.content.Context
import android.util.Log
import androidx.work.BackoffPolicy
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.gabstra.myworkoutassistant.shared.datalayer.DataLayerPaths
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.Wearable
import com.google.android.gms.wearable.CapabilityClient
import kotlinx.coroutines.CancellationException
import java.util.concurrent.TimeUnit

/** Periodic anti-entropy request; delivery never implies that history has been synchronized. */
class HistoryInventoryRequestWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result = try {
        val nodes = Tasks.await(Wearable.getNodeClient(applicationContext).connectedNodes, 15, TimeUnit.SECONDS)
        if (nodes.isEmpty()) Result.retry() else {
            val client = Wearable.getMessageClient(applicationContext)
            // Older phones cannot interpret the compact response protocol. Keep the existing
            // full-backup request for them or when capability discovery is inconclusive.
            val compactNodes = runCatching {
                Tasks.await(Wearable.getCapabilityClient(applicationContext).getCapability(
                    DataLayerPaths.HISTORY_INVENTORY_V2_CAPABILITY, CapabilityClient.FILTER_REACHABLE,
                ), 15, TimeUnit.SECONDS).nodes.mapTo(mutableSetOf()) { it.id }
            }.getOrDefault(emptySet())
            for (profile in Profiles.profiles(applicationContext)) {
                for (node in nodes) {
                    val path = if (node.id in compactNodes) DataLayerPaths.HISTORY_INVENTORY_CHECK_PATH
                        else DataLayerPaths.HISTORY_INVENTORY_REQUEST_PATH
                    Tasks.await(client.sendMessage(node.id, path,
                        profile.id.toByteArray(Charsets.UTF_8)), 15, TimeUnit.SECONDS)
                }
            }
            Result.success()
        }
    } catch (cancelled: CancellationException) {
        throw cancelled
    } catch (error: Exception) {
        Log.w("HistoryRecovery", "History inventory request remains pending", error)
        Result.retry()
    }

    companion object {
        fun schedule(context: Context) {
            val manager = WorkManager.getInstance(context.applicationContext)
            val once = OneTimeWorkRequestBuilder<HistoryInventoryRequestWorker>()
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS).build()
            manager.enqueueUniqueWork("history_inventory_initial", ExistingWorkPolicy.KEEP, once)
            val periodic = PeriodicWorkRequestBuilder<HistoryInventoryRequestWorker>(6, TimeUnit.HOURS)
                .setInitialDelay(6, TimeUnit.HOURS)
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS).build()
            manager.enqueueUniquePeriodicWork("history_inventory_periodic", ExistingPeriodicWorkPolicy.KEEP, periodic)
        }
    }
}
