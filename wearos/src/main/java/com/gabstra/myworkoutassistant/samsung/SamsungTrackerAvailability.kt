package com.gabstra.myworkoutassistant.samsung

import android.Manifest
import android.content.Context
import android.os.Build
import com.gabstra.myworkoutassistant.data.FreeformHeartRatePermissions
import com.gabstra.myworkoutassistant.data.FreeformHeartRateSource
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.ui.platform.LocalContext
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.firstOrNull
import kotlinx.coroutines.withTimeoutOrNull

/** Only advertise the Samsung source when a heart-rate listener is actually accepted. */
@Composable
fun rememberSamsungHeartRateAvailable(): Boolean {
    val context = LocalContext.current.applicationContext
    val available by produceState(false, context) {
        value = probeSamsungHeartRate(context)
    }
    return available
}

internal suspend fun probeSamsungHeartRate(context: Context): Boolean {
    val permitted = FreeformHeartRatePermissions.hasPermissions(
        context,
        setOf(FreeformHeartRateSource.SAMSUNG_HEALTH),
    )
    if (!permitted) return false
    // Registering a second listener would replace the one feeding a running stream.
    if (isSamsungTrackerLive(SamsungTrackerType.HEART_RATE_CONTINUOUS)) return true
    val client = createSamsungHealthTrackerClient(context)
    return try {
        client.connect()
        client.connectionState.value == SamsungConnectionState.Connected &&
            SamsungTrackerType.HEART_RATE_CONTINUOUS in client.availableTrackers() &&
            client.samples(SamsungTrackerType.HEART_RATE_CONTINUOUS).isAccepted()
    } catch (error: CancellationException) {
        throw error
    } catch (_: Exception) {
        false
    } finally {
        client.disconnect()
    }
}

/**
 * A missing permission or SDK policy rejection (developer mode off) ends the flow without data.
 * A flow still open after [timeoutMs] was accepted and is only waiting for its first reading.
 */
internal suspend fun Flow<SamsungSample>.isAccepted(timeoutMs: Long = 2_000L): Boolean =
    withTimeoutOrNull(timeoutMs) { firstOrNull() != null } ?: true

/**
 * The permission HealthPlatform enforces for heart rate. It moves to the Health Connect permission
 * only when both the watch and this app's targetSdk are API 36+; an app targeting 35 still needs
 * BODY_SENSORS on an Android 16 watch (see docs/samsung-health-protocol.md).
 */
internal fun samsungHeartRatePermission(context: Context): String =
    if (Build.VERSION.SDK_INT >= 36 && context.applicationInfo.targetSdkVersion >= 36) {
        "android.permission.health.READ_HEART_RATE"
    } else {
        Manifest.permission.BODY_SENSORS
    }
