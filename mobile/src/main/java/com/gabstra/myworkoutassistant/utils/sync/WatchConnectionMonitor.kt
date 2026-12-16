package com.gabstra.myworkoutassistant.utils.sync

import android.content.Context
import com.gabstra.myworkoutassistant.shared.datalayer.DataLayerPaths
import com.google.android.gms.wearable.CapabilityClient
import com.google.android.gms.wearable.CapabilityInfo
import com.google.android.gms.wearable.Wearable
import com.google.android.gms.wearable.Node
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import com.google.android.gms.tasks.Tasks

/**
 * Event-driven watch availability. The watch advertises [DataLayerPaths.WEAR_APP_CAPABILITY]
 * (via android_wear_capabilities), so a CapabilityClient listener fires the moment it
 * becomes reachable/unreachable — consumers read [watchReachable] instead of polling
 * connectedNodes only when a sync is already triggered.
 */
object WatchConnectionMonitor {
    private val _watchReachable = MutableStateFlow(false)
    private val _watchNames = MutableStateFlow<List<String>>(emptyList())

    val watchNames: StateFlow<List<String>> = _watchNames

    /** True when a Wear node advertising the sync capability is reachable. */
    val watchReachable: StateFlow<Boolean> = _watchReachable

    @Volatile
    private var installed = false

    /** False until the initial getCapability query resolved [watchReachable]. */
    @Volatile
    var isResolved = false
        private set

    private fun updateNodes(nodes: Set<Node>) {
        _watchNames.value = nodes.map { it.displayName.trim() }
            .filter { it.isNotEmpty() }
            .distinct()
            .sorted()
        _watchReachable.value = nodes.isNotEmpty()
    }

    fun install(context: Context) {
        if (installed) return
        installed = true
        val appContext = context.applicationContext
        val capabilityClient: CapabilityClient = Wearable.getCapabilityClient(appContext)

        capabilityClient.addListener(
            { info: CapabilityInfo ->
                isResolved = true
                updateNodes(info.nodes)
            },
            DataLayerPaths.WEAR_APP_CAPABILITY,
        )
        CoroutineScope(SupervisorJob() + Dispatchers.IO).launch {
            val nodes = try {
                Tasks.await(
                    capabilityClient.getCapability(
                        DataLayerPaths.WEAR_APP_CAPABILITY,
                        CapabilityClient.FILTER_REACHABLE,
                    ),
                ).nodes
            } catch (_: Exception) {
                emptySet()
            }
            updateNodes(nodes)
            isResolved = true
        }
    }
}
