package com.gabstra.myworkoutassistant.shared.datalayer

import android.content.Context
import android.content.pm.ApplicationInfo
import android.os.SystemClock
import android.util.Log
import com.google.gson.Gson
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import java.io.File
import java.util.concurrent.atomic.AtomicInteger

/**
 * Debug-only gate implementation. Every entry point first proves the host app is debuggable, so
 * accidentally shipping this implementation in a non-debuggable build still cannot arm or hold.
 */
class SyncUiGatePlatformImpl : SyncUiGatePlatform {
    @Volatile
    private var appContext: Context? = null

    @Volatile
    private var cachedConfig: ActiveConfig? = null

    @Volatile
    private var cacheLoaded = false

    private val gateIndex = AtomicInteger(0)
    private val gson = Gson()

    private data class ActiveConfig(
        val runId: String,
        val device: String,
        val token: String,
        val timeoutMillis: Long,
        val phases: List<String>,
        val armedAtUtcMs: Long,
        val armedAtElapsedRealtimeMs: Long,
        val expiresAtUtcMs: Long,
    )

    private data class GateRecord(
        val runId: String,
        val device: String,
        val index: Int,
        val phase: String,
        val transactionId: String?,
        val profileName: String?,
        val publishedAtUtcMs: Long,
        val publishedAtElapsedRealtimeMs: Long,
        val armedAtUtcMs: Long,
    )

    private data class ReleaseRecord(
        val runId: String,
        val device: String,
        val index: Int,
        val releasedAtUtcMs: Long,
        val releasedAtElapsedRealtimeMs: Long,
        val source: String,
        val tokenValidated: Boolean,
    )

    override fun install(context: Context) {
        appContext = context.applicationContext
    }

    override fun arm(
        device: SyncUiGateDevice,
        runId: String,
        token: String,
        timeoutMillis: Long,
        phases: Set<SyncPhase>,
    ): SyncUiGateArmResult {
        val context = appContext ?: return SyncUiGateArmResult(false, "gate-not-installed")
        if (!isDebuggable(context)) {
            return SyncUiGateArmResult(false, "release-build-disabled")
        }
        if (!isSafeIdentifier(runId) || token.isBlank() || timeoutMillis <= 0L || phases.isEmpty()) {
            return SyncUiGateArmResult(false, "invalid-arm-arguments")
        }
        synchronized(gateIndex) {
            val directory = runDirectory(context, runId)
            if (!directory.mkdirs() && !directory.isDirectory) {
                return SyncUiGateArmResult(false, "run-directory-unavailable")
            }
            // Arming a run owns its directory: no stale gate or release records may survive.
            directory.listFiles()?.forEach { it.delete() }
            val now = System.currentTimeMillis()
            val config = ActiveConfig(
                runId = runId,
                device = device.name,
                token = token,
                timeoutMillis = timeoutMillis,
                phases = phases.map { it.name }.sorted(),
                armedAtUtcMs = now,
                armedAtElapsedRealtimeMs = SystemClock.elapsedRealtime(),
                expiresAtUtcMs = now + timeoutMillis + ARM_EXPIRY_GRACE_MILLIS,
            )
            writeAtomically(activeConfigFile(context), gson.toJson(config))
            cachedConfig = config
            cacheLoaded = true
            gateIndex.set(0)
            Log.i(TAG, "SYNC_UI_GATE_ARMED device=$device run=$runId timeout_ms=$timeoutMillis phases=${config.phases}")
            return SyncUiGateArmResult(true, "armed")
        }
    }

    override fun disarm(device: SyncUiGateDevice, runId: String?): Boolean {
        val context = appContext ?: return false
        synchronized(gateIndex) {
            val config = readActiveConfig(context)
            if (runId != null && config != null && config.runId != runId) {
                Log.w(TAG, "Refusing to disarm a different run: active=${config.runId} requested=$runId")
                return false
            }
            activeConfigFile(context).delete()
            // Invalidate the in-memory arm before the slower directory cleanup so an in-flight
            // hold aborts on its next poll instead of waiting for its original deadline.
            cachedConfig = null
            cacheLoaded = true
            if (runId != null && isSafeIdentifier(runId)) {
                runDirectory(context, runId).deleteRecursively()
            }
            gateIndex.set(0)
            Log.i(TAG, "SYNC_UI_GATE_DISARMED device=$device run=$runId")
            return true
        }
    }

