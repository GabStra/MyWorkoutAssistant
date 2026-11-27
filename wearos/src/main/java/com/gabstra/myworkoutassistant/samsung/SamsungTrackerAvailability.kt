package com.gabstra.myworkoutassistant.samsung

import android.content.Context
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.ui.platform.LocalContext
import kotlinx.coroutines.CancellationException

/** Only advertise the Samsung source when its service accepts this app and exposes HR. */
@Composable
fun rememberSamsungHeartRateAvailable(): Boolean {
    val context = LocalContext.current.applicationContext
    val available by produceState(false, context) {
        value = probeSamsungHeartRate(context)
    }
    return available
}

internal suspend fun probeSamsungHeartRate(context: Context): Boolean {
    val client = createSamsungHealthTrackerClient(context)
    return try {
        client.connect()
        client.connectionState.value == SamsungConnectionState.Connected &&
            SamsungTrackerType.HEART_RATE_CONTINUOUS in client.availableTrackers()
    } catch (error: CancellationException) {
        throw error
    } catch (_: Exception) {
        false
    } finally {
        client.disconnect()
    }
}
