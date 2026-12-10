package com.gabstra.myworkoutassistant

import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.workout.resolveFullNote
import com.gabstra.myworkoutassistant.shared.workout.resolveShortCue
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import org.junit.Assert.assertEquals
import org.junit.Test
import java.util.UUID

class ExerciseCueResolutionTest {
    private val exercise = Exercise(
        id = UUID.randomUUID(),
        enabled = true,
        name = "Press",
        notes = "Brace before each rep",
        sets = emptyList(),
        exerciseType = ExerciseType.WEIGHT,
        minReps = 5,
        maxReps = 8,
        lowerBoundMaxHRPercent = null,
        upperBoundMaxHRPercent = null,
        equipmentId = null,
        bodyWeightPercentage = null,
        shortCue = "Stay tight",
    )

    @Test
    fun `set cue overrides exercise cue and legacy note remains a cue fallback`() {
        assertEquals(
            "Set cue",
            resolveShortCue(exercise, WeightSet(UUID.randomUUID(), 6, 40.0, shortCue = "Set cue")),
        )
        assertEquals(
            "Legacy cue",
            resolveShortCue(exercise, WeightSet(UUID.randomUUID(), 6, 40.0, note = "Legacy cue")),
        )
        assertEquals("Stay tight", resolveShortCue(exercise, WeightSet(UUID.randomUUID(), 6, 40.0)))
    }

    @Test
    fun `explicit empty cue and note suppress exercise defaults`() {
        assertEquals(
            "",
            resolveShortCue(exercise, WeightSet(UUID.randomUUID(), 6, 40.0, shortCue = "")),
        )
        assertEquals(
            "",
            resolveFullNote(exercise, WeightSet(UUID.randomUUID(), 6, 40.0, fullNote = "")),
        )
    }

    @Test
    fun `full note prefers set note then placement note then exercise notes`() {
        assertEquals(
            "Set note",
            resolveFullNote(
                exercise.copy(placementNotes = "Placement note"),
                WeightSet(UUID.randomUUID(), 6, 40.0, fullNote = "Set note"),
            ),
        )
        assertEquals(
            "Placement note",
            resolveFullNote(
                exercise.copy(placementNotes = "Placement note"),
                WeightSet(UUID.randomUUID(), 6, 40.0),
            ),
        )
        assertEquals(
            "Brace before each rep",
            resolveFullNote(exercise, WeightSet(UUID.randomUUID(), 6, 40.0)),
        )
    }
}
