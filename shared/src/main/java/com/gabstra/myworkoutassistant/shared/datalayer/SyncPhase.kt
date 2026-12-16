package com.gabstra.myworkoutassistant.shared.datalayer

import java.util.concurrent.atomic.AtomicLong
import java.util.concurrent.atomic.AtomicReference
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

enum class SyncPhase {
    CONNECTING,
    TRANSFERRING,
    PROCESSING,
    COMPLETED,
    MOVEMENT_ERROR;

    companion object {
        /** Time to read the final confirmation after COMPLETED is published on either device. */
        const val COMPLETION_HOLD_MS = 2_500L
        const val PROGRESS_ANIMATION_MS = 100

        /**
         * Phases [StagedPhaseDisplay] can publish to the sync loader, in display order.
         * MOVEMENT_ERROR is published directly by the terminal error path, never staged, so it
         * is deliberately absent.
         */
        val STAGED_UI_PHASES: Set<SyncPhase> =
            setOf(
                SyncPhase.CONNECTING,
                SyncPhase.TRANSFERRING,
                SyncPhase.PROCESSING,
                SyncPhase.COMPLETED,
            )

        fun fromWireValue(value: String?): SyncPhase? =
            entries.firstOrNull { phase -> phase.name == value }
    }
}

data class SyncProgressUpdate(
    val phase: SyncPhase,
    val progress: Float,
    val displayAtMillis: Long? = null,
) {
    // Only peers that advertise scheduled progress receive the third field.
    fun toByteArray(): ByteArray {
        val value = "${phase.name}|${progress.coerceIn(0f, 1f)}"
        return (displayAtMillis?.let { "$value|$it" } ?: value).toByteArray(Charsets.UTF_8)
    }

    /** A late message or skewed wall clock must never delay data processing or freeze the UI. */
    fun presentationDelay(now: Long = System.currentTimeMillis()): Long {
        val remaining = (displayAtMillis ?: return 0L) - now
        return if (remaining in 1..PRESENTATION_LEAD_MS) remaining else 0L
    }

    companion object {
        // Pipeline two animation intervals, without adding a round trip or waiting per packet.
        const val PRESENTATION_LEAD_MS = 2L * SyncPhase.PROGRESS_ANIMATION_MS

        fun fromByteArray(bytes: ByteArray): SyncProgressUpdate? {
            val parts = bytes.toString(Charsets.UTF_8).split('|', limit = 3)
            if (parts.size < 2) return null
            val phase = SyncPhase.fromWireValue(parts[0]) ?: return null
            val progress = parts[1].toFloatOrNull()?.takeIf(Float::isFinite) ?: return null
            val displayAt = if (parts.size == 3) parts[2].toLongOrNull() ?: return null else null
            return SyncProgressUpdate(phase, progress.coerceIn(0f, 1f), displayAt)
        }
    }
}

/**
 * Gate operations used by [StagedPhaseDisplay]. Production delegates to [SyncUiGateRuntime];
 * focused tests substitute a fake so hold ownership and cancellation can be observed without an
 * Android device.
 */
internal interface StagedPhaseGate {
    fun isArmedFor(device: SyncUiGateDevice, phase: SyncPhase): Boolean

    suspend fun holdAfterPublish(
        device: SyncUiGateDevice,
        phase: SyncPhase,
        metadata: SyncUiGateMetadata,
    ): Boolean
}

private object RuntimeStagedPhaseGate : StagedPhaseGate {
    override fun isArmedFor(device: SyncUiGateDevice, phase: SyncPhase): Boolean =
        SyncUiGateRuntime.isArmedFor(device, phase)

    override suspend fun holdAfterPublish(
        device: SyncUiGateDevice,
        phase: SyncPhase,
        metadata: SyncUiGateMetadata,
    ): Boolean = SyncUiGateRuntime.holdAfterPublish(device, phase, metadata)
}

/**
 * Fast syncs blast through CONNECTING → TRANSFERRING → PROCESSING in milliseconds;
 * holding each phase on screen keeps the staged loader readable on both devices
 * and shows the same steps in the same order.
 *
 * When a debug-only [gateDevice] is armed, each published phase is followed by a run-scoped
 * gate hold. The hold runs in the same serialized publication job as the phase transition, so a
 * newer phase cannot replace the screen being observed. The normal ungated path takes no extra
 * job/lock path: [StagedPhaseGate.isArmedFor] is false and the hold is skipped.
 *
 * [show] returns the job (if any) that owns the publication of the requested phase. Dismissal
 * owners must await that job rather than looking up an unrelated gate record: a phase can be
 * published more than once per run (for example one COMPLETED per synced profile), and awaiting
 * the release of an older publication would tear down a newer screen while it is still gated.
 *
 * [cancel] owns every publication coroutine launched here — the active gate hold as well as any
 * phase queued behind it. Cancelling only the newest queued job would leave an older gate hold
 * suspended forever (an orphaned debug breakpoint) and let the queued chain resume after the
 * caller believed the screen was torn down. Cancelling a hold aborts it immediately; the harness
 * records the still-published gate as aborted evidence before disarming.
 */
