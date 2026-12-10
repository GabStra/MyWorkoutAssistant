package com.gabstra.myworkoutassistant.shared.workout

import com.gabstra.myworkoutassistant.shared.sets.Set
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise

/** Null inherits; an explicitly empty set value suppresses the exercise default. */
fun resolveShortCue(exercise: Exercise, set: Set): String? =
    set.shortCue ?: set.note ?: exercise.shortCue

/** Existing exercise notes remain the full-note default for old workouts. */
fun resolveFullNote(exercise: Exercise, set: Set): String =
    set.fullNote ?: exercise.placementNotes ?: exercise.notes
