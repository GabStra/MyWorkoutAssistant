package com.gabstra.myworkoutassistant.data

enum class Screen(val route: String) {
    WorkoutSelection("workoutSelection"),
    WorkoutDetail("workoutDetail"),
    WorkoutExercises("workoutExercises"),
    LastSessionExercises("lastSessionExercises"),
    Workout("workout"),
    FreeformRecording("freeformRecording"),
    Loading("loading"),
}
