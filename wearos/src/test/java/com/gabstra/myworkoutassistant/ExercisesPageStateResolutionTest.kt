package com.gabstra.myworkoutassistant

import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.composables.ExerciseSetsHeaderType
import com.gabstra.myworkoutassistant.composables.ExerciseTable
import com.gabstra.myworkoutassistant.composables.ExercisesPagePreparedRows
import com.gabstra.myworkoutassistant.composables.ExercisesPageRowContentType
import com.gabstra.myworkoutassistant.composables.ExercisesPageRowModel
import com.gabstra.myworkoutassistant.composables.ExercisesPageFittedRows
import com.gabstra.myworkoutassistant.composables.ExercisesPageRowLabels
import com.gabstra.myworkoutassistant.composables.RepCountFormatter
import com.gabstra.myworkoutassistant.composables.buildExercisesPagePreparedRows
import com.gabstra.myworkoutassistant.composables.workout.pages.ExercisesPageItem
import com.gabstra.myworkoutassistant.composables.workout.pages.buildExercisesPageItems
import com.gabstra.myworkoutassistant.composables.workout.pages.resolveExercisesPageActiveState
import com.gabstra.myworkoutassistant.composables.workout.pages.resolveExercisesPageCurrentItemIndex
import com.gabstra.myworkoutassistant.composables.workout.pages.resolveExercisesPageDisplayCounter
import com.gabstra.myworkoutassistant.composables.workout.pages.resolveExercisesPageScrollTargetIndex
import com.gabstra.myworkoutassistant.composables.workout.pages.resolveExercisesPageItemIndex
import com.gabstra.myworkoutassistant.shared.workout.display.toExerciseSetDisplayRowOrNull
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.screens.setCurrentWorkoutState
import com.gabstra.myworkoutassistant.screens.setFieldValue
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.workout.state.ExerciseChildItem
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateContainer
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateMachine
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateSequenceItem
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.UUID

class ExercisesPageStateResolutionTest {

    @Test
    fun onlyDedicatedWeightHeaderReplacesUnitOnSetValues() {
        val weight = ExercisesPageRowModel(
            0, "weight", ExercisesPageRowContentType.Set, valueText = "20", repsText = AnnotatedString("12")
        )
        val time = ExercisesPageRowModel(1, "time", ExercisesPageRowContentType.Set, valueText = "00:30")
        val strength = ExercisesPagePreparedRows(listOf(weight), setIndex = 0)
        assertEquals(ExerciseSetsHeaderType.WEIGHT, strength.headerType)
        assertEquals("20", strength.formattedValue(weight).text)
        assertEquals("20\u202fkg", strength.copy(showHeader = false).formattedValue(weight).text)

        val mixed = strength.copy(rowModels = listOf(weight, time))
        assertEquals(ExerciseSetsHeaderType.MIXED, mixed.headerType)
        assertEquals("20\u202fkg", mixed.formattedValue(weight).text)
        assertEquals("00:30", mixed.formattedValue(time).text)
        assertEquals("BW", mixed.formattedValue(weight.copy(valueText = "BW")).text)
    }

    @Test
    fun `returning to a table reuses fits until dimensions, set data or selection change`() {
        val exercise = createExercise(name = "Press")
        val first = createSetState(exercise.id)
        val second = createSetState(exercise.id).copy(setIndex = 2u)
        val container = WorkoutStateContainer.ExerciseState(
            exercise.id, mutableListOf(ExerciseChildItem.Normal(first), ExerciseChildItem.Normal(second))
        )
        val model = createViewModelWithSequence(
            listOf(exercise), listOf(WorkoutStateSequenceItem.Container(container)), first
        )
        val labels = ExercisesPageRowLabels(
            RepCountFormatter("/side"), "TBD", "BW", "Warmup", "Pending", "Load", "RIR"
        )
        var fits = 0
        val table = ExerciseTable { rows, _, height ->
            fits++
            ExercisesPageFittedRows(height, rows, emptyMap())
        }
        fun rows(active: WorkoutState.Set = first) =
            buildExercisesPagePreparedRows(table, model, exercise, active.set, active, labels)

        val initial = table.fit(rows(), 160.dp, 23.dp)
        assertSame(initial, table.fit(rows(), 160.dp, 23.dp))
        table.fit(rows(), 155.dp, 23.dp)
        table.fit(rows(), 155.dp, 22.dp)
        assertEquals(3, fits)

        first.currentSetData = WeightSetData(actualReps = 12, actualWeight = 65.0, volume = 780.0)
        val edited = table.fit(rows(), 155.dp, 22.dp)
        assertEquals(4, fits)
        assertEquals("12", edited.preparedRows.rowModels.first().repsText?.text)
        assertEquals("8", initial.preparedRows.rowModels.first().repsText?.text)
        assertEquals(1, rows(second).setIndex)
    }

