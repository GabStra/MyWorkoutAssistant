package com.gabstra.myworkoutassistant.data

import android.content.Context
import android.util.Log
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import com.gabstra.myworkoutassistant.MyApplication
import com.gabstra.myworkoutassistant.repository.MeasureMessageSensor
import com.gabstra.myworkoutassistant.repository.SensorDataRepository
import kotlin.coroutines.EmptyCoroutineContext
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.launch

class SensorDataViewModel(
    private val sensorDataRepository: SensorDataRepository
) : ViewModel() {

    private var applicationContext: Context? = null
    
    fun initApplicationContext(context: Context) {
        applicationContext = context.applicationContext
        refreshHeartRateAvailability()
    }

    private val appCeh get() = (applicationContext as? MyApplication)?.coroutineExceptionHandler ?: EmptyCoroutineContext

    private val _heartRateAvailable = MutableStateFlow(false)
    val heartRateAvailable: StateFlow<Boolean> = _heartRateAvailable

    private val _heartRateBpm = MutableStateFlow<Int?>(null)
    val heartRateBpm: StateFlow<Int?> = _heartRateBpm

    /**
     * Samples received since the current measuring run started. Reset on every
     * [startMeasuringHeartRate], so preparing can tell a live sensor from a stale BPM value.
     */
    private val _heartRateSampleCount = MutableStateFlow(0)
    val heartRateSampleCount: StateFlow<Int> = _heartRateSampleCount

    /**
     * Every sensor sample, push-based. History must see each sample; the chart's 1 Hz
     * tick is only a UI display cadence and would drop whatever arrives faster.
     */
    private val _heartRateSamples = MutableSharedFlow<MeasureMessageSensor.MeasureData>(
        extraBufferCapacity = 8,
        onBufferOverflow = BufferOverflow.DROP_OLDEST,
    )
    val heartRateSamples: SharedFlow<MeasureMessageSensor.MeasureData> = _heartRateSamples.asSharedFlow()

    private var heartRateCollectJob: Job? = null

    init {
        refreshHeartRateAvailability()
    }

    private fun refreshHeartRateAvailability() {
        _heartRateAvailable.value = sensorDataRepository.hasHeartRateCapability()
    }

    @ExperimentalCoroutinesApi
    fun startMeasuringHeartRate() {
        stopMeasuringHeartRate()
        _heartRateSampleCount.value = 0

        heartRateCollectJob = viewModelScope.launch(appCeh) {
            try {
                refreshHeartRateAvailability()

                val measureFlow = sensorDataRepository.heartBeatMeasureFlow()

                measureFlow.collect { measureMessage ->
                    try {
                        _heartRateBpm.value = measureMessage.bpm
                        _heartRateSampleCount.value = _heartRateSampleCount.value + 1
                        _heartRateSamples.tryEmit(measureMessage)
                    } catch (e: Exception) {
                        Log.e("SensorDataViewModel", "Error processing heart rate measurement", e)
                    }
                }
            } catch (e: Exception) {
                Log.e("SensorDataViewModel", "Error starting heart rate measurement", e)
            }
        }
    }

    fun stopMeasuringHeartRate() {
        heartRateCollectJob?.cancel()
        heartRateCollectJob = null
    }

    override fun onCleared() {
        stopMeasuringHeartRate()
    }
}

class SensorDataViewModelFactory(
    private val sensorDataRepository: SensorDataRepository
) : ViewModelProvider.Factory {
    override fun <T : ViewModel> create(modelClass: Class<T>): T {
        if (modelClass.isAssignableFrom(SensorDataViewModel::class.java)) {
            @Suppress("UNCHECKED_CAST")
            return SensorDataViewModel(sensorDataRepository) as T
        }
        throw IllegalArgumentException("Unknown ViewModel class")
    }
}
