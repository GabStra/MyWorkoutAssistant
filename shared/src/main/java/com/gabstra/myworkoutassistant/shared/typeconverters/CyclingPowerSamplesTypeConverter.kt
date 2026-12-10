package com.gabstra.myworkoutassistant.shared.typeconverters

import androidx.room.TypeConverter
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerHistorySample
import com.google.gson.Gson
import com.google.gson.reflect.TypeToken

class CyclingPowerSamplesTypeConverter {
    private val gson = Gson()
    private val type = object : TypeToken<List<CyclingPowerHistorySample>>() {}.type

    @TypeConverter
    fun encode(value: List<CyclingPowerHistorySample>): String = gson.toJson(value, type)

    @TypeConverter
    fun decode(value: String?): List<CyclingPowerHistorySample> =
        value?.let { gson.fromJson<List<CyclingPowerHistorySample>>(it, type) } ?: emptyList()
}
