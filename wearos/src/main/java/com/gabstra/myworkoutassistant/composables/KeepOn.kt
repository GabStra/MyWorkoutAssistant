package com.gabstra.myworkoutassistant.composables

import android.content.Context
import android.provider.Settings
import android.view.WindowManager
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalInspectionMode
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.DimmingPreferences
import com.gabstra.myworkoutassistant.services.ScreenWakeService
import com.gabstra.myworkoutassistant.data.findActivity
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/**
 * Window brightness in 0..1 from [Settings.System.SCREEN_BRIGHTNESS] (user/slider value),
 * or [WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE] if unavailable.
 */
internal fun readSystemBrightnessAsWindowOverride(context: Context): Float {
    return try {
        val raw = Settings.System.getInt(
            context.contentResolver,
            Settings.System.SCREEN_BRIGHTNESS
        )
        raw.coerceIn(0, 255) / 255f
    } catch (_: Settings.SettingNotFoundException) {
        WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE
    } catch (_: SecurityException) {
        WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE
    }
}

internal fun dimmedWindowBrightness(percent: Int, awakeBrightness: Float): Float {
    val target = percent / 100f
    // A negative override means the system level was unavailable.
    return if (awakeBrightness >= 0f) minOf(target, awakeBrightness) else target
}

// App dimming changes brightness, not the Compose frame clock. Only gate decorative loops.
private val LocalScreenDimmed = compositionLocalOf { false }

internal val decorativeAnimationsEnabled: Boolean
    @Composable get() = !LocalInspectionMode.current && !LocalScreenDimmed.current

private const val DimmedFrameRate = 15f

private val ManagedWindowFlags =
    WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON or
        WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON or
        WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED or
        WindowManager.LayoutParams.FLAG_DISMISS_KEYGUARD

@Composable
fun KeepOn(
    appViewModel: AppViewModel,
    keepInteractive: Boolean = true,
    enableDimming: Boolean = false,
    content: @Composable () -> Unit
) {
    val context = LocalContext.current
    val activity = context.findActivity()
    val window = activity?.window

    val scope = rememberWearCoroutineScope()

    var isDimmed by remember { mutableStateOf(false) }
    var dimmingJob by remember { mutableStateOf<Job?>(null) }

    val updatedEnableDimming by rememberUpdatedState(enableDimming)
    val updatedKeepInteractive by rememberUpdatedState(keepInteractive)

    // MainActivity owns show-when-locked/turn-screen-on for the whole activity. KeepOn must
    // restore whatever it found instead of forcing those flags off when the screen is disposed.
    var previousWindowFlags by remember { mutableStateOf<Int?>(null) }
    var appliedDimming by remember { mutableStateOf<Boolean?>(null) }

    var previousRefreshRate by remember(window) { mutableStateOf<Float?>(null) }

    fun applyDisplayState(brightness: Float, dimmed: Boolean = false) {
        window?.let { currentWindow ->
            currentWindow.attributes = currentWindow.attributes.apply {
                screenBrightness = brightness
                // This is a window hint, not a forced panel mode. Restore the owner's
                // preference (normally 0 = system default) in the same update as brightness.
                if (dimmed) {
                    if (previousRefreshRate == null) previousRefreshRate = preferredRefreshRate
                    preferredRefreshRate = DimmedFrameRate
                } else {
                    previousRefreshRate?.let { preferredRefreshRate = it }
                    previousRefreshRate = null
                }
            }
        }
        isDimmed = dimmed
    }

    fun applyWindowFlags() {
        previousWindowFlags = window?.attributes?.flags ?: 0
        window?.addFlags(ManagedWindowFlags)
        activity?.setShowWhenLocked(true)
        activity?.setTurnScreenOn(true)
    }

    fun clearWindowFlags() {
        val flags = previousWindowFlags ?: return
        window?.setFlags(flags, ManagedWindowFlags)
        activity?.setShowWhenLocked(flags and WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED != 0)
        activity?.setTurnScreenOn(flags and WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON != 0)
        previousWindowFlags = null
    }

    var isCoolingDown by remember { mutableStateOf(false) }

    fun deactivateInteractiveMode() {
        if (previousWindowFlags == null) return
        dimmingJob?.cancel()
        appliedDimming = null
        clearWindowFlags()
        applyDisplayState(WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE)
        ScreenWakeService.stop(context)
    }

    fun wakeUpAndResetTimer() {
        // A ViewModel event can arrive while the activity is stopped.
        if (!updatedKeepInteractive || previousWindowFlags == null) return
        dimmingJob?.cancel()
        appliedDimming = updatedEnableDimming

        val awakeBrightness = readSystemBrightnessAsWindowOverride(context)
        applyDisplayState(awakeBrightness)
        if (updatedEnableDimming) {
            dimmingJob = scope.launch {
                delay(DimmingPreferences.delaySeconds.get(context) * 1_000L)
                val percent = DimmingPreferences.brightnessPercent.get(context)
                applyDisplayState(dimmedWindowBrightness(percent, awakeBrightness), dimmed = true)
            }
        }
    }

    if (keepInteractive) {
        // LifecycleObserver replays ON_START when attached to an already visible activity.
        // Only that event owns the service; a resume or dimming change just resets the timer.
        var pausedWhileVisible by remember { mutableStateOf(false) }
        LifecycleObserver(
            onStarted = {
                pausedWhileVisible = false
                applyWindowFlags()
                try {
                    ScreenWakeService.start(context)
                    wakeUpAndResetTimer()
                } catch (error: Throwable) {
                    deactivateInteractiveMode()
                    throw error
                }
            },
            onPaused = { pausedWhileVisible = true },
            onResumed = {
                if (pausedWhileVisible) wakeUpAndResetTimer()
                pausedWhileVisible = false
            },
            onStopped = { deactivateInteractiveMode() }
        )
        DisposableEffect(window) {
            onDispose { deactivateInteractiveMode() }
        }
        LaunchedEffect(enableDimming) {
            if (appliedDimming != enableDimming) wakeUpAndResetTimer()
        }
    }

    LaunchedEffect(appViewModel) {
        appViewModel.lightScreenUp.collect { wakeUpAndResetTimer() }
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(Color.Transparent)
            .then(
                if(enableDimming && keepInteractive){
                    Modifier.pointerInput(Unit) {
                        awaitPointerEventScope {
                            while (true) {
                                val event = awaitPointerEvent(PointerEventPass.Initial)
                                if (event.changes.any { it.pressed }) {
                                    if (!isCoolingDown) {
                                        isCoolingDown = true
                                        wakeUpAndResetTimer()
                                        scope.launch {
                                            delay(1000L)
                                            isCoolingDown = false
                                        }
                                    }
                                }
                            }
                        }
                    }
                }else{
                    Modifier
                })
    ) {
        CompositionLocalProvider(LocalScreenDimmed provides isDimmed) { content() }
    }
}
