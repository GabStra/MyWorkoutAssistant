package com.gabstra.myworkoutassistant.shared.viewmodels

import androidx.compose.runtime.MutableState
import androidx.compose.runtime.mutableStateOf
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.initializeSetData
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.coroutines.TestDispatcherProvider
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.workout.assembly.WorkoutSupersetAssemblyService
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateContainer
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateMachine
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateSequenceItem
import com.gabstra.myworkoutassistant.shared.workout.timer.WorkoutTimerService
import com.gabstra.myworkoutassistant.shared.workout.ui.WorkoutSessionPhase
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import com.gabstra.myworkoutassistant.shared.workoutcomponents.SupersetCadenceMode
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.time.LocalDate
import java.util.UUID

/**
 * Focused regressions for the shared "will advancing complete the workout?" decision in a
 * rotating (MEMBER) EMOM superset.
 *
 * The flattened list is stored in member order, not slot order. With a shuffled
 * [WorkoutViewModel.getSupersetRotationOrder] the flattened last index is not the last
 * logical slot and `currentIndex + 1` is not the next member. The old prediction compared
 * `currentIndex` with `allStates.lastIndex` before the cadence decision, so at the flattened
 * last index it reported completion while a real member slot (and a cadence hold) remained.
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [30])
@OptIn(ExperimentalCoroutinesApi::class)
class WorkoutViewModelNextStateTransitionTest {

    private lateinit var viewModel: TestWorkoutViewModel
    private lateinit var selectedWorkoutState: MutableState<Workout>
    private lateinit var workoutStateFlow: MutableStateFlow<WorkoutState>
    private lateinit var sessionPhaseFlow: MutableStateFlow<WorkoutSessionPhase>
    private lateinit var activeSupersetTimerFlow: MutableStateFlow<WorkoutViewModel.SupersetTimerInfo?>
    private lateinit var rotationOrders: MutableMap<UUID, List<Int>>
    private lateinit var timerUiStates: MutableStateFlow<Map<UUID, WorkoutTimerService.TimerUiState>>

    @Before
    fun setup() {
        val dispatcher = UnconfinedTestDispatcher()
        Dispatchers.setMain(dispatcher)
        viewModel = TestWorkoutViewModel(TestDispatcherProvider(dispatcher))

        selectedWorkoutState = field("_selectedWorkout")
        workoutStateFlow = field("_workoutState")
        sessionPhaseFlow = field("_sessionPhase")
        activeSupersetTimerFlow = field("_activeSupersetTimer")
        rotationOrders = field("supersetRotationOrders")

        val timerUiStatesField = WorkoutTimerService::class.java.getDeclaredField("_timerUiStates")
        timerUiStatesField.isAccessible = true
        @Suppress("UNCHECKED_CAST")
        timerUiStates = timerUiStatesField.get(viewModel.workoutTimerService)
            as MutableStateFlow<Map<UUID, WorkoutTimerService.TimerUiState>>
    }

    @After
    fun tearDown() {
        viewModel.workoutTimerService.unregisterAll()
        Dispatchers.resetMain()
    }

    @Test
    fun shuffledRotation_flattenedLastIndexWithNextSlot_holdsInsteadOfCompleting() {
        // Stored order is A1 B1 A2 B2 (flat last index = B2). With order [1, 0] the slots are
        // B1(slot0) A1(slot1) B2(slot2) A2(slot3); flat lastIndex is slot 2, so A2 remains.
        val superset = supersetOf(memberCount = 2, setsPerMember = 2)
        installSupersetSession(
            superset = superset,
            order = listOf(1, 0),
            remainingMillis = 3_100,
            startIndexAtFlattenedLast = true,
        )

        val machineBefore = viewModel.stateMachine!!
        assertEquals(machineBefore.allStates.lastIndex, machineBefore.currentIndex)
        assertEquals(2, machineBefore.findSupersetSlotOfIndex(superset.id, machineBefore.currentIndex, listOf(1, 0)))
        assertEquals(4, machineBefore.supersetSlotCount(superset.id))

        assertFalse(
            "Flat lastIndex is not the last logical slot, so this cannot complete",
            viewModel.isNextStateCompleted()
        )

        viewModel.goToNextState()

        val afterHold = viewModel.stateMachine!!
        val holdRest = afterHold.currentState as? WorkoutState.Rest
        assertTrue("Expected a cadence hold rest, got ${afterHold.currentState}", holdRest?.isCadenceHold == true)
        assertEquals(4, ((holdRest?.set as? RestSet)?.timeInSeconds) ?: -1)
        assertFalse(viewModel.workoutState.value is WorkoutState.Completed)
        // The hold is the new last item, but a next logical slot still exists.
        assertFalse(
            "A live hold before the next logical slot must not be predicted as completion",
            viewModel.isNextStateCompleted()
        )
    }

    @Test
    fun shuffledRotation_lastLogicalSlot_completesWithoutRepeatingConsumedMember() {
        val superset = supersetOf(memberCount = 2, setsPerMember = 2)
        val order = listOf(1, 0)
        val machine = machineFor(superset)
        val lastSlotIndex = machine.findSupersetSetIndexForSlot(superset.id, 3, order)!!
        installSupersetSession(
            superset = superset,
            order = order,
            remainingMillis = 3_100,
            startIndex = lastSlotIndex,
        )

        assertTrue(
            "The last logical slot must complete even though it is not the flattened last index",
            viewModel.isNextStateCompleted()
        )

        viewModel.goToNextState()

        assertTrue(viewModel.workoutState.value is WorkoutState.Completed)
        val finalMachine = viewModel.stateMachine!!
        assertEquals(lastSlotIndex, finalMachine.currentIndex)
        assertNotEquals(
            "Completion must not walk back into the already-consumed stored neighbour",
            machine.findSupersetSetIndexForSlot(superset.id, 2, order),
            finalMachine.currentIndex,
        )
    }

    @Test
    fun shuffledRotation_fullSlotSequence_completesOnlyAtLastSlot() {
        val superset = supersetOf(memberCount = 2, setsPerMember = 2)
        val order = listOf(1, 0)
        val slotCount = machineFor(superset).supersetSlotCount(superset.id)
        val slotIndexes = (0 until slotCount).map {
            machineFor(superset).findSupersetSetIndexForSlot(superset.id, it, order)!!
        }
        assertEquals("Every slot must map to a unique set", slotCount, slotIndexes.toSet().size)

        slotIndexes.forEachIndexed { slot, index ->
            installSupersetSession(
                superset = superset,
                order = order,
                remainingMillis = 3_100,
                startIndex = index,
            )
            assertEquals(
                "Completion must be predicted only at the last logical slot (slot $slot)",
                slot == slotCount - 1,
                viewModel.isNextStateCompleted()
            )
        }
    }

    @Test
    fun shuffledRotation_atOneSecondEdge_jumpsToNextSlotWithoutHold() {
        val superset = supersetOf(memberCount = 2, setsPerMember = 2)
        val order = listOf(1, 0)
        val machine = machineFor(superset)
        val firstSlotIndex = machine.findSupersetSetIndexForSlot(superset.id, 0, order)!!
        val nextSlotIndex = machine.findSupersetSetIndexForSlot(superset.id, 1, order)!!
        installSupersetSession(
            superset = superset,
            order = order,
            remainingMillis = 1_000,
            startIndex = firstSlotIndex,
        )
        val stateCountBefore = viewModel.stateMachine!!.allStates.size

        assertFalse(viewModel.isNextStateCompleted())

        viewModel.goToNextState()

        val after = viewModel.stateMachine!!
        assertEquals("Within the last second the slot step wins, not a hold", stateCountBefore, after.allStates.size)
        assertEquals(nextSlotIndex, after.currentIndex)
        assertEquals(firstSlotIndex, machine.findSupersetSetIndexForSlot(superset.id, 0, order)!!)
    }

    @Test
    fun shuffledRotation_followedByAnotherComponent_advancesInsteadOfCompleting() {
        val superset = supersetOf(memberCount = 2, setsPerMember = 1)
        val trailingSuperset = supersetOf(memberCount = 1, setsPerMember = 1)
        val order = listOf(1, 0)
        val machine = machineFor(superset)
        val lastSlotIndex = machine.findSupersetSetIndexForSlot(superset.id, 1, order)!!
        installSupersetSession(
            superset = superset,
            order = order,
            remainingMillis = 3_100,
            startIndex = lastSlotIndex,
            trailingSuperset = trailingSuperset,
        )

        assertFalse(
            "A MEMBER block followed by another component is not the workout end",
            viewModel.isNextStateCompleted()
        )

        viewModel.goToNextState()

        assertFalse(viewModel.workoutState.value is WorkoutState.Completed)
        assertEquals(
            "The last slot must leave the MEMBER block into the next component",
            trailingSuperset.id,
            viewModel.stateMachine!!.getCurrentSupersetContainer()?.supersetId,
        )
    }

    @Test
    fun shuffledRotation_followedByNextExercise_jumpsToNextSequenceItem() {
        val superset = supersetOf(memberCount = 2, setsPerMember = 1)
        val order = listOf(1, 0)
        val machine = machineFor(superset)
        val lastSlotIndex = machine.findSupersetSetIndexForSlot(superset.id, 1, order)!!
        installSupersetSession(
            superset = superset,
            order = order,
            remainingMillis = 3_100,
            startIndex = lastSlotIndex,
            trailingRestBetweenExercises = true,
        )

        val range = viewModel.stateMachine!!.getSupersetFlatRange(superset.id)!!
        assertFalse(
            "The between-exercises boundary after a MEMBER block is not workout completion",
            viewModel.isNextStateCompleted()
        )

        viewModel.goToNextState()

        assertFalse(viewModel.workoutState.value is WorkoutState.Completed)
        assertEquals(
            "The last slot must land on the next sequence item, not repeat a member",
            range.second,
            viewModel.stateMachine!!.currentIndex,
        )
        assertTrue(viewModel.stateMachine!!.currentState is WorkoutState.Rest)
    }

    @Test
    fun storedRotationOrder_lastSetCompletesImmediately() {
        val superset = supersetOf(memberCount = 2, setsPerMember = 2)
        installSupersetSession(
            superset = superset,
            order = emptyList(),
            remainingMillis = 3_100,
            startIndexAtFlattenedLast = true,
        )

        assertTrue(viewModel.isNextStateCompleted())

        viewModel.goToNextState()

        assertTrue(viewModel.workoutState.value is WorkoutState.Completed)
    }

    @Test
    fun amrapLastState_loopsInsteadOfCompleting() {
        val superset = supersetOf(memberCount = 2, setsPerMember = 1, amrap = true)
        installSupersetSession(
            superset = superset,
            order = emptyList(),
            remainingMillis = null,
            startIndexAtFlattenedLast = true,
        )
        activeSupersetTimerFlow.value = WorkoutViewModel.SupersetTimerInfo(
            supersetId = superset.id,
            isCadence = false,
            totalRounds = null,
        )

        val machineBefore = viewModel.stateMachine!!
        val range = machineBefore.getSupersetFlatRange(superset.id)!!
        assertEquals(range.second - 1, machineBefore.currentIndex)
        assertFalse(
            "A live AMRAP cap keeps the workout from completing",
            viewModel.isNextStateCompleted()
        )

        viewModel.goToNextState()

        val afterLoop = viewModel.stateMachine!!
        assertEquals("AMRAP must re-present the round from its first state", range.first, afterLoop.currentIndex)
        assertFalse(viewModel.workoutState.value is WorkoutState.Completed)
        assertEquals(
            2u,
            (afterLoop.currentState as WorkoutState.Set).supersetRound,
        )
    }

    private fun machineFor(superset: Superset): WorkoutStateMachine {
        val states = WorkoutSupersetAssemblyService().assemblePreviewChildStates(superset)
        return WorkoutStateMachine.fromSequence(
            listOf(
                WorkoutStateSequenceItem.Container(
                    WorkoutStateContainer.SupersetState(superset.id, states.toMutableList())
                )
            )
        )
    }

    private fun installSupersetSession(
        superset: Superset,
        order: List<Int>,
        remainingMillis: Int?,
        startIndexAtFlattenedLast: Boolean = false,
        startIndex: Int? = null,
        trailingSuperset: Superset? = null,
        trailingRestBetweenExercises: Boolean = false,
    ) {
        val states = WorkoutSupersetAssemblyService().assemblePreviewChildStates(superset)
        val items = mutableListOf<WorkoutStateSequenceItem>(
            WorkoutStateSequenceItem.Container(
                WorkoutStateContainer.SupersetState(superset.id, states.toMutableList())
            )
        )
        if (trailingSuperset != null) {
            val trailingStates = WorkoutSupersetAssemblyService().assemblePreviewChildStates(trailingSuperset)
            items.add(
                WorkoutStateSequenceItem.Container(
                    WorkoutStateContainer.SupersetState(trailingSuperset.id, trailingStates.toMutableList())
                )
            )
        }
        if (trailingRestBetweenExercises) {
            val restSet = RestSet(UUID.randomUUID(), 30)
            items.add(
                WorkoutStateSequenceItem.RestBetweenExercises(
                    WorkoutState.Rest(
                        set = restSet,
                        order = 1u,
                        currentSetDataState = mutableStateOf(initializeSetData(restSet)),
                    )
                )
            )
        }
        val resolvedStart = startIndex
            ?: if (startIndexAtFlattenedLast) states.lastIndex else 0
        val machine = WorkoutStateMachine.fromSequence(items, startIndex = resolvedStart)
        viewModel.stateMachine = machine
        selectedWorkoutState.value = Workout(
            id = UUID.randomUUID(),
            name = "Cadence prediction test",
            description = "",
            workoutComponents = listOfNotNull(superset, trailingSuperset),
            order = 0,
            creationDate = LocalDate.now(),
            globalId = UUID.randomUUID(),
            type = 0,
        )
        rotationOrders.clear()
        if (order.isNotEmpty()) rotationOrders[superset.id] = order
        workoutStateFlow.value = machine.currentState
        sessionPhaseFlow.value = WorkoutSessionPhase.ACTIVE
        timerUiStates.value = if (remainingMillis == null) {
            emptyMap()
        } else {
            mapOf(
                superset.id to WorkoutTimerService.TimerUiState(
                    setId = superset.id,
                    timerType = WorkoutTimerService.TimerType.SUPERSET_ROUND_CADENCE,
                    displaySeconds = (remainingMillis + 999) / 1000,
                    displayMillis = remainingMillis,
                    startValue = remainingMillis,
                    isRunning = true,
                )
            )
        }
    }

    private fun supersetOf(
        memberCount: Int,
        setsPerMember: Int,
        amrap: Boolean = false,
    ): Superset {
        val exercises = (1..memberCount).map { memberIndex ->
            Exercise(
                id = UUID.randomUUID(),
                enabled = true,
                name = "Member $memberIndex",
                notes = "",
                sets = (1..setsPerMember).map { WeightSet(UUID.randomUUID(), 5, 20.0) },
                exerciseType = ExerciseType.WEIGHT,
                minReps = 5,
                maxReps = 8,
                lowerBoundMaxHRPercent = null,
                upperBoundMaxHRPercent = null,
                equipmentId = null,
                bodyWeightPercentage = null,
                generateWarmUpSets = false,
                keepScreenOn = false,
                showCountDownTimer = false,
                requiresLoadCalibration = false,
                intraSetRestInSeconds = null,
            )
        }
        return Superset(
            id = UUID.randomUUID(),
            enabled = true,
            exercises = exercises,
            restSecondsByExercise = exercises.associate { it.id to 0 },
            timeCapSeconds = if (amrap) 600 else null,
            roundDurationSeconds = 60,
            amrap = amrap,
            cadenceMode = SupersetCadenceMode.MEMBER,
        )
    }

    private inline fun <reified T> field(name: String): T {
        val declared = WorkoutViewModel::class.java.getDeclaredField(name)
        declared.isAccessible = true
        return declared.get(viewModel) as T
    }

    /** Avoids rebuilding the full UI graph; the transition under test does not depend on it. */
    private class TestWorkoutViewModel(
        dispatchers: com.gabstra.myworkoutassistant.shared.coroutines.DispatcherProvider,
    ) : WorkoutViewModel(dispatchers) {
        override fun rebuildScreenState() = Unit
    }
}