class StagedPhaseDisplay(
    private val scope: CoroutineScope,
    private val minimumHoldMillis: Long = 800L,
    // The device originating this phase gives its peer one short delivery window.
    private val locallyAnnouncedPhase: SyncPhase? = null,
    private val gateDevice: SyncUiGateDevice? = null,
    private val gateMetadata: () -> SyncUiGateMetadata = { SyncUiGateMetadata(null, null) },
) {
    /** Swappable only from focused tests; production uses the debug-only runtime gate. */
    internal var gate: StagedPhaseGate = RuntimeStagedPhaseGate

    private var pending: Job? = null

    private val pendingPhase = AtomicReference<SyncPhase?>(null)

    @Volatile
    private var lastUiUpdateMillis = 0L

    /** The publication job currently paused at a test gate, if any. */
    @Volatile
    private var gateHoldJob: Job? = null

    /** Last phase actually passed to [publish]; same-phase progress is not a new publication. */
    @Volatile
    private var lastPublishedPhase: SyncPhase? = null

    /**
     * Every publication job launched by this display that has not completed yet, mapped to the
     * monotonic sequence number assigned when it was launched. Sequence order is publication
     * order, so the newest outstanding job always has the greatest value.
     */
    private val publicationLock = Any()
    private val publicationJobs = HashMap<Job, Long>()
    private val publicationSequence = AtomicLong()

    /**
     * Call on every UI update — including same-phase progress ticks — so a pending
     * phase switch waits for the currently displayed stage's full hold.
     */
    fun onUiUpdated() {
        lastUiUpdateMillis = System.currentTimeMillis()
    }

    /**
     * Requests that [phase] be published. Returns the job responsible for publishing [phase]
     * (including a debug gate hold), or null when the phase is already published with no live
     * hold. Callers that must not dismiss the screen early should `join()` the returned job.
     */
    fun show(
        phase: SyncPhase,
        currentPhase: SyncPhase?,
        metadata: SyncUiGateMetadata? = null,
        publish: (SyncPhase) -> Unit,
    ): Job? {
        val queuedPhase = pendingPhase.get()
        val queuedDiffers = queuedPhase != null && queuedPhase != phase
        // A request for the visible phase may actually belong *after* a still-queued earlier
        // phase: for example the second profile reports COMPLETED while the first profile's
        // COMPLETED is still on screen and PROCESSING is queued. Such a request is a real
        // transition and must be published after the queued phase, not collapsed into a
        // same-phase no-op that would swallow the newer stage.
        val supersedesQueuedPhase = queuedDiffers && queuedPhase.ordinal < phase.ordinal
        if (phase == currentPhase && !supersedesQueuedPhase) {
            val device = gateDevice
            val progressGateArmed = device != null && gate.isArmedFor(device, phase)
            if (queuedPhase == phase) {
                // A publication for this phase is already queued; it owns the upcoming display.
                onUiUpdated()
                return pending
            }
            if (queuedDiffers) {
                // The queued phase is later than this request; never regress the screen.
                onUiUpdated()
                return newestOutstandingPublication()
            }
            // A same-phase progress tick must not cancel the job that is deliberately paused at
            // the test gate (or a queued transition behind it); doing so would release the
            // breakpoint before the harness captured it.
            if ((gateHoldJob == null || pending !== gateHoldJob) && !progressGateArmed) {
                pending?.cancel()
                pending = null
                clearPendingPhaseIf(phase)
            }
            onUiUpdated()
            val gateFirstPublication = device != null &&
                lastPublishedPhase != phase &&
                progressGateArmed
            if (gateFirstPublication) {
                val publication = launchPublication {
                    clearPendingPhaseIf(phase)
                    publish(phase)
                    lastPublishedPhase = phase
                    gateHoldJob = coroutineContext[Job]
                    try {
                        gate.holdAfterPublish(device!!, phase, metadata ?: gateMetadata())
                    } finally {
                        if (gateHoldJob === coroutineContext[Job]) gateHoldJob = null
                    }
                }
                pending = publication
                return publication
            }
            publish(phase)
            lastPublishedPhase = phase
            // An in-flight hold for this already-published phase still owns the screen.
            return if (progressGateArmed) gateHoldJob else null
        }
        if (phase == pendingPhase.get()) {
            // Progress for a not-yet-visible phase must not postpone its first display, but the
            // queued publication job is still the one that will own the visible transition.
            return pending
        }
        val previous = pending
        val announcedAt = System.nanoTime()
        pendingPhase.set(phase)
        val publication = launchPublication {
            previous?.join()
            val hold = minimumHoldMillis - (System.currentTimeMillis() - lastUiUpdateMillis)
            // Follow-up CONNECTING is already triggered by the peer's receipt.
            val peerAnnounced = phase == SyncPhase.CONNECTING && currentPhase != null
            val delivery = if (phase == locallyAnnouncedPhase && !peerAnnounced) {
                SyncProgressUpdate.PRESENTATION_LEAD_MS - (System.nanoTime() - announcedAt) / 1_000_000L
            } else 0L
            delay(maxOf(hold, delivery))
            onUiUpdated()
            // A newer phase may already be queued behind this publication. Clearing the marker
            // unconditionally would erase that newer phase and let a following same-phase request
            // collapse into this job, swallowing the queued stage.
            clearPendingPhaseIf(phase)
            val device = gateDevice
            val gateArmed = device != null && gate.isArmedFor(device, phase)
            if (gateArmed) {
                gateHoldJob = coroutineContext[Job]
            }
            try {
                publish(phase)
                lastPublishedPhase = phase
                if (device != null && gateArmed) {
                    gate.holdAfterPublish(device, phase, metadata ?: gateMetadata())
                }
            } finally {
                if (gateArmed && gateHoldJob === coroutineContext[Job]) {
                    gateHoldJob = null
                }
            }
        }
        pending = publication
        return publication
    }

    /**
     * Monotonic identity of the newest publication requested through [show] so far. A dismissal
     * owner captures this and later calls [hasOutstandingPublicationNewerThan] to avoid tearing
     * down a stage whose publication arrived after the dismissal started.
     */
    fun latestPublicationToken(): Long = publicationSequence.get()

    /**
     * True when a publication newer than [token] was requested and is still queued, displaying,
     * or paused at a gate. A pending dismissal must not clear the screen while this is true:
     * the newer publication owns teardown.
     */
    fun hasOutstandingPublicationNewerThan(token: Long): Boolean =
        synchronized(publicationLock) { publicationJobs.values.any { it > token } }

    /** Clears the queued-phase marker only when [phase] still owns it. */
    private fun clearPendingPhaseIf(phase: SyncPhase) {
        pendingPhase.compareAndSet(phase, null)
    }

    /** The most recently launched publication that has not completed yet, if any. */
    private fun newestOutstandingPublication(): Job? = synchronized(publicationLock) {
        publicationJobs.maxByOrNull { it.value }?.key
    }

    /**
     * Stops every active and queued publication, including a job suspended at a debug gate.
     * Without this, a phase queued behind a gate hold would cancel only itself and leave the
     * older hold alive with no owner left to release or observe it.
     */
    fun cancel() {
        val jobsToCancel = synchronized(publicationLock) {
            val tracked = publicationJobs.keys.toMutableList()
            publicationJobs.clear()
            // Defensive: also cancel the fields if completion bookkeeping raced.
            gateHoldJob?.let { holdJob ->
                if (tracked.none { it === holdJob }) tracked += holdJob
            }
            pending?.let { queuedJob ->
                if (tracked.none { it === queuedJob }) tracked += queuedJob
            }
            tracked
        }
        jobsToCancel.forEach { it.cancel() }
        pending = null
        pendingPhase.set(null)
        gateHoldJob = null
        lastPublishedPhase = null
    }

    /**
     * Launches a tracked publication job. Registration happens before the job starts, so a
     * concurrent [cancel] can never miss a just-launched coroutine.
     */
    private fun launchPublication(block: suspend CoroutineScope.() -> Unit): Job {
        val job = scope.launch(start = CoroutineStart.LAZY) { block() }
        val sequence = publicationSequence.incrementAndGet()
        synchronized(publicationLock) { publicationJobs[job] = sequence }
        job.invokeOnCompletion {
            synchronized(publicationLock) { publicationJobs.remove(job) }
        }
        job.start()
        return job
    }
}
