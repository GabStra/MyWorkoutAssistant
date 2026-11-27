package com.gabstra.myworkoutassistant.notifications

import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.graphics.drawable.Icon
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import android.util.Log
import android.widget.RemoteViews
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.wear.ongoing.OngoingActivity
import androidx.wear.ongoing.Status
import com.gabstra.myworkoutassistant.MainActivity
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.screens.formatFreeformRecordingStart
import com.gabstra.myworkoutassistant.services.FreeformRecordingService
import com.gabstra.myworkoutassistant.services.FreeformRecordingState
import com.gabstra.myworkoutassistant.services.FreeformRecordingStatus

internal const val OPEN_FREEFORM_RECORDING_ACTION =
    "com.gabstra.myworkoutassistant.OPEN_FREEFORM_RECORDING"

/**
 * Ongoing notification for a freeform sensor recording. It follows the same OngoingActivity
 * conventions as the workout-in-progress notification so the watch face, shade and Samsung Now
 * Bar see one coherent recording surface.
 */
internal object FreeformRecordingNotifications {
    const val NOTIFICATION_ID = 8302

    private const val TAG = "FreeformRecordingNotif"
    private const val CHANNEL_ID = "freeform_recording"
    private const val STOP_REQUEST_CODE = 8303

    fun ensureChannel(context: Context) {
        val notificationManager = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val channel = NotificationChannel(
            CHANNEL_ID,
            context.getString(R.string.freeform_notif_channel),
            NotificationManager.IMPORTANCE_LOW
        ).apply {
            description = context.getString(R.string.freeform_notif_channel_desc)
            setSound(null, null)
            enableVibration(false)
        }
        notificationManager.createNotificationChannel(channel)
    }

    fun build(context: Context, state: FreeformRecordingState): Notification {
        ensureChannel(context)
        val notificationBuilder = NotificationCompat.Builder(context, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_workout_icon)
            .setContentTitle(context.getString(R.string.freeform_notif_title))
            .setContentText(contentText(context, state))
            .setContentIntent(openRecordingPendingIntent(context))
            .setCategory(NotificationCompat.CATEGORY_WORKOUT)
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setSilent(true)

        val startedAtEpochMs = state.startedAtEpochMs
        val chronometerBase = startedAtEpochMs
            ?.takeIf { state.status != FreeformRecordingStatus.SAVED }
            ?.let { startedAt ->
                val elapsedMillis = (System.currentTimeMillis() - startedAt).coerceAtLeast(0L)
                SystemClock.elapsedRealtime() - elapsedMillis
            }
        if (startedAtEpochMs != null && chronometerBase != null) {
            notificationBuilder
                .setShowWhen(true)
                .setWhen(startedAtEpochMs)
                .setUsesChronometer(true)
                .setChronometerCountDown(false)
                .setSubText(formatFreeformRecordingStart(startedAtEpochMs))
        } else {
            notificationBuilder.setShowWhen(false).setUsesChronometer(false)
        }

        // Stop becomes available only after capture is established. Preparation cannot be
        // cancelled from the notification, matching the service-side stop gate.
        if (state.canStopRecording) {
            val stopIntent = Intent(context, FreeformRecordingService::class.java)
                .setAction(FreeformRecordingService.ACTION_STOP)
            val stopPendingIntent = PendingIntent.getService(
                context,
                STOP_REQUEST_CODE,
                stopIntent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            )
            notificationBuilder.addAction(
                R.drawable.ic_workout_icon,
                context.getString(R.string.freeform_notif_stop),
                stopPendingIntent
            )
        }

        if (chronometerBase != null) {
            // Now Bar extras are optional OEM decoration; never lose the base notification
            // (content text and Stop action) because one OEM-specific extra failed to build.
            runCatching {
                addOngoingActivity(context, state, notificationBuilder, chronometerBase)
            }.onFailure { exception ->
                Log.e(TAG, "Unable to add freeform ongoing activity details", exception)
            }
        }

        return notificationBuilder.build()
    }

