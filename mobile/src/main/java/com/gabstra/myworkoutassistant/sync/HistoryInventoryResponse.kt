package com.gabstra.myworkoutassistant.sync

import android.content.Context
import android.util.Log
import android.net.Uri
import com.gabstra.myworkoutassistant.shared.compressString
import com.gabstra.myworkoutassistant.shared.datalayer.DataLayerPaths
import com.gabstra.myworkoutassistant.shared.datalayer.WATCH_INSTALL_ID_KEY
import com.gabstra.myworkoutassistant.shared.profile.UserProfile
import com.gabstra.myworkoutassistant.shared.sync.HistoryInventorySnapshot
import com.gabstra.myworkoutassistant.shared.sync.PhoneToWearContentDigest
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.Wearable
import com.google.android.gms.wearable.DataMapItem
import com.google.gson.Gson
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.withContext
import java.util.concurrent.TimeUnit

/** A WearableListenerService may be unbound immediately after its callback returns. */
internal val historyInventoryResponseScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

/** Sends only inventory when this particular watch already confirmed the exact phone payload. */
internal suspend fun sendConfirmedHistoryInventory(context: Context, profile: UserProfile, nodeId: String): Boolean =
    withContext(Dispatchers.IO) {
        val nodes = Tasks.await(Wearable.getNodeClient(context).connectedNodes, 15, TimeUnit.SECONDS)
        if (nodes.none { it.id == nodeId }) {
            Log.d("HistoryRecovery", "Skipping compact inventory for profile=${profile.id}: node=$nodeId not connected")
            return@withContext false
        }
        val uri = Uri.Builder().scheme("wear").authority(nodeId).path(DataLayerPaths.WATCH_IDENTITY_PATH).build()
        val identityItems = Tasks.await(Wearable.getDataClient(context).getDataItems(uri), 15, TimeUnit.SECONDS)
        val installId = identityItems.asSequence()
            .map { DataMapItem.fromDataItem(it).dataMap.getString(WATCH_INSTALL_ID_KEY) }
            .firstOrNull { !it.isNullOrBlank() } ?: run {
            Log.d("HistoryRecovery", "Skipping compact inventory for profile=${profile.id}: missing watch install id for node=$nodeId")
            return@withContext false
        }
        val payload = buildPhoneProfileSyncPayload(
            context, profile, isManualSync = false, runAttemptCount = 0,
            captureGeneration = false, includeExerciseMovements = true,
        ).appBackup
        val compactDigest = PhoneToWearContentDigest.of(payload)
        val confirmationStore = ProfileSyncConfirmationStore.forContext(context)
        val confirmed = isAnyProfileDigestConfirmed(
            confirmationStore = confirmationStore,
            nodeId = nodeId,
            installId = installId,
            profileId = profile.id,
            compactDigest = compactDigest,
            fullDigestProvider = {
                runCatching {
                    buildPhoneProfileSyncPayload(
                        context, profile, isManualSync = true, runAttemptCount = 0,
                        captureGeneration = false, includeExerciseMovements = true,
                    ).let { full -> PhoneToWearContentDigest.of(full.appBackup) }
                }.getOrNull()
            },
        )
        if (!confirmed) {
            Log.d("HistoryRecovery", "Compact inventory not confirmed for profile=${profile.id} node=$nodeId; falling back to backup sync")
            return@withContext false
        }
        val snapshot = HistoryInventorySnapshot(
            profileId = profile.id,
            completedDigests = payload.PhoneCompletedHistoryDigests ?: return@withContext false,
            deletedIds = payload.PhoneDeletedHistoryIds?.map { it.toString() } ?: return@withContext false,
            samplelessDigests = payload.PhoneCompletedHistorySamplelessDigests,
            sampleComponents = payload.PhoneCompletedHistorySampleComponents,
        )
        val bytes = compressString(Gson().toJson(snapshot))
        // MessageClient has a bounded payload; preserve compatibility for large histories.
        if (bytes.size > 64 * 1024) {
            Log.d("HistoryRecovery", "Compact inventory exceeds 64KB for profile=${profile.id} bytes=${bytes.size}; falling back to backup sync")
            return@withContext false
        }
        Tasks.await(Wearable.getMessageClient(context).sendMessage(
            nodeId, DataLayerPaths.HISTORY_INVENTORY_RESPONSE_PATH, bytes,
        ), 15, TimeUnit.SECONDS)
        Log.d("HistoryRecovery", "Sent compact history inventory profile=${profile.id} bytes=${bytes.size}")
        true
    }