    override fun release(
        device: SyncUiGateDevice,
        runId: String,
        index: Int,
        token: String,
    ): Boolean {
        val context = appContext ?: return false
        if (!isDebuggable(context) || index < 0) return false
        val config = readActiveConfig(context) ?: return false
        if (config.runId != runId || config.device != device.name) return false
        if (token.isBlank() || token != config.token) {
            Log.w(TAG, "Rejected gate release with blank or mismatched control token for run=$runId")
            return false
        }
        if (!config.phases.contains(SyncPhase.COMPLETED.name) && index == 0) {
            // Still valid; this guard only documents that any configured phase may be released.
        }
        return writeRelease(context, config, index, source = "harness", tokenValidated = true)
            .also { written ->
                Log.i(TAG, "SYNC_UI_GATE_RELEASE device=$device run=$runId index=$index accepted=$written")
            }
    }

    override fun isArmedFor(device: SyncUiGateDevice, phase: SyncPhase): Boolean {
        val context = appContext ?: return false
        if (!isDebuggable(context)) return false
        val config = readActiveConfig(context) ?: return false
        return config.device == device.name && config.phases.contains(phase.name)
    }

    override suspend fun holdAfterPublish(
        device: SyncUiGateDevice,
        phase: SyncPhase,
        metadata: SyncUiGateMetadata,
    ): Boolean = withContext(Dispatchers.IO) {
        val context = appContext ?: return@withContext false
        if (!isDebuggable(context)) return@withContext false
        val config = readActiveConfig(context) ?: return@withContext false
        if (config.device != device.name || !config.phases.contains(phase.name)) {
            return@withContext false
        }
        val index = nextGateIndex(context, config.runId)
        val record = GateRecord(
            runId = config.runId,
            device = device.name,
            index = index,
            phase = phase.name,
            transactionId = metadata.transactionId,
            profileName = metadata.profileName,
            publishedAtUtcMs = System.currentTimeMillis(),
            publishedAtElapsedRealtimeMs = SystemClock.elapsedRealtime(),
            armedAtUtcMs = config.armedAtUtcMs,
        )
        writeAtomically(gateRecordFile(context, config.runId, index), gson.toJson(record))
        Log.i(
            TAG,
            "SYNC_UI_GATE_REACHED run=${config.runId} device=$device index=$index phase=$phase " +
                "transaction=${metadata.transactionId} profile=${metadata.profileName} " +
                "published_at_utc_ms=${record.publishedAtUtcMs}",
        )
        val deadline = SystemClock.elapsedRealtime() + config.timeoutMillis
        while (true) {
            // Re-read the active config every poll so disarm or expiry aborts this hold
            // promptly instead of waiting for the hold's original deadline.
            if (readCurrentConfigFor(context, config, device, phase) == null) {
                Log.i(
                    TAG,
                    "SYNC_UI_GATE_ABORTED run=${config.runId} device=$device index=$index " +
                        "phase=$phase reason=disarmed-or-expired",
                )
                return@withContext false
            }
            if (readRelease(context, config.runId, index) != null) {
                Log.i(TAG, "SYNC_UI_GATE_RESUMED run=${config.runId} device=$device index=$index phase=$phase source=harness")
                return@withContext true
            }
            val remainingMillis = deadline - SystemClock.elapsedRealtime()
            if (remainingMillis <= 0L) break
            delay(minOf(GATE_POLL_MILLIS, remainingMillis))
        }
        val timeoutReleaseWritten = synchronized(gateIndex) {
            if (readCurrentConfigFor(context, config, device, phase) == null) {
                false
            } else {
                writeRelease(context, config, index, source = "timeout", tokenValidated = false)
                true
            }
        }
        if (!timeoutReleaseWritten) {
            Log.i(
                TAG,
                "SYNC_UI_GATE_TIMEOUT_SKIPPED run=${config.runId} device=$device index=$index " +
                    "phase=$phase reason=disarmed-or-expired",
            )
            return@withContext false
        }
        Log.w(
            TAG,
            "SYNC_UI_GATE_TIMEOUT run=${config.runId} device=$device index=$index phase=$phase " +
                "after_ms=${config.timeoutMillis}; continuing so the app cannot wedge",
        )
        false
    }