    @SuppressLint("MissingPermission")
    fun update(context: Context, state: FreeformRecordingState) {
        with(NotificationManagerCompat.from(context)) {
            notify(NOTIFICATION_ID, build(context, state))
        }
    }

    fun cancel(context: Context) {
        with(NotificationManagerCompat.from(context)) {
            cancel(NOTIFICATION_ID)
        }
    }

    private fun contentText(context: Context, state: FreeformRecordingState): String = when (state.status) {
        // Samsung keeps the first panel snapshot of this ongoing notification and stops refreshing
        // it once the recording update carries the Now Bar extras (logcat: panel addElement happens
        // only for the STARTING revisions, later revisions are handled as [NowBar] only). The
        // snapshot therefore outlives STARTING for the whole session, so it must not claim a
        // transient progress state. The activity label is true for both STARTING and RECORDING.
        FreeformRecordingStatus.STARTING -> context.getString(R.string.freeform_notif_title)
        FreeformRecordingStatus.RECORDING -> context.getString(R.string.freeform_notif_recording)
        FreeformRecordingStatus.STOPPING -> context.getString(R.string.freeform_notif_saving)
        FreeformRecordingStatus.SAVED -> context.getString(R.string.freeform_notif_saved)
        FreeformRecordingStatus.FAILED -> context.getString(R.string.freeform_notif_failed)
        FreeformRecordingStatus.IDLE -> context.getString(R.string.freeform_notif_idle)
    }

    private fun openRecordingPendingIntent(context: Context): PendingIntent {
        val intent = Intent(context, MainActivity::class.java).apply {
            action = OPEN_FREEFORM_RECORDING_ACTION
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        return PendingIntent.getActivity(
            context,
            NOTIFICATION_ID,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
    }

    private fun addOngoingActivity(
        context: Context,
        state: FreeformRecordingState,
        notificationBuilder: NotificationCompat.Builder,
        chronometerBase: Long,
    ) {
        val status = Status.Builder()
            .addTemplate("#label# #timer#")
            .addPart("label", Status.TextPart(context.getString(R.string.freeform_notif_recording)))
            .addPart("timer", Status.StopwatchPart(chronometerBase))
            .build()

        if (Build.MANUFACTURER.equals("samsung", ignoreCase = true)) {
            // Match the existing workout notification: One UI's Now Bar expects a lottie icon and
            // RemoteViews chronometer for a live recording card.
            val icon = Icon.createWithContentUri(
                Uri.parse(
                    "lottie://${context.packageName}/" +
                        context.resources.getResourceEntryName(R.raw.ongoing_workout_badge_lottie)
                )
            )
            val nowBarText = context.getString(R.string.freeform_notif_title)
            val chronometer = RemoteViews(context.packageName, R.layout.nowbar_chronometer_remote).apply {
                setChronometerCountDown(R.id.nowbar_chronometer, false)
                setChronometer(R.id.nowbar_chronometer, chronometerBase, null, true)
            }
            val nowBarData = Bundle().apply {
                putInt("type", 1)
                putParcelable("cardIconLeft", icon)
                putParcelable("expandViewIcon", icon)
                putParcelable("queIcon", icon)
                putString("cardContents", nowBarText)
                putString("expandPrimaryInfo", nowBarText)
                putString("expandSecondaryInfo", formatFreeformRecordingStart(state.startedAtEpochMs ?: 0L))
                putParcelable("cardChronometerRemoteView", chronometer)
                putParcelable("expandChronometerRemoteView", chronometer)
            }
            notificationBuilder.addExtras(Bundle().apply {
                putBundle("customDisplayBundle", Bundle().apply {
                    putBoolean("enableNowBar", true)
                    putBundle("nowBarData", nowBarData)
                })
            })
        } else {
            OngoingActivity.Builder(context, NOTIFICATION_ID, notificationBuilder)
                .setAnimatedIcon(R.drawable.avd_ongoing_workout_badge)
                .setStaticIcon(R.drawable.ic_ongoing_workout_badge)
                .setTouchIntent(openRecordingPendingIntent(context))
                .setStatus(status)
                .build()
                .apply(context)
        }
    }
}
