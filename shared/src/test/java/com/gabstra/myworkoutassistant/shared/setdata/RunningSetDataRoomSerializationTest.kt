package com.gabstra.myworkoutassistant.shared.setdata

import com.gabstra.myworkoutassistant.shared.typeconverters.SetDataTypeConverter
import com.gabstra.myworkoutassistant.shared.typeconverters.ListSetDataTypeConverter
import org.junit.Assert.assertEquals
import org.junit.Test

class RunningSetDataRoomSerializationTest {
    private val converter = SetDataTypeConverter()

    @Test
    fun runningDataRoundTripsAndReadsLegacyRoomRows() {
        val running = RunningSetData(hasBeenExecuted = true)
        assertEquals(running, converter.toSetData(converter.fromSetData(running)))
        assertEquals(running, converter.toSetData("""{"hasBeenExecuted":true}"""))
        val listConverter = ListSetDataTypeConverter()
        assertEquals(listOf(running), listConverter.toList(listConverter.fromList(listOf(running))))
    }
}
