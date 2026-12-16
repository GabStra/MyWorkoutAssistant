package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.composables.pickerDateToMillis
import com.gabstra.myworkoutassistant.composables.pickerMillisToDate
import org.junit.Assert.assertEquals
import org.junit.Test
import java.time.LocalDate
import java.time.ZoneOffset
import java.util.TimeZone

class SchedulePickerDateTest {
    @Test
    fun calendarDateRoundTripsIndependentlyOfDeviceTimeZone() {
        val originalZone = TimeZone.getDefault()
        try {
            val date = LocalDate.of(2026, 12, 11)
            val utcMidnight = date.atStartOfDay(ZoneOffset.UTC).toInstant().toEpochMilli()
            for (zone in listOf("Europe/Rome", "America/Los_Angeles", "Pacific/Kiritimati")) {
                TimeZone.setDefault(TimeZone.getTimeZone(zone))
                assertEquals(utcMidnight, pickerDateToMillis(date))
                assertEquals(date, pickerMillisToDate(utcMidnight))
            }
        } finally {
            TimeZone.setDefault(originalZone)
        }
    }
}
