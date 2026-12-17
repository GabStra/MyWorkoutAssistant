package com.gabstra.myworkoutassistant.data

import android.content.Context
import com.gabstra.myworkoutassistant.shared.ExternalHeartRateConfig
import com.gabstra.myworkoutassistant.shared.HeartRateSource
import com.gabstra.myworkoutassistant.shared.PolarHeartRateConfig
import io.mockk.every
import io.mockk.mockk
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import org.junit.Assert.assertEquals
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class ExternalHeartRateReconnectTest {
    @Test
    fun silentReconnectRetriesUntilDataResumes() = runTest {
        Dispatchers.setMain(StandardTestDispatcher(testScheduler))
        val context = mockk<Context>(relaxed = true)
        every { context.applicationContext } returns context
        val controller = object : BaseExternalHeartRateViewModel(
            HeartRateSource.POLAR_BLE, { testScheduler.currentTime + 1 },
        ) {
            var attempts = 0

            override fun hasUsableConfig(config: ExternalHeartRateConfig?) = config != null
            override fun releaseDeviceResources() = publishHeartRate(null)
            override fun connectToConfiguredDevice(config: ExternalHeartRateConfig) {
                attempts++
                markConnectedThisSession()
                publishConnectionState(ExternalHeartRateConnectionState.Connected(source, ""))
            }

            fun drop() {
                publishHeartRate(null)
                publishConnectionState(ExternalHeartRateConnectionState.Error(source, ""))
            }

            fun beat() {
                publishHeartRate(125)
                publishConnectionState(ExternalHeartRateConnectionState.Streaming(source, ""))
            }
        }
        try {
            controller.initialize(context, PolarHeartRateConfig("strap"))
            controller.connectToDevice()
            advanceTimeBy(31_000)
            assertEquals(1, controller.attempts)
            controller.beat()
            controller.drop()
            advanceTimeBy(6_000)
            assertEquals(2, controller.attempts)
            advanceTimeBy(19_000)
            assertEquals(2, controller.attempts)
            advanceTimeBy(16_000)
            assertEquals(3, controller.attempts)
            repeat(6) {
                controller.beat()
                advanceTimeBy(5_000)
            }
            assertEquals(3, controller.attempts)
            assertEquals(125, controller.hrBpm.value)
        } finally {
            controller.close()
            testScheduler.runCurrent()
            Dispatchers.resetMain()
        }
    }
}
