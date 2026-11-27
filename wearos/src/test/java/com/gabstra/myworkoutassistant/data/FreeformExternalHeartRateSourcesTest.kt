package com.gabstra.myworkoutassistant.data

import com.gabstra.myworkoutassistant.shared.PolarHeartRateConfig
import com.gabstra.myworkoutassistant.shared.WhoopHeartRateConfig
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import org.junit.Assert.assertEquals
import org.junit.Test

class FreeformExternalHeartRateSourcesTest {
    @Test
    fun configuredSourcesUseTheLoadedProfileAndIgnoreInvalidDevices() {
        val store = WorkoutStore(
            birthDateYear = 1990,
            weightKg = 70.0,
            progressionPercentageAmount = 0.0,
            externalHeartRateConfigs = listOf(
                PolarHeartRateConfig("polar-device"),
                WhoopHeartRateConfig(deviceId = ""),
            ),
        )
        assertEquals(
            mapOf(FreeformHeartRateSource.POLAR_BLE to PolarHeartRateConfig("polar-device")),
            FreeformExternalHeartRateSources.configured(store),
        )
        assertEquals(
            setOf(FreeformHeartRateSource.WHOOP_BLE),
            FreeformExternalHeartRateSources.configured(
                store.copy(externalHeartRateConfigs = listOf(WhoopHeartRateConfig(deviceId = "whoop-device"))),
            ).keys,
        )
    }
}
