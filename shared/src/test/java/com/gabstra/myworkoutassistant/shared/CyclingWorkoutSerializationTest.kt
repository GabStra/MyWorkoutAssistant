package com.gabstra.myworkoutassistant.shared

import com.gabstra.myworkoutassistant.shared.adapters.LocalDateAdapter
import com.gabstra.myworkoutassistant.shared.adapters.WorkoutAdapter
import com.google.gson.GsonBuilder
import java.time.LocalDate
import java.util.UUID
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class CyclingWorkoutSerializationTest {
    @Test
    fun workoutOptInSurvivesTransferAndOlderWorkoutsDefaultToOff() {
        val gson = GsonBuilder()
            .registerTypeAdapter(LocalDate::class.java, LocalDateAdapter())
            .registerTypeAdapter(Workout::class.java, WorkoutAdapter())
            .create()
        val workout = Workout(
            id = UUID.randomUUID(), name = "Cycle", description = "", workoutComponents = emptyList(),
            order = 0, creationDate = LocalDate.of(2026, 1, 1), globalId = UUID.randomUUID(),
            type = 0, cyclingPowerEnabled = true,
        )
        val json = gson.toJsonTree(workout).asJsonObject
        assertTrue(gson.fromJson(json, Workout::class.java).cyclingPowerEnabled)
        json.remove("cyclingPowerEnabled")
        assertFalse(gson.fromJson(json, Workout::class.java).cyclingPowerEnabled)
    }

    @Test
    fun motionSettingsRoundTripAndLegacyWorkoutsKeepDefaults() {
        val gson = GsonBuilder().registerTypeAdapter(LocalDate::class.java, LocalDateAdapter())
            .registerTypeAdapter(Workout::class.java, WorkoutAdapter()).create()
        val workout = Workout(
            id = UUID.randomUUID(), name = "Cycle", description = "", workoutComponents = emptyList(),
            order = 0, creationDate = LocalDate.of(2026, 1, 1), globalId = UUID.randomUUID(), type = 0,
            motionCaptureEnabled = false,
            motionCaptureSampleRate = com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSampleRate.HZ_25,
        )
        val json = gson.toJsonTree(workout).asJsonObject
        val restored = gson.fromJson(json, Workout::class.java)
        assertFalse(restored.motionCaptureEnabled)
        assertEquals(workout.motionCaptureSampleRate, restored.motionCaptureSampleRate)
        json.remove("motionCaptureEnabled")
        json.remove("motionCaptureSampleRate")
        val legacy = gson.fromJson(json, Workout::class.java)
        assertTrue(legacy.motionCaptureEnabled)
        assertNull(legacy.motionCaptureSampleRate)
    }
}
