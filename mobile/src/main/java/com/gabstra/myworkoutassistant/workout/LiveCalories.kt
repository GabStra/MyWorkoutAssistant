package com.gabstra.myworkoutassistant.workout

import android.content.Context
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.shared.viewmodels.WorkoutViewModel

object CalorieDisplayPreferences {
    private const val PREFS_NAME = "calorie_display"
    private const val KEY_ENABLED = "enabled"

    fun isEnabled(context: Context): Boolean =
        context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE).getBoolean(KEY_ENABLED, true)

    fun setEnabled(context: Context, enabled: Boolean) {
        context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            .edit().putBoolean(KEY_ENABLED, enabled).apply()
    }
}

/** HR-based estimate for the running timed set; feeds the integral on every tick and HR update. */
@Composable
fun LiveCaloriesLine(viewModel: WorkoutViewModel, elapsedMillis: Int) {
    val context = LocalContext.current
    val enabled = remember { CalorieDisplayPreferences.isEnabled(context) }
    if (!enabled) return
    val heartRate by viewModel.latestHeartRateBpm
    LaunchedEffect(elapsedMillis, heartRate) {
        viewModel.feedLiveCalorieSample(heartRate, elapsedMillis.coerceAtLeast(0).toLong())
    }
    val kcal by viewModel.liveCaloriesKcal
    if (kcal > 0) {
        Text(
            text = stringResource(R.string.workout_calories_value, kcal),
            style = MaterialTheme.typography.titleMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}
