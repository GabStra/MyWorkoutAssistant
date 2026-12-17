package com.gabstra.myworkoutassistant.complications

import android.content.ComponentName
import android.content.Context
import android.content.SharedPreferences
import androidx.wear.watchface.complications.data.ComplicationText
import androidx.wear.watchface.complications.data.CountDownTimeReference
import androidx.wear.watchface.complications.data.CountUpTimeReference
import androidx.wear.watchface.complications.data.PlainComplicationText
import androidx.wear.watchface.complications.data.TimeDifferenceComplicationText
import androidx.wear.watchface.complications.data.TimeDifferenceStyle
import androidx.wear.watchface.complications.datasource.ComplicationDataSourceUpdateRequester
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.shared.workout.timer.WorkoutTimerService
import java.time.Instant
import java.util.Locale
import kotlin.math.abs

/**
 * Publishes the active workout timer to [WorkoutTimerComplicationService].
 *
 * The Now Bar cue on the watch face is icon-only, so a complication is the only way to show the
 * countdown there. A base wall-clock time is stored instead of a remaining-seconds value so the
 * data source keeps counting even while the app process isn't running.
 */
object WorkoutComplication {

    private const val PREFS = "workout_complication"
    private const val KEY_ACTIVE = "active"
    private const val KEY_RUNNING = "running"
    private const val KEY_COUNTDOWN = "countdown"
    private const val KEY_BASE_WALL_CLOCK = "base_wall_clock"
    private const val KEY_FIXED_VALUE = "fixed_value"
    private const val KEY_LABEL = "label"
    private const val KEY_TIMER_ID = "timer_id"
    private const val KEY_START = "start"
    private const val KEY_NATIVE = "native"
    private const val KEY_REST = "rest"
    private const val HOUR_MS = 3_600_000L

    private fun prefs(context: Context): SharedPreferences =
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    /** Keep one stable anchor across ticks. Re-anchor on edits, restarts or clock changes. */
    fun update(context: Context, state: WorkoutTimerService.TimerUiState?) {
        val prefs = prefs(context)
        val label = state?.let { labelFor(context, it.timerType) }
            ?: context.getString(R.string.wear_complication_workout)
        val running = state?.isRunning == true
        val countdown = state?.timerType != WorkoutTimerService.TimerType.ENDURANCE_SET
        val rest = state?.timerType == WorkoutTimerService.TimerType.REST
        val millis = state?.displayMillis?.toLong() ?: 0L
        val anchor = System.currentTimeMillis() + if (countdown) millis else -millis
        // AndroidX STOPWATCH drops seconds at one hour. Retain the plain h:mm:ss
        // publication path there, including the transition back below an hour.
        val native = running && millis < HOUR_MS
        val fixed = if (running) null else state?.let { format(millis) }
            ?: context.getString(R.string.wear_complication_active)
        val id = state?.setId?.toString()
        val sameTimer = prefs.getBoolean(KEY_ACTIVE, false) &&
            prefs.getString(KEY_LABEL, null) == label &&
            prefs.getString(KEY_TIMER_ID, null) == id &&
            prefs.getInt(KEY_START, 0) == (state?.startValue ?: 0) &&
            prefs.getBoolean(KEY_RUNNING, false) == running &&
            prefs.getBoolean(KEY_NATIVE, false) == native &&
            prefs.getBoolean(KEY_COUNTDOWN, false) == countdown &&
            prefs.getBoolean(KEY_REST, false) == rest
        if (sameTimer) {
            if (!running && prefs.getString(KEY_FIXED_VALUE, null) == fixed) return
            // Whole-second rest ticks are sampled by the 200 ms timer loop.
            if (running && abs(prefs.getLong(KEY_BASE_WALL_CLOCK, 0L) - anchor) < 500L) {
                if (!native) requestUpdate(context)
                return
            }
        }
        prefs.edit()
            .putBoolean(KEY_ACTIVE, true)
            .putBoolean(KEY_RUNNING, running)
            .putBoolean(KEY_COUNTDOWN, countdown)
            .putBoolean(KEY_REST, rest)
            .putBoolean(KEY_NATIVE, native)
            .putString(KEY_TIMER_ID, id)
            .putInt(KEY_START, state?.startValue ?: 0)
            .putString(KEY_LABEL, label)
            .putString(KEY_FIXED_VALUE, fixed)
            .putLong(KEY_BASE_WALL_CLOCK, anchor)
            .apply()
        requestUpdate(context)
    }

