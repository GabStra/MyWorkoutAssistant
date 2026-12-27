package com.gabstra.myworkoutassistant.data

import android.content.Context
import androidx.annotation.StringRes
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.gabstra.myworkoutassistant.MyApplication
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.shared.ExternalHeartRateConfig
import com.gabstra.myworkoutassistant.shared.HeartRateSource
import kotlin.coroutines.EmptyCoroutineContext
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

internal const val HEART_RATE_RECOVERY_TICK_MS = 5_000L
internal const val HEART_RATE_STALE_AFTER_MS = 20_000L
internal const val HEART_RATE_RETRY_BASE_DELAY_MS = 5_000L
internal const val HEART_RATE_RETRY_MAX_DELAY_MS = 60_000L

internal enum class HeartRateRecoveryAction { None, DropStaleLink, RetryConnection }

/** Decides whether a paired HR link needs recovery; retries only after a first successful connect. */
internal fun planHeartRateRecovery(
    connectionState: ExternalHeartRateConnectionState,
    hasEverConnectedThisSession: Boolean,
    heartRateIdleMs: Long?,
    hasReceivedSampleThisSession: Boolean,
    retryDue: Boolean,
): HeartRateRecoveryAction = when {
    // A previously streaming strap must resume after reconnect. Do not repeatedly rescan
    // a strap that never broadcast this session (e.g. WHOOP with Broadcast HR off).
    connectionState.isReady &&
        hasReceivedSampleThisSession &&
        heartRateIdleMs != null &&
        heartRateIdleMs > HEART_RATE_STALE_AFTER_MS -> HeartRateRecoveryAction.DropStaleLink

    connectionState is ExternalHeartRateConnectionState.Error &&
        hasEverConnectedThisSession &&
        retryDue -> HeartRateRecoveryAction.RetryConnection

    else -> HeartRateRecoveryAction.None
}

sealed class ExternalHeartRateConnectionState {
    data object Idle : ExternalHeartRateConnectionState()
    data class Connecting(val source: HeartRateSource, val message: String) :
        ExternalHeartRateConnectionState()

    data class Connected(
        val source: HeartRateSource,
        val message: String,
        val deviceLabel: String? = null,
    ) : ExternalHeartRateConnectionState()

    data class Streaming(
        val source: HeartRateSource,
        val message: String,
        val deviceLabel: String? = null,
    ) : ExternalHeartRateConnectionState()

    data class MissingConfiguration(val source: HeartRateSource, val message: String) :
        ExternalHeartRateConnectionState()

    data class Error(val source: HeartRateSource, val message: String) :
        ExternalHeartRateConnectionState()

    data class Skipped(val source: HeartRateSource, val message: String) :
        ExternalHeartRateConnectionState()
}

val ExternalHeartRateConnectionState.isReady: Boolean
    get() = this is ExternalHeartRateConnectionState.Connected ||
        this is ExternalHeartRateConnectionState.Streaming

data class ExternalHrSample(val bpm: Int, val rrMs: List<Int>)

interface ExternalHeartRateDeviceController {
    val source: HeartRateSource
    val connectionState: StateFlow<ExternalHeartRateConnectionState>
    val hrBpm: StateFlow<Int?>
    /** Strap battery, percent; null when the device doesn't report it. */
    val batteryPercent: StateFlow<Int?>
    /** Most recent beat-to-beat intervals from the strap, ms; empty when unsupported. */
    val rrMs: StateFlow<List<Int>>
    /** One emission per strap notification, so nothing is quantised to the UI tick. */
    val samples: SharedFlow<ExternalHrSample>
    val hasBeenInitialized: StateFlow<Boolean>
    val isSkippedForSession: StateFlow<Boolean>
    val hasEverConnectedThisSession: StateFlow<Boolean>

