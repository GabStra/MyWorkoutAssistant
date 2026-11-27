package com.gabstra.myworkoutassistant.shared.workout.session

import androidx.compose.runtime.mutableStateOf
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.initializeSetData
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.workout.assembly.WorkoutSupersetAssemblyService
import com.gabstra.myworkoutassistant.shared.workout.assembly.WorkoutSequenceAssembler
import com.gabstra.myworkoutassistant.shared.workout.state.ExerciseChildItem
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateContainer
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateSequenceItem
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Rest
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import com.gabstra.myworkoutassistant.shared.workoutcomponents.WorkoutComponent
import java.time.LocalDate
import java.util.UUID
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class WorkoutExecutionBoundaryTest {

    private fun exercise(
        name: String,
        sets: List<com.gabstra.myworkoutassistant.shared.sets.Set> = emptyList(),
        enabled: Boolean = true,
    ) = Exercise(
        id = UUID.randomUUID(),
        enabled = enabled,
        name = name,
        notes = "",
        sets = sets,
        exerciseType = ExerciseType.WEIGHT,
        minReps = 5,
        maxReps = 12,
        lowerBoundMaxHRPercent = null,
        upperBoundMaxHRPercent = null,
        equipmentId = null,
        bodyWeightPercentage = null,
    )

    private fun restState(exercise: Exercise, index: Int): WorkoutState.Rest {
        val restSet = RestSet(UUID.randomUUID(), 30)
        return WorkoutState.Rest(
            set = restSet,
            order = index.toUInt(),
            currentSetDataState = mutableStateOf(RestSetData(startTimer = 30, endTimer = 0)),
            exerciseId = exercise.id,
        )
    }

    private fun workState(
        exercise: Exercise,
        set: com.gabstra.myworkoutassistant.shared.sets.Set,
        index: Int,
    ): WorkoutState.Set = WorkoutState.Set(
        exerciseId = exercise.id,
        set = set,
        setIndex = index.toUInt(),
        previousSetData = null,
        currentSetDataState = mutableStateOf(initializeSetData(set)),
        hasNoHistory = true,
        skipped = false,
        currentBodyWeight = 80.0,
        streak = 0,
        progressionState = null,
        isWarmupSet = false,
        equipmentId = null,
    )

    private suspend fun assemble(
        components: List<WorkoutComponent>,
        assembleSupersetStates: suspend (
            Superset,
            List<MutableList<WorkoutState>>,
        ) -> List<WorkoutState> = { _, queues -> queues.flatten().toMutableList() },
    ): List<WorkoutStateSequenceItem> {
        return WorkoutSequenceAssembler.assemble(
            components = components,
            exerciseChildItems = { exercise, _ ->
                exercise.sets.mapIndexed { index, set ->
                    ExerciseChildItem.Normal(
                        if (set is RestSet) restState(exercise, index)
                        else workState(exercise, set, index)
                    )
                }
            },
            restItem = { rest, index ->
                WorkoutStateSequenceItem.RestBetweenExercises(
                    WorkoutState.Rest(
                        set = RestSet(rest.id, rest.timeInSeconds),
                        order = index.toUInt(),
                        currentSetDataState = mutableStateOf(
                            RestSetData(startTimer = rest.timeInSeconds, endTimer = 0)
                        ),
                    )
                )
            },
            assembleSupersetStates = assembleSupersetStates,
        )
    }

    private fun exerciseContainers(sequence: List<WorkoutStateSequenceItem>) =
        sequence.mapNotNull { item ->
            (item as? WorkoutStateSequenceItem.Container)?.container
                as? WorkoutStateContainer.ExerciseState
        }

    private fun workout(components: List<WorkoutComponent>) = Workout(
        id = UUID.randomUUID(),
        name = "Boundary Test",
        description = "",
        workoutComponents = components,
        order = 0,
        creationDate = LocalDate.now(),
        globalId = UUID.randomUUID(),
        type = 0,
    )

    @Test
    fun sequenceProduction_skipsEmptyExerciseInsteadOfCreatingPhantomContainer() {
        val executable = exercise("Executable", listOf(WeightSet(UUID.randomUUID(), 8, 80.0)))
        val draft = exercise("Draft")

        val sequence = runBlocking { assemble(listOf(draft, executable)) }
        val containers = exerciseContainers(sequence)

        assertEquals(1, containers.size)
        assertEquals(executable.id, containers.single().exerciseId)
        assertTrue(containers.single().childItems.isNotEmpty())
    }

    @Test
    fun sequenceProduction_allExercisesEmpty_hasNoExecutableStates() {
        val sequence = runBlocking { assemble(listOf(exercise("Draft A"), exercise("Draft B"))) }

        assertTrue(sequence.isEmpty())
    }

    @Test
    fun sequenceProduction_emptySupersetIsNotAddedButPartialSupersetIsKeptForValidation() {
        val emptySuperset = Superset(
            id = UUID.randomUUID(),
            enabled = true,
            exercises = listOf(exercise("Empty Member")),
            restSecondsByExercise = emptyMap(),
        )
        val partialSuperset = Superset(
            id = UUID.randomUUID(),
            enabled = true,
            exercises = listOf(
                exercise("Valid Member", listOf(WeightSet(UUID.randomUUID(), 8, 80.0))),
                exercise("Draft Member"),
            ),
            restSecondsByExercise = emptyMap(),
        )

        val sequence = runBlocking { assemble(listOf(emptySuperset, partialSuperset)) }
        val supersets = sequence.mapNotNull { item ->
            (item as? WorkoutStateSequenceItem.Container)?.container
                as? WorkoutStateContainer.SupersetState
        }

        assertEquals(1, supersets.size)
        assertEquals(partialSuperset.id, supersets.single().supersetId)
        assertTrue(supersets.single().childStates.isNotEmpty())
        assertTrue(
            sequence.none { item ->
                val container = (item as? WorkoutStateSequenceItem.Container)?.container
                container is WorkoutStateContainer.ExerciseState && container.childItems.isEmpty()
            }
        )
    }

    @Test
    fun sequenceProduction_superset_dropsMembersWithoutWorkWithoutLosingPartnerWork() {
        val disabledDraft = exercise("Disabled Draft", emptyList(), enabled = false)
        val restOnly = exercise("Rest Only", listOf(RestSet(UUID.randomUUID(), 30)))
        val executable = exercise("Executable", listOf(WeightSet(UUID.randomUUID(), 8, 80.0)))
        val superset = Superset(
            id = UUID.randomUUID(),
            enabled = true,
            exercises = listOf(disabledDraft, restOnly, executable),
            restSecondsByExercise = emptyMap(),
        )

        val sequence = runBlocking {
            assemble(listOf(superset)) { preparedSuperset, queues ->
                WorkoutSupersetAssemblyService().assembleSupersetChildStates(preparedSuperset, queues)
            }
        }
        val supersets = sequence.mapNotNull { item ->
            (item as? WorkoutStateSequenceItem.Container)?.container
                as? WorkoutStateContainer.SupersetState
        }

        assertEquals(1, supersets.size)
        val workStates = supersets.single().childStates.filterIsInstance<WorkoutState.Set>()
        assertEquals(1, workStates.size)
        assertEquals(executable.id, workStates.single().exerciseId)
    }

    @Test
    fun supersetScheduling_ignoresEmptyMemberQueueInsteadOfDroppingPartnerWork() {
        val executable = exercise("Executable", listOf(WeightSet(UUID.randomUUID(), 8, 80.0)))
        val superset = Superset(
            id = UUID.randomUUID(),
            enabled = true,
            exercises = listOf(executable),
            restSecondsByExercise = emptyMap(),
        )
        val workSet = executable.sets.single()
        val states = WorkoutSupersetAssemblyService().assembleSupersetChildStates(
            superset = superset,
            queues = listOf(
                mutableListOf(workState(executable, workSet, 0)),
                mutableListOf(),
            )
        )

        assertEquals(1, states.filterIsInstance<WorkoutState.Set>().size)
    }

    @Test
    fun readiness_blocksWorkoutContainingEmptyExerciseAndNamesIt() {
        val draft = exercise("Draft Exercise")
        val readiness = WorkoutStartReadinessEvaluator.evaluate(
            workout(listOf(exercise("Bench Press", listOf(WeightSet(UUID.randomUUID(), 8, 80.0))), draft))
        )

        assertFalse(readiness.isReady)
        val blocker = readiness.blocker as? WorkoutStartBlocker.ExercisesWithoutSets
        assertEquals(listOf(draft.id), blocker?.exercises?.map { it.exerciseId })
        assertEquals(listOf("Draft Exercise"), blocker?.exercises?.map { it.exerciseName })
    }

    @Test
    fun readiness_blocksWorkoutWithNoEnabledComponents() {
        val readiness = WorkoutStartReadinessEvaluator.evaluate(
            workout(listOf(exercise("Disabled", enabled = false)))
        )

        assertFalse(readiness.isReady)
        assertEquals(WorkoutStartBlocker.NoExecutableExercises, readiness.blocker)
    }

    @Test
    fun readiness_allowsExecutableExercise() {
        val readiness = WorkoutStartReadinessEvaluator.evaluate(
            workout(listOf(exercise("Bench Press", listOf(WeightSet(UUID.randomUUID(), 8, 80.0)))))
        )

        assertTrue(readiness.isReady)
    }

    @Test
    fun readiness_blocksRestOnlyExerciseBecauseItHasNoWorkSet() {
        val restOnly = exercise("Rest Only", listOf(RestSet(UUID.randomUUID(), 30)))
        val readiness = WorkoutStartReadinessEvaluator.evaluate(workout(listOf(restOnly)))

        assertFalse(readiness.isReady)
        val blocker = readiness.blocker as? WorkoutStartBlocker.ExercisesWithoutSets
        assertEquals(listOf("Rest Only"), blocker?.exercises?.map { it.exerciseName })
    }

    @Test
    fun readiness_allowsRestComponentWorkoutBecauseItHasExecutableStates() {
        val readiness = WorkoutStartReadinessEvaluator.evaluate(
            workout(listOf(Rest(id = UUID.randomUUID(), enabled = true, timeInSeconds = 60)))
        )

        assertTrue(readiness.isReady)
    }

    @Test
    fun readiness_ignoresDisabledSupersetMemberWithoutSets() {
        val superset = Superset(
            id = UUID.randomUUID(),
            enabled = true,
            exercises = listOf(
                exercise("Disabled Draft", emptyList(), enabled = false),
                exercise("Valid Member", listOf(WeightSet(UUID.randomUUID(), 8, 80.0))),
            ),
            restSecondsByExercise = emptyMap(),
        )

        assertTrue(WorkoutStartReadinessEvaluator.evaluate(workout(listOf(superset))).isReady)
    }

    @Test
    fun readiness_blocksRestOnlySupersetMemberAndNamesIt() {
        val restOnly = exercise("Rest Only", listOf(RestSet(UUID.randomUUID(), 30)))
        val superset = Superset(
            id = UUID.randomUUID(),
            enabled = true,
            exercises = listOf(
                restOnly,
                exercise("Valid Member", listOf(WeightSet(UUID.randomUUID(), 8, 80.0))),
            ),
            restSecondsByExercise = emptyMap(),
        )

        val readiness = WorkoutStartReadinessEvaluator.evaluate(workout(listOf(superset)))

        assertFalse(readiness.isReady)
        val blocker = readiness.blocker as? WorkoutStartBlocker.ExercisesWithoutSets
        assertEquals(listOf("Rest Only"), blocker?.exercises?.map { it.exerciseName })
    }
}
