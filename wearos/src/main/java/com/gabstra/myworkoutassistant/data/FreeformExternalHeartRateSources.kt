package com.gabstra.myworkoutassistant.data

import android.content.Context
import com.gabstra.myworkoutassistant.shared.ExternalHeartRateConfig
import com.gabstra.myworkoutassistant.shared.PolarHeartRateConfig
import com.gabstra.myworkoutassistant.shared.WhoopHeartRateConfig
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.findPolarHeartRateConfig
import com.gabstra.myworkoutassistant.shared.findWhoopHeartRateConfig

/**
 * External heart-rate straps configured for the active profile.
 *
 * Freeform capture runs in a service and does not own the workout store, so this is the single
 * place that maps the active profile's `externalHeartRateConfigs` onto the freeform source enum.
 * A config that cannot identify a device is treated as missing: advertising it would let the
 * settings chooser offer a source the controllers can never connect to.
 */
internal object FreeformExternalHeartRateSources {
    fun configured(context: Context): Map<FreeformHeartRateSource, ExternalHeartRateConfig> =
        runCatching {
            configured(WorkoutStoreRepository.forActiveProfile(context).getWorkoutStore())
        }.getOrDefault(emptyMap())

    fun configured(store: WorkoutStore): Map<FreeformHeartRateSource, ExternalHeartRateConfig> =
        buildMap {
            store.findPolarHeartRateConfig()
                ?.takeIf(::isUsable)
                ?.let { put(FreeformHeartRateSource.POLAR_BLE, it) }
            store.findWhoopHeartRateConfig()
                ?.takeIf(::isUsable)
                ?.let { put(FreeformHeartRateSource.WHOOP_BLE, it) }
        }

    fun configFor(
        context: Context,
        source: FreeformHeartRateSource,
    ): ExternalHeartRateConfig? = configured(context)[source]

    /** An external source is only selectable when its stored config names a real device. */
    internal fun isUsable(config: ExternalHeartRateConfig?): Boolean = when (config) {
        is PolarHeartRateConfig -> config.deviceId.isNotBlank()
        is WhoopHeartRateConfig ->
            !config.deviceId.isNullOrBlank() || !config.displayName.isNullOrBlank()
        else -> false
    }
}
