package com.gabstra.myworkoutassistant.shared.datalayer

import android.content.Context

/** Which app/device owns a sync UI publication point. */
enum class SyncUiGateDevice {
    PHONE,
    WEAR,
}

/** Identity carried from production sync state into a gate record (never inferred by tests). */
data class SyncUiGateMetadata(
    val transactionId: String?,
    val profileName: String?,
)

data class SyncUiGateArmResult(
    val armed: Boolean,
    val detail: String,
)

/**
 * Test-only breakpoint hook at a real sync-UI publication point.
 *
 * Implementations live only in the debug variant. The release variant is a compile-time no-op,
 * so release builds cannot arm, hold, or write gate files.
 */
interface SyncUiGatePlatform {
    fun install(context: Context)

    fun arm(
        device: SyncUiGateDevice,
        runId: String,
        token: String,
        timeoutMillis: Long,
        phases: Set<SyncPhase>,
    ): SyncUiGateArmResult

    fun disarm(device: SyncUiGateDevice, runId: String?): Boolean

    /** Release exactly one run-scoped gate occurrence. */
    fun release(
        device: SyncUiGateDevice,
        runId: String,
        index: Int,
        token: String,
    ): Boolean

    fun isArmedFor(device: SyncUiGateDevice, phase: SyncPhase): Boolean

    /**
     * Called immediately after a phase is published to the real UI state. When armed this
     * records the publication and suspends until the harness releases the gate or the
     * configured timeout expires.
     */
    suspend fun holdAfterPublish(
        device: SyncUiGateDevice,
        phase: SyncPhase,
        metadata: SyncUiGateMetadata,
    ): Boolean

    /**
     * Used by completion dismissal owners so a gated COMPLETED screen is not torn down
     * before the harness can observe and release it.
     */
    suspend fun awaitPublishedPhaseRelease(device: SyncUiGateDevice, phase: SyncPhase): Boolean
}

/**
 * Process-wide entry point. The concrete platform is discovered from the variant source set so
 * debug code is completely absent from release builds (the fallback is a no-op).
 */
object SyncUiGateRuntime {
    private const val PLATFORM_CLASS =
        "com.gabstra.myworkoutassistant.shared.datalayer.SyncUiGatePlatformImpl"

    private val platform: SyncUiGatePlatform = runCatching {
        Class.forName(PLATFORM_CLASS).getDeclaredConstructor().newInstance() as SyncUiGatePlatform
    }.getOrElse { NoopSyncUiGatePlatform() }

    fun install(context: Context) = platform.install(context)

    fun arm(
        device: SyncUiGateDevice,
        runId: String,
        token: String,
        timeoutMillis: Long,
        phases: Set<SyncPhase>,
    ): SyncUiGateArmResult = platform.arm(device, runId, token, timeoutMillis, phases)

    fun disarm(device: SyncUiGateDevice, runId: String?): Boolean =
        platform.disarm(device, runId)

    fun release(
        device: SyncUiGateDevice,
        runId: String,
        index: Int,
        token: String,
    ): Boolean = platform.release(device, runId, index, token)

    fun isArmedFor(device: SyncUiGateDevice, phase: SyncPhase): Boolean =
        platform.isArmedFor(device, phase)

    suspend fun holdAfterPublish(
        device: SyncUiGateDevice,
        phase: SyncPhase,
        metadata: SyncUiGateMetadata,
    ): Boolean = platform.holdAfterPublish(device, phase, metadata)

    suspend fun awaitPublishedPhaseRelease(
        device: SyncUiGateDevice,
        phase: SyncPhase,
    ): Boolean = platform.awaitPublishedPhaseRelease(device, phase)
}

private class NoopSyncUiGatePlatform : SyncUiGatePlatform {
    override fun install(context: Context) = Unit

    override fun arm(
        device: SyncUiGateDevice,
        runId: String,
        token: String,
        timeoutMillis: Long,
        phases: Set<SyncPhase>,
    ) = SyncUiGateArmResult(false, "gate-disabled")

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
