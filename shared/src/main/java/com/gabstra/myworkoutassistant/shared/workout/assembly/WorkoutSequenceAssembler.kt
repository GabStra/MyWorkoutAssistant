package com.gabstra.myworkoutassistant.shared.workout.assembly

import com.gabstra.myworkoutassistant.shared.workout.state.ExerciseChildItem
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateContainer
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateSequenceItem
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateSequenceOps
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Rest
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import com.gabstra.myworkoutassistant.shared.workoutcomponents.WorkoutComponent
import com.gabstra.myworkoutassistant.shared.workout.session.WorkoutExecutableSets

/**
 * Builds the executable workout sequence from stored workout components.
 *
 * A container is only executable when it owns at least one state. Exercises without an
 * executable work set are valid authoring data, but they must not become phantom session pages
 * or make the flattened state list empty.
 */
internal object WorkoutSequenceAssembler {
    suspend fun assemble(
        components: List<WorkoutComponent>,
        exerciseChildItems: suspend (Exercise, List<Exercise>) -> List<ExerciseChildItem>,
        restItem: (Rest, Int) -> WorkoutStateSequenceItem,
        assembleSupersetStates: suspend (Superset, List<MutableList<WorkoutState>>) -> List<WorkoutState>,
    ): List<WorkoutStateSequenceItem> {
        val sequence = mutableListOf<WorkoutStateSequenceItem>()
        val processedExercises = mutableListOf<Exercise>()

        components.forEachIndexed { index, component ->
            when (component) {
                is Exercise -> {
                    if (!WorkoutExecutableSets.hasExecutableWorkSet(component)) return@forEachIndexed
                    val childItems = exerciseChildItems(component, processedExercises)
                    if (childItems.isNotEmpty()) {
                        sequence.add(
                            WorkoutStateSequenceItem.Container(
                                WorkoutStateContainer.ExerciseState(
                                    exerciseId = component.id,
                                    childItems = childItems.toMutableList(),
                                )
                            )
                        )
                    }
                    processedExercises.add(component)
                }

                is Rest -> sequence.add(restItem(component, index))

                is Superset -> {
                    // Members without an executable work set cannot take part in a round-based
                    // superset. Including them would make rounds = 0 and silently drop every
                    // partner's sets.
                    val executableMembers = component.exercises.filter {
                        WorkoutExecutableSets.hasExecutableWorkSet(it)
                    }
                    val queues = executableMembers.mapIndexed { supersetIndex, exercise ->
                        val priorExercises = if (supersetIndex == 0) {
                            processedExercises
                        } else {
                            processedExercises + executableMembers.take(supersetIndex)
                        }
                        WorkoutStateSequenceOps.flattenChildItems(
                            exerciseChildItems(exercise, priorExercises)
                        ).toMutableList()
                    }
                    val childStates = assembleSupersetStates(component, queues)
                    if (childStates.isNotEmpty()) {
                        sequence.add(
                            WorkoutStateSequenceItem.Container(
                                WorkoutStateContainer.SupersetState(
                                    supersetId = component.id,
                                    childStates = childStates.toMutableList(),
                                )
                            )
                        )
                    }
                    processedExercises.addAll(executableMembers)
                }
            }
        }

        return sequence.toList()
    }
}
