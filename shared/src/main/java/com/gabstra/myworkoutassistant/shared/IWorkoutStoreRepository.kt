package com.gabstra.myworkoutassistant.shared

interface IWorkoutStoreRepository {
    fun getWorkoutStore(): WorkoutStore
    fun saveWorkoutStore(workoutStore: WorkoutStore)
    fun saveWorkoutStoreFromJson(workoutStoreJson : String)

    /** Atomically apply a transformation when the repository supports serialized updates. */
    fun updateWorkoutStoreAtomically(transform: (WorkoutStore) -> WorkoutStore?): WorkoutStore? = synchronized(this) {
        transform(getWorkoutStore())?.also { saveWorkoutStore(it) }
    }
}
