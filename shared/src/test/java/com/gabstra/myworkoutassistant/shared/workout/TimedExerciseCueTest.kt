package com.gabstra.myworkoutassistant.shared.workout

import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.adapters.WorkoutComponentAdapter
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.WorkoutComponent
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.google.gson.GsonBuilder
import java.util.UUID
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class TimedExerciseCueTest {
    @Test
    fun cuesFireOnceAtCrossingAndDoNotReplayAfterResume() {
        val tracker = TimedExerciseCueTracker()
        val cues = listOf(TimedExerciseCue(0, "Start"), TimedExerciseCue(300, "Steady"), TimedExerciseCue(900, "Finish"))
        assertEquals(listOf(cues[0]), tracker.advance("set1", 200, cues))
        assertTrue(tracker.advance("set1", 200, cues).isEmpty())
        assertEquals(listOf(cues[1]), tracker.advance("set1", 300_100, cues))
        assertTrue(tracker.advance("set1", 300_100, cues).isEmpty())
        assertEquals(listOf(cues[2]), tracker.advance("set1", 901_000, cues))
        tracker.reset()
        assertTrue(tracker.advance("resumed", 600_000, cues).isEmpty())
        assertEquals(listOf(cues[2]), tracker.advance("resumed", 900_000, cues))
    }

    @Test
    fun workoutComponentRoundTripPreservesUserCuesAndOldDataDefaultsToEmpty() {
        val gson = GsonBuilder().registerTypeAdapter(WorkoutComponent::class.java, WorkoutComponentAdapter())
            .registerTypeAdapter(com.gabstra.myworkoutassistant.shared.sets.Set::class.java, com.gabstra.myworkoutassistant.shared.adapters.SetAdapter()).create()
        val cue = TimedExerciseCue(300, "Hold steady")
        val exercise = Exercise(
            id = UUID.randomUUID(), enabled = true, name = "Bike", notes = "", sets = emptyList(),
            exerciseType = ExerciseType.COUNTDOWN, minReps = 0, maxReps = 0,
            lowerBoundMaxHRPercent = null, upperBoundMaxHRPercent = null,
            equipmentId = null, bodyWeightPercentage = null, timedCues = listOf(cue),
        )
        val json = gson.toJsonTree(exercise, WorkoutComponent::class.java).asJsonObject
        assertEquals(listOf(cue), (gson.fromJson(json, WorkoutComponent::class.java) as Exercise).timedCues)
        json.remove("timedCues")
        val legacy = gson.fromJson(json, WorkoutComponent::class.java) as Exercise
        assertTrue(legacy.timedCues.isEmpty())
        assertEquals(null, legacy.shortCue)
    }

    @Test
    fun exerciseAndSetTextOverridesRoundTripAndResolve() {
        val gson = GsonBuilder().registerTypeAdapter(WorkoutComponent::class.java, WorkoutComponentAdapter())
            .registerTypeAdapter(com.gabstra.myworkoutassistant.shared.sets.Set::class.java, com.gabstra.myworkoutassistant.shared.adapters.SetAdapter()).create()
        val set = WeightSet(UUID.randomUUID(), 8, 20.0, note = "legacy", shortCue = "", fullNote = "Set full")
        val exercise = Exercise(id = UUID.randomUUID(), enabled = true, name = "Lift", notes = "Exercise full",
            sets = listOf(set), exerciseType = ExerciseType.WEIGHT, minReps = 8, maxReps = 8,
            lowerBoundMaxHRPercent = null, upperBoundMaxHRPercent = null, equipmentId = null,
            bodyWeightPercentage = null, shortCue = "Exercise cue")
        val result = gson.fromJson(gson.toJson(exercise, WorkoutComponent::class.java), WorkoutComponent::class.java) as Exercise
        assertEquals(exercise, result)
        assertEquals("", resolveShortCue(result, result.sets.single()))
        assertEquals("Set full", resolveFullNote(result, result.sets.single()))
        val inherited = set.copy(note = null, shortCue = null, fullNote = null)
        assertEquals("Exercise cue", resolveShortCue(result, inherited))
        assertEquals("Exercise full", resolveFullNote(result, inherited))
        assertEquals("legacy", resolveShortCue(result, set.copy(shortCue = null)))
    }
}
