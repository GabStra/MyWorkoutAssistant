package com.gabstra.myworkoutassistant.shared.datalayer

import android.content.Context

/**
 * Release-build gate implementation: no files, no holds, no receiver. The debug implementation
 * with the same class name is only compiled into the debug variant.
 */
class SyncUiGatePlatformImpl : SyncUiGatePlatform {
    override fun install(context: Context) = Unit

    override fun arm(
        device: SyncUiGateDevice,
        runId: String,
        token: String,
        timeoutMillis: Long,
        phases: Set<SyncPhase>,
    ) = SyncUiGateArmResult(false, "release-build-disabled")

    override fun disarm(device: SyncUiGateDevice, runId: String?) = false

    override fun release(
        device: SyncUiGateDevice,
        runId: String,
        index: Int,
        token: String,
    ) = false

    override fun isArmedFor(device: SyncUiGateDevice, phase: SyncPhase) = false

    override suspend fun holdAfterPublish(
        device: SyncUiGateDevice,
        phase: SyncPhase,
        metadata: SyncUiGateMetadata,
    ) = false

    override suspend fun awaitPublishedPhaseRelease(
        device: SyncUiGateDevice,
        phase: SyncPhase,
    ) = false
}