    @Test
    fun `first set shows the scrolling header and later sets target their own row`() {
        assertEquals(0, resolveExercisesPageScrollTargetIndex(selectedSetIndex = 0))
        assertEquals(2, resolveExercisesPageScrollTargetIndex(selectedSetIndex = 1))
    }

    @Test
    fun `intra exercise rest state resolves to next executable state for exercises page`() {
        val upcomingSetState = createSetState()
        val restState = createRestState(nextState = upcomingSetState)

        val resolvedState = resolveExercisesPageActiveState(workoutState = restState)

        assertSame(upcomingSetState, resolvedState)
    }

    @Test
    fun `rest state falls back to provided set state when next state is missing`() {
        val fallbackSetState = createSetState()
        val restState = createRestState(nextState = null)

        val resolvedState = resolveExercisesPageActiveState(
            workoutState = restState,
            fallbackSetState = fallbackSetState
        )

        assertSame(fallbackSetState, resolvedState)
    }

    @Test
    fun `rest between exercises remains current state for exercises page`() {
        val upcomingSetState = createSetState()
        val interExerciseRestState = createRestState(
            exerciseId = null,
            nextState = upcomingSetState
        )

        val resolvedState = resolveExercisesPageActiveState(workoutState = interExerciseRestState)

        assertSame(interExerciseRestState, resolvedState)
    }

    @Test
    fun `rest states are included in exercise display rows`() {
        val restState = createRestState(nextState = null)

        val displayRow = toExerciseSetDisplayRowOrNull(restState)

        assertNotNull(displayRow)
    }

    @Test
    fun `non rest state remains unchanged`() {
        val setState = createSetState()

        val resolvedState = resolveExercisesPageActiveState(workoutState = setState)

        assertSame(setState, resolvedState)
    }

    @Test
    fun `exercises page inserts rest page between exercise containers`() {
        val firstExercise = createExercise(name = "Bench Press")
        val secondExercise = createExercise(name = "Row")
        val firstSet = createSetState(exerciseId = firstExercise.id)
        val secondSet = createSetState(exerciseId = secondExercise.id)
        val restState = createRestState(exerciseId = null, nextState = secondSet)
        val viewModel = createViewModelWithSequence(
            exercises = listOf(firstExercise, secondExercise),
            sequence = listOf(
                WorkoutStateSequenceItem.Container(
                    WorkoutStateContainer.ExerciseState(
                        exerciseId = firstExercise.id,
                        childItems = mutableListOf(ExerciseChildItem.Normal(firstSet))
                    )
                ),
                WorkoutStateSequenceItem.RestBetweenExercises(restState),
                WorkoutStateSequenceItem.Container(
                    WorkoutStateContainer.ExerciseState(
                        exerciseId = secondExercise.id,
                        childItems = mutableListOf(ExerciseChildItem.Normal(secondSet))
                    )
                )
            ),
            currentState = restState
        )

        val items = buildExercisesPageItems(viewModel)

        assertEquals(3, items.size)
        assertEquals(ExercisesPageItem.ExercisePage(firstExercise), items[0])
        assertTrue(items[1] is ExercisesPageItem.RestPage)
        assertEquals(ExercisesPageItem.ExercisePage(secondExercise), items[2])
        val restPage = items[1] as ExercisesPageItem.RestPage
        assertEquals(AnnotatedString(firstExercise.name), restPage.previousDisplayName)
        assertEquals(AnnotatedString(secondExercise.name), restPage.nextDisplayName)
    }

