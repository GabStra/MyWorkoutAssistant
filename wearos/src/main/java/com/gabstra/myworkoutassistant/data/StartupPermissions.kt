package com.gabstra.myworkoutassistant.data

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import com.gabstra.myworkoutassistant.samsung.samsungHeartRatePermission

/**
 * Every runtime permission the app's features need, whether or not they are switched on yet.
 * Special-access settings (exact alarms, full-screen intent, system settings) cannot be part of
 * this prompt and keep their own in-app prompts. Notifications keep their one-ask-per-install rule.
 */
internal fun missingStartupPermissions(
    context: Context,
    notificationsPromptedBefore: Boolean,
): List<String> = buildList {
    if (Build.VERSION.SDK_INT >= 36) add("android.permission.health.READ_HEART_RATE")
    // What the watch sensor needs below API 36, and what Samsung Health needs for this app.
    add(samsungHeartRatePermission(context))
    if (Build.VERSION.SDK_INT < 36) add(Manifest.permission.BODY_SENSORS)
    add(Manifest.permission.ACTIVITY_RECOGNITION)
    add(Manifest.permission.ACCESS_FINE_LOCATION)
    add(Manifest.permission.ACCESS_COARSE_LOCATION)
    add(Manifest.permission.BLUETOOTH_SCAN)
    add(Manifest.permission.BLUETOOTH_CONNECT)
    if (!notificationsPromptedBefore) add(Manifest.permission.POST_NOTIFICATIONS)
}.distinct().filter { context.checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }
