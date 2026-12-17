package com.gabstra.myworkoutassistant.data

import android.app.Application
import com.gabstra.myworkoutassistant.shared.ExternalHeartRateConfig
import com.gabstra.myworkoutassistant.shared.HeartRateSource
import com.gabstra.myworkoutassistant.shared.PolarHeartRateConfig
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

@OptIn(ExperimentalCoroutinesApi::class)
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], application = Application::class)
class ExternalHeartRateRecoveryLifecycleTest {
    @Test
    fun `failed subscription on connected transport is rebuilt without switching providers`() = runTest {
        Dispatchers.setMain(StandardTestDispatcher(testScheduler))
        val controller = ConnectedTransportController()
        try {
            controller.initialize(RuntimeEnvironment.getApplication(), PolarHeartRateConfig("test"))
            controller.connectToDevice()
            controller.failSubscription()
            runCurrent()
            advanceTimeBy(HEART_RATE_RECOVERY_TICK_MS)
            runCurrent()

            assertEquals(2, controller.subscriptionStarts)
            assertEquals(72, controller.hrBpm.value)
            assertEquals(true, controller.connectionState.value.isReady)
        } finally {
            controller.close()
            testScheduler.runCurrent()
            Dispatchers.resetMain()
        }
    }

    @Test
    fun `healthy connection and intentionally disconnected controller are not restarted`() = runTest {
        Dispatchers.setMain(StandardTestDispatcher(testScheduler))
        val controller = ConnectedTransportController()
        try {
            controller.initialize(RuntimeEnvironment.getApplication(), PolarHeartRateConfig("test"))
            controller.connectToDevice()
            controller.connectToDevice()
            runCurrent()
            advanceTimeBy(HEART_RATE_RECOVERY_TICK_MS)
            runCurrent()
            assertEquals(1, controller.subscriptionStarts)
            controller.disconnectFromDevice()
            advanceTimeBy(HEART_RATE_RECOVERY_TICK_MS)
            runCurrent()
            assertEquals(1, controller.subscriptionStarts)
            assertEquals(ExternalHeartRateConnectionState.Idle, controller.connectionState.value)
        } finally {
            controller.close()
            testScheduler.runCurrent()
            Dispatchers.resetMain()
        }
    }

    @Test
    fun `sample just before expiry moves the stale deadline and retry still honors backoff`() = runTest {
        Dispatchers.setMain(StandardTestDispatcher(testScheduler))
        val controller = ConnectedTransportController { testScheduler.currentTime + 1 }
        try {
            controller.initialize(RuntimeEnvironment.getApplication(), PolarHeartRateConfig("test"))
            controller.connectToDevice()
            advanceTimeBy(HEART_RATE_STALE_AFTER_MS - 1)
            controller.beat()
            advanceTimeBy(HEART_RATE_STALE_AFTER_MS)
            runCurrent()
            assertEquals(true, controller.connectionState.value.isReady)
            advanceTimeBy(1)
            runCurrent()
            assertEquals(true, controller.connectionState.value is ExternalHeartRateConnectionState.Error)
            advanceTimeBy(HEART_RATE_RETRY_BASE_DELAY_MS)
            assertEquals(1, controller.subscriptionStarts)
            runCurrent()
            assertEquals(2, controller.subscriptionStarts)
        } finally {
            controller.close()
            testScheduler.runCurrent()
            Dispatchers.resetMain()
        }
    }

    /** Models an SDK whose connect call is a no-op while its transport remains connected. */
    private class ConnectedTransportController(nowMs: () -> Long = { System.nanoTime() / 1_000_000 }) :
        BaseExternalHeartRateViewModel(HeartRateSource.POLAR_BLE, nowMs) {
        private var transportConnected = false
        var subscriptionStarts = 0
            private set

        override fun hasUsableConfig(config: ExternalHeartRateConfig?) = config != null

        override fun connectToConfiguredDevice(config: ExternalHeartRateConfig) {
            publishConnectionState(ExternalHeartRateConnectionState.Connecting(source, "Connecting"))
            if (transportConnected) return
            transportConnected = true
            subscriptionStarts++
            markConnectedThisSession()
            beat()
            publishConnectionState(ExternalHeartRateConnectionState.Streaming(source, "Streaming"))
        }

        fun beat() = publishHeartRate(72)

        fun failSubscription() {
            publishHeartRate(null)
            publishConnectionState(ExternalHeartRateConnectionState.Error(source, "Stream failed"))
        }

        override fun releaseDeviceResources() {
            transportConnected = false
            publishHeartRate(null)
        }
    }
}
