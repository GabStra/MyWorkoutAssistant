package com.gabstra.myworkoutassistant.shared.workout.timer

import android.content.Context
import android.os.SystemClock
import com.gabstra.myworkoutassistant.shared.R
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import java.util.UUID

fun formatTimerNotificationStatus(
    context: Context,
    timerUiState: WorkoutTimerService.TimerUiState?,
): String? {
    timerUiState ?: return null
    val totalSeconds = timerUiState.displaySeconds.coerceAtLeast(0)
    val hours = totalSeconds / 3600
    val minutes = (totalSeconds % 3600) / 60
    val seconds = totalSeconds % 60
    val formattedTime = if (hours > 0) {
        "$hours:${minutes.toString().padStart(2, '0')}:${seconds.toString().padStart(2, '0')}"
    } else {
        "${minutes.toString().padStart(2, '0')}:${seconds.toString().padStart(2, '0')}"
    }
    val (runningRes, pausedRes) = when (timerUiState.timerType) {
        WorkoutTimerService.TimerType.REST ->
            R.string.timer_notification_rest_running to R.string.timer_notification_rest_paused
        WorkoutTimerService.TimerType.TIMED_DURATION_SET ->
            R.string.timer_notification_set_running to R.string.timer_notification_set_paused
        WorkoutTimerService.TimerType.ENDURANCE_SET ->
            R.string.timer_notification_set_elapsed_running to
                R.string.timer_notification_set_elapsed_paused
        WorkoutTimerService.TimerType.SUPERSET_CAP ->
            R.string.timer_notification_time_left_running to
                R.string.timer_notification_time_left_paused
        WorkoutTimerService.TimerType.SUPERSET_ROUND_CADENCE ->
            R.string.timer_notification_round_running to R.string.timer_notification_round_paused
    }
    val statusRes = if (timerUiState.isRunning) runningRes else pausedRes
    return context.getString(statusRes, formattedTime)
}

/**
 * Service that manages workout timers independently of composable lifecycle.
 * Updates state.currentSetData.endTimer continuously so ExerciseIndicator
 * can show progress even when the set screen composable is not visible.
 */
