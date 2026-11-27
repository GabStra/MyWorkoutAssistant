package com.gabstra.myworkoutassistant.shared.datalayer

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log

/**
 * Debug-only release control. The harness broadcasts one run-scoped index at a time; the receiver
 * validates the run, device and token before writing the release marker that the suspended
 * publication point is polling. This class is absent from release builds.
 */
class DebugSyncUiGateReleaseReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != ACTION) return
        val runId = intent.getStringExtra(EXTRA_RUN_ID) ?: return
        val device = intent.getStringExtra(EXTRA_DEVICE)
            ?.uppercase()
            ?.let { value -> runCatching { SyncUiGateDevice.valueOf(value) }.getOrNull() }
            ?: return
        val index = intent.getIntExtra(EXTRA_INDEX, -1)
        val token = intent.getStringExtra(EXTRA_TOKEN).orEmpty()
        SyncUiGateRuntime.install(context)
        val accepted = SyncUiGateRuntime.release(device, runId, index, token)
        Log.i(TAG, "SYNC_UI_GATE_RELEASE_RECEIVER run=$runId device=$device index=$index accepted=$accepted")
    }

    companion object {
        const val ACTION = "com.gabstra.myworkoutassistant.debug.SYNC_UI_GATE_RELEASE"
        const val EXTRA_RUN_ID = "run_id"
        const val EXTRA_DEVICE = "device"
        const val EXTRA_INDEX = "index"
        const val EXTRA_TOKEN = "token"
        private const val TAG = "SyncUiGate"
    }
}