    fun initialize(context: Context, config: ExternalHeartRateConfig?)
    fun connectToDevice()
    fun retryConnection()
    fun skipConnectionForSession()
    fun disconnectFromDevice()
    /**
     * Releases the device and the controller's own scope when it is owned outside a
     * ViewModelStore, such as by the freeform recording service.
     */
    fun close() = disconnectFromDevice()
    fun foregroundEntered() = Unit
}

abstract class BaseExternalHeartRateViewModel(
    final override val source: HeartRateSource,
    private val nowMs: () -> Long = { System.nanoTime() / 1_000_000 },
) : ViewModel(), ExternalHeartRateDeviceController {
    protected var applicationContext: Context? = null
    protected var currentConfig: ExternalHeartRateConfig? = null

    private var releaseInProgress = false
    private var connectionAttemptId = 0L
    private var heartRateIdleSinceMs = 0L
    private val receivedSampleThisSession = MutableStateFlow(false)
    private var nextRetryAtMs = 0L
    private var retryDelayMs = HEART_RATE_RETRY_BASE_DELAY_MS

    protected val appCeh
        get() = (applicationContext as? MyApplication)?.coroutineExceptionHandler ?: EmptyCoroutineContext

    private val _connectionState =
        MutableStateFlow<ExternalHeartRateConnectionState>(ExternalHeartRateConnectionState.Idle)
    final override val connectionState = _connectionState.asStateFlow()

    private val _hrBpm = MutableStateFlow<Int?>(null)
    final override val hrBpm = _hrBpm.asStateFlow()

    private val _batteryPercent = MutableStateFlow<Int?>(null)
    final override val batteryPercent = _batteryPercent.asStateFlow()

    protected fun publishBatteryPercent(percent: Int?) {
        _batteryPercent.value = percent?.takeIf { it in 0..100 }
    }

    private val _rrMs = MutableStateFlow<List<Int>>(emptyList())
    final override val rrMs = _rrMs.asStateFlow()

    private val _samples = MutableSharedFlow<ExternalHrSample>(
        extraBufferCapacity = 8,
        onBufferOverflow = kotlinx.coroutines.channels.BufferOverflow.DROP_OLDEST,
    )
    final override val samples = _samples.asSharedFlow()

    private val _hasBeenInitialized = MutableStateFlow(false)
    final override val hasBeenInitialized = _hasBeenInitialized.asStateFlow()

    private val _isSkippedForSession = MutableStateFlow(false)
    final override val isSkippedForSession = _isSkippedForSession.asStateFlow()

    private val _hasEverConnectedThisSession = MutableStateFlow(false)
    final override val hasEverConnectedThisSession = _hasEverConnectedThisSession.asStateFlow()

    private enum class RecoveryWatch { OFF, SIGNAL, RETRY }

    init {
        viewModelScope.launch(appCeh) {
            combine(_connectionState, _hasEverConnectedThisSession, receivedSampleThisSession) {
                    state, connected, received ->
                when {
                    state.isReady && received -> RecoveryWatch.SIGNAL
                    state is ExternalHeartRateConnectionState.Error && connected -> RecoveryWatch.RETRY
                    else -> RecoveryWatch.OFF
                }
            }.distinctUntilChanged().collectLatest { watch ->
                if (watch == RecoveryWatch.OFF) return@collectLatest
                while (true) {
                    delay(nextRecoveryCheckMs(watch))
                    evaluateConnectionRecovery()
                }
            }
        }
    }

    private fun nextRecoveryCheckMs(watch: RecoveryWatch): Long {
        val now = nowMs()
        val tick = HEART_RATE_RECOVERY_TICK_MS
        if (watch == RecoveryWatch.RETRY) {
            // Respect backoff exactly. For a newly failed link use the next shared tick.
            return if (nextRetryAtMs > now) nextRetryAtMs - now else tick - Math.floorMod(now, tick)
        }

        // Healthy straps normally report many times per window. Wake together on the
        // last five-second boundary before expiry, then only at expiry if still silent.
        val expiry = heartRateIdleSinceMs + HEART_RATE_STALE_AFTER_MS + 1
        val aligned = expiry - Math.floorMod(expiry, tick)
        return if (aligned > now) aligned - now else (expiry - now).coerceAtLeast(1L)
    }

    protected val isSessionSkipped: Boolean
        get() = _isSkippedForSession.value

    protected val isReleaseInProgress: Boolean
        get() = releaseInProgress

    /** Resolves a user-facing status message; an empty string if the context is gone. */
    protected fun hrMessage(@StringRes resId: Int, vararg formatArgs: Any): String =
        applicationContext?.getString(resId, *formatArgs).orEmpty()

    final override fun initialize(context: Context, config: ExternalHeartRateConfig?) {
        connectionAttemptId++
        releaseDeviceConnection()
        applicationContext = context.applicationContext
        currentConfig = config
        _hasBeenInitialized.value = true
        _isSkippedForSession.value = false
        _hasEverConnectedThisSession.value = false
        _hrBpm.value = null
        resetRecoverySchedule()

        if (!hasUsableConfig(config)) {
            _connectionState.value = ExternalHeartRateConnectionState.MissingConfiguration(
                source = source,
                message = hrMessage(R.string.wear_hr_configure_source_first, source.displayName())
            )
            return
        }

        onInitialize(config!!)
        _connectionState.value = ExternalHeartRateConnectionState.Idle
    }

    protected open fun onInitialize(config: ExternalHeartRateConfig) = Unit

    final override fun connectToDevice() {
        if (isSessionSkipped) {
            return
        }

        // Already connected/connecting: re-issuing connect on a live link is what makes the
        // link drop on every screen wake.
        val state = _connectionState.value
        if (state.isReady || state is ExternalHeartRateConnectionState.Connecting) {
            return
        }

        val config = currentConfig
        if (!hasUsableConfig(config)) {
            _connectionState.value = ExternalHeartRateConnectionState.MissingConfiguration(
                source = source,
                message = hrMessage(R.string.wear_hr_configure_source_first, source.displayName())
            )
            return
        }

        // A failed subscription does not necessarily disconnect its transport. Reconnecting
        // that still-live transport can be a no-op (and never deliver feature-ready again).
        // All providers must release the failed attempt before constructing a replacement.
        if (state is ExternalHeartRateConnectionState.Error) {
            releaseDeviceConnection()
            _hrBpm.value = null
            _rrMs.value = emptyList()
        }

        val attemptId = ++connectionAttemptId
        connectToConfiguredDevice(config!!)
        viewModelScope.launch(appCeh) {
            delay(CONNECTION_TIMEOUT_MS)
            if (
                attemptId == connectionAttemptId &&
                !isSessionSkipped &&
                _connectionState.value is ExternalHeartRateConnectionState.Connecting
            ) {
                releaseDeviceConnection()
                _connectionState.value = ExternalHeartRateConnectionState.Error(
                    source = source,
                    message = hrMessage(R.string.wear_hr_couldnt_connect_label, source.displayName()),
                )
            }
        }
    }

    final override fun retryConnection() {
        _isSkippedForSession.value = false
        connectToDevice()
    }

    final override fun skipConnectionForSession() {
        connectionAttemptId++
        _isSkippedForSession.value = true
        _hrBpm.value = null
        resetRecoverySchedule()
        releaseDeviceConnection()
        _connectionState.value = ExternalHeartRateConnectionState.Skipped(
            source = source,
            message = hrMessage(R.string.wear_hr_source_skipped, source.displayName())
        )
    }

    final override fun disconnectFromDevice() {
        connectionAttemptId++
        val skipped = isSessionSkipped
        resetRecoverySchedule()
        releaseDeviceConnection()
        _hrBpm.value = null
        _rrMs.value = emptyList()
        _connectionState.value = if (skipped) {
            ExternalHeartRateConnectionState.Skipped(
                source = source,
                message = hrMessage(R.string.wear_hr_source_skipped, source.displayName())
            )
        } else {
            ExternalHeartRateConnectionState.Idle
        }
    }

    final override fun close() {
        connectionAttemptId++
        releaseDeviceConnection()
        applicationContext = null
        currentConfig = null
        viewModelScope.cancel()
    }

    protected fun publishRrIntervals(ms: List<Int>) {
        _rrMs.value = ms
    }

    protected fun publishHeartRate(bpm: Int?) {
        if (bpm != null) {
            heartRateIdleSinceMs = nowMs()
            receivedSampleThisSession.value = true
            retryDelayMs = HEART_RATE_RETRY_BASE_DELAY_MS
        }
        _hrBpm.value = bpm
        if (bpm != null) _samples.tryEmit(ExternalHrSample(bpm, _rrMs.value))
    }

    private fun evaluateConnectionRecovery() {
        if (isReleaseInProgress || isSessionSkipped || !hasUsableConfig(currentConfig)) {
            return
        }
        val now = nowMs()
        val idleMs = heartRateIdleSinceMs
            .takeIf { it != 0L }
            ?.let { now - it }
        when (
            planHeartRateRecovery(
                connectionState = _connectionState.value,
                hasEverConnectedThisSession = _hasEverConnectedThisSession.value,
                heartRateIdleMs = idleMs,
                hasReceivedSampleThisSession = receivedSampleThisSession.value,
                retryDue = now >= nextRetryAtMs,
            )
        ) {
            HeartRateRecoveryAction.None -> Unit

            HeartRateRecoveryAction.DropStaleLink -> {
                // Link is up but the device stopped producing samples: tear it down so the
                // retry below rebuilds it instead of streaming silence for the rest of the set.
                releaseDeviceConnection()
                heartRateIdleSinceMs = 0L
                scheduleNextRetry(now)
                _connectionState.value = ExternalHeartRateConnectionState.Error(
                    source = source,
                    message = hrMessage(R.string.wear_hr_lost_signal, source.displayName()),
                )
            }

            HeartRateRecoveryAction.RetryConnection -> {
                scheduleNextRetry(now)
                connectToDevice()
            }
        }
    }

    private fun scheduleNextRetry(now: Long) {
        nextRetryAtMs = now + retryDelayMs
        retryDelayMs = minOf(retryDelayMs * 2, HEART_RATE_RETRY_MAX_DELAY_MS)
    }

    private fun resetRecoverySchedule() {
        heartRateIdleSinceMs = 0L
        receivedSampleThisSession.value = false
        nextRetryAtMs = 0L
        retryDelayMs = HEART_RATE_RETRY_BASE_DELAY_MS
    }

    protected fun publishConnectionState(state: ExternalHeartRateConnectionState) {
        if (!isSessionSkipped || state is ExternalHeartRateConnectionState.Skipped) {
            // Start the grace period on link-up, not during scanning. This also covers
            // SDK-managed reconnects which bypass connectToDevice().
            if (state.isReady && !_connectionState.value.isReady) {
                heartRateIdleSinceMs = nowMs()
            }
            _connectionState.value = state
        }
    }

    protected fun markConnectedThisSession() {
        _hasEverConnectedThisSession.value = true
    }

    private fun releaseDeviceConnection() {
        releaseInProgress = true
        _batteryPercent.value = null
        try {
            releaseDeviceResources()
        } finally {
            releaseInProgress = false
        }
    }

    protected abstract fun hasUsableConfig(config: ExternalHeartRateConfig?): Boolean
    protected abstract fun connectToConfiguredDevice(config: ExternalHeartRateConfig)
    protected abstract fun releaseDeviceResources()

    override fun onCleared() {
        connectionAttemptId++
        releaseDeviceConnection()
    }

    private companion object {
        const val CONNECTION_TIMEOUT_MS = 15_000L
    }
}
