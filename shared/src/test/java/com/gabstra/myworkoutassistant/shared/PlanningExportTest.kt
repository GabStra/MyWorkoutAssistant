package com.gabstra.myworkoutassistant.shared

import com.gabstra.myworkoutassistant.shared.equipments.Barbell
import com.gabstra.myworkoutassistant.shared.running.RunningResult
import com.gabstra.myworkoutassistant.shared.running.RunningRoutePoint
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.workout.model.WorkoutSessionEndReason
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.google.gson.JsonParser
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Test
import java.io.StringWriter
import java.time.LocalDate
import java.time.LocalTime
import java.util.UUID

class PlanningExportTest {
    fun sample(): String {
        val bar = Barbell(UUID.randomUUID(), "Bar", emptyList(), 40, 20.0)
        val definition = ExerciseDefinition(UUID.randomUUID(), name = "Press", exerciseType = ExerciseType.WEIGHT,
            equipmentId = bar.id, exerciseCategory = ExerciseCategory.HEAVY_COMPOUND)
        val exercise = Exercise(UUID.randomUUID(), true, definition.name, "private note",
            listOf(RestSet(UUID.randomUUID(), 120)), ExerciseType.WEIGHT, 6, 8, null, null, bar.id, null,
            exerciseDefinitionId = definition.id)
        val date = LocalDate.of(2026, 1, 12)
        val workout = Workout(UUID.randomUUID(), "private name", "private description", listOf(exercise), 0,
            creationDate = date, globalId = UUID.randomUUID(), type = 0)
        val store = WorkoutStore(exerciseDefinitions = listOf(definition), workouts = listOf(workout),
            equipments = listOf(bar), birthDateYear = 1985, weightKg = 82.0, progressionPercentageAmount = 2.5,
            cyclingPowerDeviceName = "private device")
        val run = RunningResult("run", 12000, 50.0, null, null, null, null,
            listOf(RunningRoutePoint(42.0, 10.0, 1000)))
        val session = PlanningSession(UUID.randomUUID(), workout.id, date, LocalTime.NOON, 900, true,
            WorkoutSessionEndReason.COMPLETED, listOf(run))
        val row = SetHistory(id = UUID.randomUUID(), workoutHistoryId = session.id, exerciseId = exercise.id,
            setId = UUID.randomUUID(), order = 0u, startTime = date.atTime(12, 0), endTime = date.atTime(12, 1),
            setData = WeightSetData(8, 20.0, 160.0, autoRegulationRIR = 2.0), skipped = false)
        val output = StringWriter()
        writePlanningExport(output, "profile-a", "Test", store, listOf(session),
            listOf(row, row.copy(skipped = true), row.copy(workoutHistoryId = UUID.randomUUID())))
        return output.toString()
    }

    @Test
    fun exportsOnlyLinkedTrainingEvidence() {
        val text = sample()
        for (excluded in listOf("private", "latitude", "route", "birthDateYear", "motionCapture", "volume")) {
            assertFalse(excluded, text.contains(excluded))
        }
        val root = JsonParser.parseString(text).asJsonObject
        assertEquals("workout-planning-v1", root["format"].asString)
        val payload = root["trainingData"].asJsonObject
        assertEquals(setOf("WorkoutStore", "WorkoutHistories", "SetHistories"), payload.keySet())
        val sets = payload["SetHistories"].asJsonArray
        assertEquals(1, sets.size())
        assertEquals(8, sets[0].asJsonObject["setData"].asJsonObject["actualReps"].asInt)
        assertEquals(2, sets[0].asJsonObject["setData"].asJsonObject["autoRegulationRIR"].asInt)
        assertEquals(payload["WorkoutHistories"].asJsonArray[0].asJsonObject["id"],
            sets[0].asJsonObject["workoutHistoryId"])
    }
}
