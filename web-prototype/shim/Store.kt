package com.gabstra.myworkoutassistant.shared

import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise

/** Only what the progression decision reads; the app's classes are database entities. */
class ExerciseInfo(val sessionFailedCounter: UInt, val completedSessionsSinceDeload: UInt, val lastSessionWasDeload: Boolean)
class WorkoutStore(val deloadConfig: DeloadConfig)