    override suspend fun awaitPublishedPhaseRelease(
        device: SyncUiGateDevice,
        phase: SyncPhase,
    ): Boolean = withContext(Dispatchers.IO) {
        val context = appContext ?: return@withContext false
        if (!isDebuggable(context)) return@withContext false
        val config = readActiveConfig(context) ?: return@withContext false
        if (config.device != device.name || !config.phases.contains(phase.name)) {
            return@withContext false
        }
        val deadline = SystemClock.elapsedRealtime() + config.timeoutMillis
        var published: GateRecord? = null
        while (published == null) {
            if (readCurrentConfigFor(context, config, device, phase) == null) {
                Log.i(
                    TAG,
                    "SYNC_UI_GATE_AWAIT_ABORTED run=${config.runId} device=$device phase=$phase " +
                        "reason=disarmed-or-expired",
                )
                return@withContext false
            }
            published = latestGateRecord(context, config, device, phase)
            if (published == null) {
                val remainingMillis = deadline - SystemClock.elapsedRealtime()
                if (remainingMillis <= 0L) break
                delay(minOf(GATE_POLL_MILLIS, remainingMillis))
            }
        }
        if (published == null) {
            Log.w(
                TAG,
                "SYNC_UI_GATE_AWAIT_PUBLISH_TIMEOUT run=${config.runId} device=$device phase=$phase",
            )
            return@withContext false
        }
        while (true) {
            if (readCurrentConfigFor(context, config, device, phase) == null) {
                Log.i(
                    TAG,
                    "SYNC_UI_GATE_AWAIT_ABORTED run=${config.runId} device=$device " +
                        "index=${published.index} phase=$phase reason=disarmed-or-expired",
                )
                return@withContext false
            }
            if (readRelease(context, config.runId, published.index) != null) {
                return@withContext true
            }
            val remainingMillis = deadline - SystemClock.elapsedRealtime()
            if (remainingMillis <= 0L) break
            delay(minOf(GATE_POLL_MILLIS, remainingMillis))
        }
        Log.w(
            TAG,
            "SYNC_UI_GATE_AWAIT_RELEASE_TIMEOUT run=${config.runId} device=$device index=${published.index} phase=$phase",
        )
        false
    }

    /**
     * Keep gate indexes monotonic even if the app process restarts during a run. The run
     * directory is the source of truth because arm() empties it before the run starts.
     */
    private fun nextGateIndex(context: Context, runId: String): Int {
        if (gateIndex.get() == 0) {
            val existingMax = runDirectory(context, runId).listFiles()
                ?.mapNotNull { file ->
                    GATE_RECORD_PATTERN.matchEntire(file.name)?.groupValues?.getOrNull(1)?.toIntOrNull()
                }
                ?.maxOrNull()
                ?: 0
            gateIndex.compareAndSet(0, existingMax)
        }
        return gateIndex.incrementAndGet()
    }

    private fun readActiveConfig(context: Context): ActiveConfig? = synchronized(gateIndex) {
        val now = System.currentTimeMillis()
        val cached = cachedConfig
        if (cacheLoaded) {
            if (cached == null) return@synchronized null
            if (cached.expiresAtUtcMs > now) return@synchronized cached
            // The cached config can outlive its expiry in a long-lived debug process. Drop it
            // on every read so an abandoned arm cannot keep gating after the documented window.
            activeConfigFile(context).delete()
            cachedConfig = null
            return@synchronized null
        }
        val file = activeConfigFile(context)
        if (!file.isFile) {
            cachedConfig = null
            cacheLoaded = true
            return@synchronized null
        }
        val config = runCatching {
            gson.fromJson(file.readText(), ActiveConfig::class.java)
        }.getOrNull()?.takeIf { it.expiresAtUtcMs > now }
        if (config == null) {
            // A harness that died without disarming must not gate a later production run.
            file.delete()
        }
        cachedConfig = config
        cacheLoaded = true
        config
    }