class WorkoutTimerService(
    private val viewModelScope: CoroutineScope,
    private val onTimerProgressChanged: (() -> Unit)? = null,
    private val monotonicNowMs: () -> Long = { SystemClock.elapsedRealtime() }
) {
    enum class TimerType {
        ENDURANCE_SET,
        TIMED_DURATION_SET,
        REST,
        SUPERSET_CAP,
        SUPERSET_ROUND_CADENCE
    }

    data class TimerUiState(
        val setId: UUID,
        val timerType: TimerType,
        val displaySeconds: Int,
        val displayMillis: Int,
        val startValue: Int,
        val isRunning: Boolean
    )

    data class TimerCallbacks(
        val onTimerEnd: () -> Unit,
        val onTimerEnabled: () -> Unit,
        val onTimerDisabled: () -> Unit
    )

    private data class ActiveTimer(
        val setState: WorkoutState.Set? = null,
        val restState: WorkoutState.Rest? = null,
        val callbacks: TimerCallbacks,
        val type: TimerType,
        var baseRealtimeMs: Long,
        var baseElapsedMs: Long,
        // Container-level timers (superset cap / round cadence) have no WorkoutState;
        // setId in the maps is the superset id and this is their full duration in ms.
        val containerTotalMs: Long = 0L
    )

    private companion object {
        const val SUBSECOND_INTERVAL_MS = 200L
    }

    private val activeTimers = mutableMapOf<UUID, ActiveTimer>()
    private val pausedTimers = mutableMapOf<UUID, Long>()
    private val _timerUiStates = MutableStateFlow<Map<UUID, TimerUiState>>(emptyMap())
    val timerUiStates: StateFlow<Map<UUID, TimerUiState>> = _timerUiStates.asStateFlow()
    private var updateJob: Job? = null
    // Individual pause timestamps use this same frozen clock, so overlapping
    // individual and workout pauses are accounted for exactly once.
    private var globalPausedAtMs: Long? = null

    /**
     * Timers registered while the workout is paused start their clock at the pause instant so
     * the resume compensation below does not push their base time into the future.
     */
    private fun timerBaseRealtimeMs(): Long = globalPausedAtMs ?: monotonicNowMs()

    fun timerUiState(setId: UUID): Flow<TimerUiState?> {
        return timerUiStates.map { it[setId] }.distinctUntilChanged()
    }

    /**
     * Register a timer to be tracked and updated by the service.
     * The timer must have state.startTime set before calling this.
     */
    fun registerTimer(
        state: WorkoutState.Set,
        callbacks: TimerCallbacks
    ) {
        val setData = state.currentSetData
        val isEndurance = setData is EnduranceSetData

        if (state.startTime == null) {
            // Timer hasn't started yet, don't register
            return
        }

        val initialElapsedMs = when (setData) {
            is EnduranceSetData -> setData.elapsedMillisForEnduranceTimer().toLong()
            is TimedDurationSetData -> (setData.startTimer - setData.endTimer).coerceAtLeast(0).toLong()
            else -> 0L
        }

        activeTimers[state.set.id] = ActiveTimer(
            setState = state,
            callbacks = callbacks,
            type = if (isEndurance) TimerType.ENDURANCE_SET else TimerType.TIMED_DURATION_SET,
            baseRealtimeMs = timerBaseRealtimeMs(),
            baseElapsedMs = initialElapsedMs
        )
        publishTimerUiState(state.set.id)
        reschedule()

        // Call onTimerEnabled when registering
        callbacks.onTimerEnabled()
    }

    /**
     * Register a rest timer to be tracked and updated by the service.
     * The timer must have state.startTime set before calling this.
     */
    fun registerTimer(
        state: WorkoutState.Rest,
        callbacks: TimerCallbacks
    ) {
        val setData = state.currentSetData as? RestSetData ?: return
        if (state.awaitingRepeatChoice || state.startTime == null || setData.endTimer <= 0) {
            // Timer hasn't started yet or is already completed.
            return
        }

        val initialElapsedMs = ((setData.startTimer - setData.endTimer).coerceAtLeast(0) * 1000L)

        activeTimers[state.set.id] = ActiveTimer(
            restState = state,
            callbacks = callbacks,
            type = TimerType.REST,
            baseRealtimeMs = timerBaseRealtimeMs(),
            baseElapsedMs = initialElapsedMs
        )
        publishTimerUiState(state.set.id)
        reschedule()

        callbacks.onTimerEnabled()
    }

    /**
     * Register a superset time-cap countdown keyed by superset id.
     * Fires [TimerCallbacks.onTimerEnd] once when the cap expires, then unregisters.
     */
    fun registerSupersetCapTimer(
        supersetId: UUID,
        capSeconds: Int,
        callbacks: TimerCallbacks
    ) {
        require(capSeconds > 0) { "Cap must be positive" }
        activeTimers[supersetId] = ActiveTimer(
            callbacks = callbacks,
            type = TimerType.SUPERSET_CAP,
            containerTotalMs = capSeconds * 1000L,
            baseRealtimeMs = timerBaseRealtimeMs(),
            baseElapsedMs = 0L
        )
        publishTimerUiState(supersetId)
        reschedule()
        callbacks.onTimerEnabled()
    }

    /**
     * Register a repeating round-cadence timer keyed by superset id.
     * Fires [TimerCallbacks.onTimerEnd] at every round boundary and restarts the
     * round clock automatically; runs until [unregisterTimer] is called.
     */
    fun registerSupersetCadenceTimer(
        supersetId: UUID,
        roundDurationSeconds: Int,
        callbacks: TimerCallbacks
    ) {
        require(roundDurationSeconds > 0) { "Round duration must be positive" }
        activeTimers[supersetId] = ActiveTimer(
            callbacks = callbacks,
            type = TimerType.SUPERSET_ROUND_CADENCE,
            containerTotalMs = roundDurationSeconds * 1000L,
            baseRealtimeMs = timerBaseRealtimeMs(),
            baseElapsedMs = 0L
        )
        publishTimerUiState(supersetId)
        reschedule()
        callbacks.onTimerEnabled()
    }

    /**
     * Unregister a timer (e.g., when set is completed or stopped).
     */
    fun unregisterTimer(setId: UUID) {
        val timer = activeTimers.remove(setId)
        pausedTimers.remove(setId)
        clearTimerUiState(setId)
        timer?.callbacks?.onTimerDisabled()

        reschedule()
    }

    /**
     * Unregister all timers (e.g., when workout ends).
     */
    fun unregisterAll() {
        activeTimers.values.forEach { it.callbacks.onTimerDisabled() }
        activeTimers.clear()
        pausedTimers.clear()
        _timerUiStates.value = emptyMap()
        updateJob?.cancel()
        updateJob = null
    }

    /**
     * Unregister every timer except the given ids. Used when a container timer
     * force-advances past states whose per-set timers would otherwise fire stale
     * auto-advances.
     */
    fun unregisterAllExcept(keepIds: Set<UUID>) {
        activeTimers.keys.filter { it !in keepIds }.forEach { unregisterTimer(it) }
    }

    /**
     * Check if a timer is currently registered.
     */
    fun isTimerRegistered(setId: UUID): Boolean {
        return activeTimers.containsKey(setId)
    }

    /**
     * Pause an active timer without unregistering it.
     * Keeps the timer state registered and preserves callbacks.
     */
    fun pauseTimer(setId: UUID) {
        if (!activeTimers.containsKey(setId)) return
        if (pausedTimers.containsKey(setId)) return
        pausedTimers[setId] = timerBaseRealtimeMs()
        publishTimerUiState(setId)
        reschedule()
    }

    /**
     * Resume a previously paused timer and compensate baseRealtime
     * so elapsed/remaining values continue from the paused position.
     */
    fun resumeTimer(setId: UUID) {
        val pausedAtMs = pausedTimers.remove(setId) ?: return
        val timer = activeTimers[setId] ?: return
        val pausedDurationMs = (timerBaseRealtimeMs() - pausedAtMs).coerceAtLeast(0L)

        timer.baseRealtimeMs += pausedDurationMs
        publishTimerUiState(setId)
        reschedule()
    }

    /**
     * Freeze active timers when app moves to background.
     */
    fun pauseForBackground() {
        // Keep timers running while backgrounded for workout UX consistency.
    }

    /**
     * Resume timers after app returns to foreground.
     */
    fun resumeFromBackground() {
        // No compensation needed because timers are not paused in background.
    }

    fun setWorkoutPaused(paused: Boolean) {
        if (paused == (globalPausedAtMs != null)) return
        val now = monotonicNowMs()
        if (paused) {
            globalPausedAtMs = now
        } else {
            val duration = (now - checkNotNull(globalPausedAtMs)).coerceAtLeast(0L)
            activeTimers.values.forEach { it.baseRealtimeMs += duration }
            pausedTimers.entries.forEach { it.setValue(it.value + duration) }
            globalPausedAtMs = null
        }
        activeTimers.keys.toList().forEach(::publishTimerUiState)
        reschedule()
    }

    // Use the last published value, not just now % 1000: a delayed dispatcher must
    // process an overdue transition rather than sleep through another whole second.
    private fun nextDeadlineMs(timer: ActiveTimer, now: Long): Long {
        val origin = timer.baseRealtimeMs - timer.baseElapsedMs
        return when (timer.type) {
            TimerType.REST -> {
                val data = timer.restState?.currentSetData as? RestSetData ?: return Long.MAX_VALUE
                origin + (data.startTimer - data.endTimer + 1L) * 1000L
            }
            TimerType.ENDURANCE_SET -> {
                val data = timer.setState?.currentSetData as? EnduranceSetData ?: return Long.MAX_VALUE
                val nextSecond = (data.endTimer / 1000L + 1) * 1000L
                val autoStop = (timer.setState.set as? EnduranceSet)?.autoStop == true
                origin + if (autoStop) minOf(nextSecond, data.startTimer.toLong()) else nextSecond
            }
            TimerType.TIMED_DURATION_SET -> {
                val data = timer.setState?.currentSetData as? TimedDurationSetData ?: return Long.MAX_VALUE
                val finish = origin + data.startTimer
                // Countdown uses floor(remaining / 1000). Preserve the first 200 ms
                // tick strictly below each displayed second, skipping unchanged ticks.
                val boundary = finish - data.endTimer / 1000L * 1000L
                val ticks = (boundary - timer.baseRealtimeMs) / SUBSECOND_INTERVAL_MS + 1
                minOf(finish, timer.baseRealtimeMs + ticks * SUBSECOND_INTERVAL_MS)
            }
            // Container consumers use displayMillis to decide round holds, not just text.
            TimerType.SUPERSET_CAP, TimerType.SUPERSET_ROUND_CADENCE ->
                minOf(origin + timer.containerTotalMs, now + SUBSECOND_INTERVAL_MS)
        }
    }

    private fun reschedule() {
        updateJob?.cancel()
        updateJob = null
        if (globalPausedAtMs != null || activeTimers.isEmpty()) return
        updateJob = viewModelScope.launch {
            while (isActive) {
                val now = monotonicNowMs()
                var deadline = Long.MAX_VALUE
                activeTimers.forEach { (id, timer) ->
                    if (id !in pausedTimers) deadline = minOf(deadline, nextDeadlineMs(timer, now))
                }
                if (deadline == Long.MAX_VALUE) break
                delay((deadline - now).coerceAtLeast(1L))
                if (!isActive) break
                val updateNowMs = monotonicNowMs()

                // Update all active timers
                val timersToRemove = mutableListOf<UUID>()
                val roundBoundaries = mutableListOf<UUID>()
                activeTimers.forEach { (timerId, timer) ->
                    if (pausedTimers.containsKey(timerId)) {
                        return@forEach
                    }

                    val completed = updateTimerProgress(timer, nowMs = updateNowMs)
                    publishTimerUiState(timerId)
                    if (completed) {
                        if (timer.type == TimerType.SUPERSET_ROUND_CADENCE) {
                            // Repeating timer: restart the round clock and signal the boundary.
                            timer.baseRealtimeMs = updateNowMs
                            timer.baseElapsedMs = 0L
                            roundBoundaries.add(timerId)
                        } else {
                            timersToRemove.add(timerId)
                        }
                    }
                }

                // Signal repeating round boundaries without tearing the timer down
                roundBoundaries.forEach { timerId ->
                    activeTimers[timerId]?.callbacks?.onTimerEnd?.invoke()
                }

                // Remove completed timers
                timersToRemove.forEach { setId ->
                    val timer = activeTimers.remove(setId)
                    pausedTimers.remove(setId)
                    clearTimerUiState(setId)
                    timer?.callbacks?.onTimerEnd?.invoke()
                    timer?.callbacks?.onTimerDisabled?.invoke()
                }

                // Stop loop if no active timers
                if (activeTimers.isEmpty()) {
                    break
                }
            }
        }
    }

    /**
     * Update timer progress for a single timer.
     * @return true if timer completed, false otherwise
     */
    private fun updateTimerProgress(timer: ActiveTimer, nowMs: Long): Boolean {
        val elapsedMs = (timer.baseElapsedMs + (nowMs - timer.baseRealtimeMs)).coerceAtLeast(0L)

        when (timer.type) {
            TimerType.ENDURANCE_SET -> {
                val state = timer.setState ?: return false
                val set = state.set as? EnduranceSet ?: return false
                val setData = state.currentSetData as? EnduranceSetData ?: return false
                val nextElapsedMillis = elapsedMs.coerceIn(0L, Int.MAX_VALUE.toLong()).toInt()
                val reachedTarget = nextElapsedMillis >= setData.startTimer

                if (reachedTarget && set.autoStop) {
                    val completedData = setData.copy(
                        endTimer = setData.startTimer,
                        hasBeenExecuted = true
                    )
                    if (completedData != setData) {
                        state.currentSetData = completedData
                        onTimerProgressChanged?.invoke()
                    }
                    return true
                }

                val previousSeconds = (setData.endTimer / 1000).coerceAtLeast(0)
                val nextSeconds = (nextElapsedMillis / 1000).coerceAtLeast(0)

                // Endurance sets only need whole-second UI updates, but non-auto-stop sets
                // must keep accruing elapsed time after the programmed target.
                if (setData.endTimer != nextElapsedMillis && nextSeconds != previousSeconds) {
                    state.currentSetData = setData.copy(endTimer = nextElapsedMillis)
                    onTimerProgressChanged?.invoke()
                }
                return false
            }

            TimerType.TIMED_DURATION_SET -> {
                val state = timer.setState ?: return false
                val currentSetData = state.currentSetData
                // TimedDurationSet: count down from startTimer
                val setData = currentSetData as? TimedDurationSetData ?: return false
                val remainingMillis = (setData.startTimer.toLong() - elapsedMs).coerceAtLeast(0L).toInt()
                val previousSeconds = (setData.endTimer / 1000).coerceAtLeast(0)
                val nextSeconds = (remainingMillis / 1000).coerceAtLeast(0)

                // Only update if value changed to avoid unnecessary recompositions
                if (setData.endTimer != remainingMillis && (nextSeconds != previousSeconds || remainingMillis == 0)) {
                    state.currentSetData = setData.copy(endTimer = remainingMillis)
                    onTimerProgressChanged?.invoke()
                }

                // Timer completed when it reaches 0
                if (remainingMillis <= 0) {
                    state.currentSetData = setData.copy(endTimer = 0, hasBeenExecuted = true)
                    return true
                }
                return false
            }

            TimerType.REST -> {
                val state = timer.restState ?: return false
                val currentSetData = state.currentSetData
                val setData = currentSetData as? RestSetData ?: return false
                val elapsedSeconds = (elapsedMs / 1000L).toInt().coerceAtLeast(0)
                val remainingSeconds = (setData.startTimer - elapsedSeconds).coerceAtLeast(0)

                if (setData.endTimer != remainingSeconds) {
                    state.currentSetData = setData.copy(endTimer = remainingSeconds)
                    onTimerProgressChanged?.invoke()
                }

                if (remainingSeconds <= 0) {
                    state.currentSetData = setData.copy(endTimer = 0)
                    return true
                }
                return false
            }

            TimerType.SUPERSET_CAP -> {
                val remainingMs = (timer.containerTotalMs - elapsedMs).coerceAtLeast(0L)
                return remainingMs <= 0L
            }

            TimerType.SUPERSET_ROUND_CADENCE -> {
                // baseElapsed/baseRealtime restart at every boundary, so elapsed is
                // the in-round time; the loop restarts the clock when this crosses.
                return elapsedMs >= timer.containerTotalMs
            }
        }
    }

    private fun publishTimerUiState(setId: UUID) {
        val timer = activeTimers[setId] ?: return
        val uiState = buildTimerUiState(setId, timer) ?: return
        val current = _timerUiStates.value[setId]
        if (current == uiState) return

        _timerUiStates.value = _timerUiStates.value.toMutableMap().apply {
            this[setId] = uiState
        }
    }

    private fun clearTimerUiState(setId: UUID) {
        if (!_timerUiStates.value.containsKey(setId)) return
        _timerUiStates.value = _timerUiStates.value.toMutableMap().apply {
            remove(setId)
        }
    }

    private fun buildTimerUiState(setId: UUID, timer: ActiveTimer): TimerUiState? {
        val isRunning = !pausedTimers.containsKey(setId) && globalPausedAtMs == null
        return when (timer.type) {
            TimerType.TIMED_DURATION_SET -> {
                val setData = timer.setState?.currentSetData as? TimedDurationSetData ?: return null
                TimerUiState(
                    setId = setId,
                    timerType = TimerType.TIMED_DURATION_SET,
                    displaySeconds = (setData.endTimer / 1000).coerceAtLeast(0),
                    displayMillis = setData.endTimer.coerceAtLeast(0),
                    startValue = setData.startTimer,
                    isRunning = isRunning
                )
            }

            TimerType.ENDURANCE_SET -> {
                val setData = timer.setState?.currentSetData as? EnduranceSetData ?: return null
                TimerUiState(
                    setId = setId,
                    timerType = TimerType.ENDURANCE_SET,
                    displaySeconds = (setData.endTimer / 1000).coerceAtLeast(0),
                    displayMillis = setData.endTimer.coerceAtLeast(0),
                    startValue = setData.startTimer,
                    isRunning = isRunning
                )
            }

            TimerType.REST -> {
                val setData = timer.restState?.currentSetData as? RestSetData ?: return null
                TimerUiState(
                    setId = setId,
                    timerType = TimerType.REST,
                    displaySeconds = setData.endTimer.coerceAtLeast(0),
                    displayMillis = setData.endTimer.coerceAtLeast(0) * 1000,
                    startValue = setData.startTimer,
                    isRunning = isRunning
                )
            }

            TimerType.SUPERSET_CAP -> {
                val remainingMs = (timer.containerTotalMs - elapsedForUiMs(timer, setId)).coerceAtLeast(0L)
                TimerUiState(
                    setId = setId,
                    timerType = TimerType.SUPERSET_CAP,
                    displaySeconds = (remainingMs / 1000L).toInt(),
                    displayMillis = remainingMs.toInt(),
                    startValue = (timer.containerTotalMs / 1000L).toInt(),
                    isRunning = isRunning
                )
            }

            TimerType.SUPERSET_ROUND_CADENCE -> {
                val remainingMs = (timer.containerTotalMs - elapsedForUiMs(timer, setId)).coerceAtLeast(0L)
                TimerUiState(
                    setId = setId,
                    timerType = TimerType.SUPERSET_ROUND_CADENCE,
                    displaySeconds = (remainingMs / 1000L).toInt(),
                    displayMillis = remainingMs.toInt(),
                    startValue = (timer.containerTotalMs / 1000L).toInt(),
                    isRunning = isRunning
                )
            }
        }
    }

    private fun elapsedForUiMs(timer: ActiveTimer, setId: UUID): Long =
        if (pausedTimers.containsKey(setId)) {
            (timer.baseElapsedMs + (pausedTimers[setId]!! - timer.baseRealtimeMs)).coerceAtLeast(0L)
        } else {
            (timer.baseElapsedMs + (timerBaseRealtimeMs() - timer.baseRealtimeMs)).coerceAtLeast(0L)
        }
}