    @Test
    fun `current item index points to inter exercise rest page when active`() {
        val firstExercise = createExercise(name = "Bench Press")
        val secondExercise = createExercise(name = "Row")
        val firstSet = createSetState(exerciseId = firstExercise.id)
        val secondSet = createSetState(exerciseId = secondExercise.id)
        val restState = createRestState(exerciseId = null, nextState = secondSet)
        val viewModel = createViewModelWithSequence(
            exercises = listOf(firstExercise, secondExercise),
            sequence = listOf(
                WorkoutStateSequenceItem.Container(
                    WorkoutStateContainer.ExerciseState(
                        exerciseId = firstExercise.id,
                        childItems = mutableListOf(ExerciseChildItem.Normal(firstSet))
                    )
                ),
                WorkoutStateSequenceItem.RestBetweenExercises(restState),
                WorkoutStateSequenceItem.Container(
                    WorkoutStateContainer.ExerciseState(
                        exerciseId = secondExercise.id,
                        childItems = mutableListOf(ExerciseChildItem.Normal(secondSet))
                    )
                )
            ),
            currentState = restState
        )
        val items = buildExercisesPageItems(viewModel)

        val index = resolveExercisesPageCurrentItemIndex(
            items = items,
            workoutState = restState,
            fallbackSetState = secondSet,
            viewModel = viewModel
        )

        assertEquals(1, index)
    }

    @Test
    fun `selected next exercise is reachable while inter exercise rest is active`() {
        val firstExercise = createExercise(name = "Bench Press")
        val secondExercise = createExercise(name = "Row")
        val firstSet = createSetState(exerciseId = firstExercise.id)
        val secondSet = createSetState(exerciseId = secondExercise.id)
        val restState = createRestState(exerciseId = null, nextState = secondSet)
        val viewModel = createViewModelWithSequence(
            exercises = listOf(firstExercise, secondExercise),
            sequence = listOf(
                WorkoutStateSequenceItem.Container(
                    WorkoutStateContainer.ExerciseState(
                        exerciseId = firstExercise.id,
                        childItems = mutableListOf(ExerciseChildItem.Normal(firstSet))
                    )
                ),
                WorkoutStateSequenceItem.RestBetweenExercises(restState),
                WorkoutStateSequenceItem.Container(
                    WorkoutStateContainer.ExerciseState(
                        exerciseId = secondExercise.id,
                        childItems = mutableListOf(ExerciseChildItem.Normal(secondSet))
                    )
                )
            ),
            currentState = restState
        )
        val items = buildExercisesPageItems(viewModel)

        val index = resolveExercisesPageItemIndex(
            items = items,
            selectedExercise = secondExercise,
            viewModel = viewModel
        )

        assertEquals(2, index)
    }

    @Test
    fun `display counter excludes inter exercise rest pages`() {
        val firstExercise = createExercise(name = "Bench Press")
        val secondExercise = createExercise(name = "Row")
        val firstSet = createSetState(exerciseId = firstExercise.id)
        val secondSet = createSetState(exerciseId = secondExercise.id)
        val restState = createRestState(exerciseId = null, nextState = secondSet)
        val viewModel = createViewModelWithSequence(
            exercises = listOf(firstExercise, secondExercise),
            sequence = listOf(
                WorkoutStateSequenceItem.Container(
                    WorkoutStateContainer.ExerciseState(
                        exerciseId = firstExercise.id,
                        childItems = mutableListOf(ExerciseChildItem.Normal(firstSet))
                    )
                ),
                WorkoutStateSequenceItem.RestBetweenExercises(restState),
                WorkoutStateSequenceItem.Container(
                    WorkoutStateContainer.ExerciseState(
                        exerciseId = secondExercise.id,
                        childItems = mutableListOf(ExerciseChildItem.Normal(secondSet))
                    )
                )
            ),
            currentState = restState
        )
        val items = buildExercisesPageItems(viewModel)

        val counter = resolveExercisesPageDisplayCounter(
            items = items,
            selectedPageIndex = 1
        )

        assertEquals("2/2", counter)
    }

    @Test
    fun `rest page uses superset page naming for next container`() {
        val firstExercise = createExercise(name = "Bench Press")
        val supersetFirst = createExercise(name = "Curl")
        val supersetSecond = createExercise(name = "Tricep Extension")
        val firstSet = createSetState(exerciseId = firstExercise.id)
        val supersetSet = createSetState(exerciseId = supersetFirst.id)
        val restState = createRestState(exerciseId = null, nextState = supersetSet)
        val supersetId = UUID.randomUUID()
        val viewModel = createViewModelWithSequence(
            exercises = listOf(firstExercise, supersetFirst, supersetSecond),
            sequence = listOf(
                WorkoutStateSequenceItem.Container(
                    WorkoutStateContainer.ExerciseState(
                        exerciseId = firstExercise.id,
                        childItems = mutableListOf(ExerciseChildItem.Normal(firstSet))
                    )
                ),
                WorkoutStateSequenceItem.RestBetweenExercises(restState),
                WorkoutStateSequenceItem.Container(
                    WorkoutStateContainer.SupersetState(
                        supersetId = supersetId,
                        childStates = mutableListOf(supersetSet)
                    )
                )
            ),
            currentState = restState,
            supersetIdByExerciseId = mapOf(
                supersetFirst.id to supersetId,
                supersetSecond.id to supersetId
            ),
            exercisesBySupersetId = mapOf(supersetId to listOf(supersetFirst, supersetSecond))
        )

        val items = buildExercisesPageItems(viewModel)
        val restPage = items[1] as ExercisesPageItem.RestPage

        assertEquals(AnnotatedString(firstExercise.name), restPage.previousDisplayName)
        assertEquals(
            AnnotatedString("Curl (A) ↔ Tricep Extension (B)"),
            restPage.nextDisplayName
        )
    }