    /**
     * Returns the current config only when it still represents the exact arm generation that
     * started this hold. A disarm, expiry, or re-arm therefore ends the hold on the next poll.
     */
    private fun readCurrentConfigFor(
        context: Context,
        expected: ActiveConfig,
        device: SyncUiGateDevice,
        phase: SyncPhase,
    ): ActiveConfig? {
        val current = readActiveConfig(context) ?: return null
        val sameArmGeneration = current.runId == expected.runId &&
            current.armedAtUtcMs == expected.armedAtUtcMs &&
            current.armedAtElapsedRealtimeMs == expected.armedAtElapsedRealtimeMs
        if (!sameArmGeneration) return null
        if (current.device != device.name || !current.phases.contains(phase.name)) return null
        return current
    }

    private fun writeRelease(
        context: Context,
        config: ActiveConfig,
        index: Int,
        source: String,
        tokenValidated: Boolean,
    ): Boolean = synchronized(gateIndex) {
        val record = ReleaseRecord(
            runId = config.runId,
            device = config.device,
            index = index,
            releasedAtUtcMs = System.currentTimeMillis(),
            releasedAtElapsedRealtimeMs = SystemClock.elapsedRealtime(),
            source = source,
            tokenValidated = tokenValidated,
        )
        val file = releaseRecordFile(context, config.runId, index)
        if (file.exists()) return@synchronized true
        writeAtomically(file, gson.toJson(record))
        true
    }

    private fun readRelease(context: Context, runId: String, index: Int): ReleaseRecord? {
        val file = releaseRecordFile(context, runId, index)
        if (!file.isFile) return null
        return runCatching { gson.fromJson(file.readText(), ReleaseRecord::class.java) }.getOrNull()
    }

    private fun latestGateRecord(
        context: Context,
        config: ActiveConfig,
        device: SyncUiGateDevice,
        phase: SyncPhase,
    ): GateRecord? {
        val directory = runDirectory(context, config.runId)
        val records = directory.listFiles()
            ?.filter { it.isFile && GATE_RECORD_PATTERN.matches(it.name) }
            ?.mapNotNull { file ->
                runCatching { gson.fromJson(file.readText(), GateRecord::class.java) }.getOrNull()
            }
            ?.filter {
                it.device == device.name &&
                    it.phase == phase.name &&
                    it.armedAtUtcMs == config.armedAtUtcMs
            }
            ?: return null
        return records.maxByOrNull { it.index }
    }

    private fun activeConfigFile(context: Context): File =
        File(File(context.filesDir, SYNC_UI_GATE_DIR), ACTIVE_CONFIG_FILE)

    private fun runDirectory(context: Context, runId: String): File =
        File(File(context.filesDir, SYNC_UI_GATE_DIR), "run-$runId")

    private fun gateRecordFile(context: Context, runId: String, index: Int): File =
        File(runDirectory(context, runId), "gate-%06d.json".format(index))

    private fun releaseRecordFile(context: Context, runId: String, index: Int): File =
        File(runDirectory(context, runId), "release-%06d.json".format(index))

    private fun writeAtomically(file: File, content: String) {
        file.parentFile?.mkdirs()
        val temporary = File(file.parentFile, ".${file.name}.tmp")
        temporary.writeText(content)
        if (!temporary.renameTo(file)) {
            file.delete()
            check(temporary.renameTo(file)) { "Could not publish gate file ${file.name}" }
        }
    }

    private fun isDebuggable(context: Context): Boolean =
        (context.applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE) != 0

    private fun isSafeIdentifier(value: String): Boolean =
        value.isNotBlank() && value.length <= 64 && value.all { it.isLetterOrDigit() || it == '_' || it == '-' }

    private companion object {
        const val TAG = "SyncUiGate"
        const val SYNC_UI_GATE_DIR = "sync_ui_gate"
        const val ACTIVE_CONFIG_FILE = "active.json"
        const val GATE_POLL_MILLIS = 50L
        const val ARM_EXPIRY_GRACE_MILLIS = 10L * 60L * 1000L
        val GATE_RECORD_PATTERN = Regex("gate-\\d{6}\\.json")
    }
}