    fun clear(context: Context) {
        prefs(context).edit()
            .putBoolean(KEY_ACTIVE, false)
            .apply()
        requestUpdate(context)
    }

    internal fun currentText(context: Context, description: Boolean = false): ComplicationText? {
        val prefs = prefs(context)
        if (!prefs.getBoolean(KEY_ACTIVE, false)) return null
        val label = currentLabel(context)
        if (prefs.getBoolean(KEY_RUNNING, false) && prefs.getBoolean(KEY_NATIVE, false)) {
            val countdown = prefs.getBoolean(KEY_COUNTDOWN, true)
            val anchor = prefs.getLong(KEY_BASE_WALL_CLOCK, 0L)
            // STOPWATCH rounds up. Rest uses ceiling seconds; timed and endurance
            // sets use floor seconds, so shift their reference by just under a second.
            val shift = if (prefs.getBoolean(KEY_REST, false)) 0L else 999L
            val style = TimeDifferenceStyle.STOPWATCH
            val builder = if (countdown) {
                TimeDifferenceComplicationText.Builder(style, CountDownTimeReference(Instant.ofEpochMilli(anchor - shift)))
            } else {
                TimeDifferenceComplicationText.Builder(style, CountUpTimeReference(Instant.ofEpochMilli(anchor + shift)))
            }
            if (description) builder.setText(context.getString(R.string.wear_complication_cd, label, "^1"))
            return builder.setDisplayAsNow(false).build()
        }
        val value = if (prefs.getBoolean(KEY_RUNNING, false)) {
            val remaining = prefs.getLong(KEY_BASE_WALL_CLOCK, 0L) - System.currentTimeMillis()
            format(if (prefs.getBoolean(KEY_COUNTDOWN, true)) remaining else -remaining)
        } else prefs.getString(KEY_FIXED_VALUE, null) ?: return null
        val text = if (description) context.getString(R.string.wear_complication_cd, label, value) else value
        return PlainComplicationText.Builder(text).build()
    }

    fun currentValue(context: Context): String? =
        currentText(context)?.getTextAt(context.resources, Instant.now())?.toString()

    fun currentLabel(context: Context): String =
        prefs(context).getString(KEY_LABEL, null)
            ?: context.getString(R.string.wear_complication_workout)

    private fun requestUpdate(context: Context) {
        ComplicationDataSourceUpdateRequester.create(
            context,
            ComponentName(context, WorkoutTimerComplicationService::class.java)
        ).requestUpdateAll()
    }

    private fun labelFor(context: Context, type: WorkoutTimerService.TimerType): String = when (type) {
        WorkoutTimerService.TimerType.REST -> context.getString(R.string.wear_complication_rest)
        WorkoutTimerService.TimerType.TIMED_DURATION_SET ->
            context.getString(R.string.wear_complication_set)
        WorkoutTimerService.TimerType.ENDURANCE_SET ->
            context.getString(R.string.wear_complication_elapsed)
        WorkoutTimerService.TimerType.SUPERSET_CAP ->
            context.getString(R.string.wear_complication_time_left)
        WorkoutTimerService.TimerType.SUPERSET_ROUND_CADENCE ->
            context.getString(R.string.wear_complication_round)
    }

    private fun format(millis: Long): String {
        val totalSeconds = millis.coerceAtLeast(0) / 1000
        val hours = totalSeconds / 3600
        val minutes = (totalSeconds % 3600) / 60
        val seconds = totalSeconds % 60
        return if (hours > 0) {
            String.format(Locale.US, "%d:%02d:%02d", hours, minutes, seconds)
        } else {
            String.format(Locale.US, "%02d:%02d", minutes, seconds)
        }
    }
}