    private fun createViewModelWithSequence(
        exercises: List<Exercise>,
        sequence: List<WorkoutStateSequenceItem>,
        currentState: WorkoutState,
        supersetIdByExerciseId: Map<UUID, UUID> = emptyMap(),
        exercisesBySupersetId: Map<UUID, List<Exercise>> = emptyMap(),
    ): AppViewModel {
        val viewModel = AppViewModel()
        viewModel.exercisesById = exercises.associateBy { it.id }
        viewModel.supersetIdByExerciseId = supersetIdByExerciseId
        viewModel.exercisesBySupersetId = exercisesBySupersetId
        val stateMachine = WorkoutStateMachine.fromSequence(sequence, startIndex = sequence
            .flatMap { item ->
                when (item) {
                    is WorkoutStateSequenceItem.Container -> when (val container = item.container) {
                        is WorkoutStateContainer.ExerciseState -> container.childItems.flatMap { childItem ->
                            when (childItem) {
                                is ExerciseChildItem.Normal -> listOf(childItem.state)
                                is ExerciseChildItem.CalibrationExecutionBlock -> childItem.childStates
                                is ExerciseChildItem.LoadSelectionBlock -> childItem.childStates
                                is ExerciseChildItem.UnilateralSetBlock -> childItem.childStates
                            }
                        }
                        is WorkoutStateContainer.SupersetState -> container.childStates
                    }
                    is WorkoutStateSequenceItem.RestBetweenExercises -> listOf(item.rest)
                }
            }.indexOf(currentState))
        setFieldValue(viewModel, "stateMachine", stateMachine)
        setCurrentWorkoutState(viewModel, currentState)
        return viewModel
    }

    private fun createExercise(
        id: UUID = UUID.randomUUID(),
        name: String,
    ): Exercise {
        return Exercise(
            id = id,
            enabled = true,
            name = name,
            notes = "",
            sets = emptyList(),
            exerciseType = ExerciseType.WEIGHT,
            minReps = 6,
            maxReps = 10,
            lowerBoundMaxHRPercent = null,
            upperBoundMaxHRPercent = null,
            equipmentId = null,
            bodyWeightPercentage = null,
            generateWarmUpSets = false,
            keepScreenOn = false,
            showCountDownTimer = false,
            requiresLoadCalibration = false
        )
    }

    private fun createSetState(exerciseId: UUID = UUID.randomUUID()): WorkoutState.Set {
        val setData = WeightSetData(
            actualReps = 8,
            actualWeight = 60.0,
            volume = 480.0
        )
        return WorkoutState.Set(
            exerciseId = exerciseId,
            set = WeightSet(
                id = UUID.randomUUID(),
                reps = 8,
                weight = 60.0,
                subCategory = SetSubCategory.WorkSet
            ),
            setIndex = 1u,
            previousSetData = setData,
            currentSetDataState = mutableStateOf(setData),
            hasNoHistory = false,
            skipped = false,
            currentBodyWeight = 0.0,
            streak = 0,
            progressionState = null,
            isWarmupSet = false,
            equipmentId = null
        )
    }

    private fun createRestState(
        nextState: WorkoutState?,
        exerciseId: UUID? = UUID.randomUUID(),
    ): WorkoutState.Rest {
        return WorkoutState.Rest(
            set = RestSet(
                id = UUID.randomUUID(),
                timeInSeconds = 90,
                subCategory = SetSubCategory.WorkSet
            ),
            order = 2u,
            currentSetDataState = mutableStateOf(
                RestSetData(
                    startTimer = 90,
                    endTimer = 90
                )
            ),
            exerciseId = exerciseId,
            nextState = nextState
        )
    }
}
