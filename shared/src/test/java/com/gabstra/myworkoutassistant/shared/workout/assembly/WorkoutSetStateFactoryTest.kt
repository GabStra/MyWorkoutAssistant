package com.gabstra.myworkoutassistant.shared.workout.assembly

import com.gabstra.myworkoutassistant.shared.typeconverters.SetDataTypeConverter
import com.gabstra.myworkoutassistant.shared.setdata.withVolumeContext
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.equipments.EquipmentType
import com.gabstra.myworkoutassistant.shared.equipments.Dumbbells
import com.gabstra.myworkoutassistant.shared.workoutcomponents.formatReps
import com.gabstra.myworkoutassistant.shared.workoutcomponents.RepCountingMode
import androidx.compose.runtime.mutableStateOf
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.initializeSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.workout.display.ExerciseSetDisplayRow
import com.gabstra.myworkoutassistant.shared.workout.display.toExerciseSetDisplayRowOrNull
import com.gabstra.myworkoutassistant.shared.workout.state.ExerciseChildItem
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotSame
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.UUID

class WorkoutSetStateFactoryTest {
    @Test
    fun `alternating volume survives persistence and edits without changing progression inputs`() {
        val pair = Dumbbells(UUID.randomUUID(), "Pair", emptyList())
        val exercise = createExercise("Curl", null).copy(
            repCountingMode = RepCountingMode.PER_SIDE, equipmentId = pair.id
        )
        val factory = WorkoutSetStateFactory()
        val state = factory.buildWorkoutSetState(
            exercise, createWeightSet(), 0, null, WeightSetData(10, 8.0, 0.0),
            historySet = null, plateChangeResult = null, exerciseInfo = null, progressionState = null,
            isWarmupSet = false, bodyWeightKg = 0.0, isUnilateral = false, isCalibrationSet = false,
            isCalibrationManagedWorkSet = false, getEquipmentById = { pair }
        )
        val converter = SetDataTypeConverter()
        fun roundTrip(data: WeightSetData) = converter.toSetData(converter.fromSetData(data)) as WeightSetData
        val curl = roundTrip(state.currentSetData as WeightSetData)
        assertEquals(10, curl.actualReps)
        assertEquals(8.0, curl.getWeight(), 0.0)
        assertEquals(20L, curl.performedReps)
        assertEquals(80.0, curl.volume, 0.0)
        assertEquals(96.0, curl.copy(actualReps = 12).calculateVolume(), 0.0)

        val single = roundTrip(WeightSetData(10, 2.5, 25.0)
            .withVolumeContext(exercise, EquipmentType.DUMBBELL) as WeightSetData)
        assertEquals(50.0, single.volume, 0.0)
        assertEquals(60.0, single.copy(actualWeight = 3.0).calculateVolume(), 0.0)
        val ordinary = single.withVolumeContext(exercise.copy(repCountingMode = RepCountingMode.TOTAL), null)
        assertEquals(25.0, (ordinary as WeightSetData).volume, 0.0)
        assertEquals(25.0, roundTrip(WeightSetData(10, 2.5, 25.0)).calculateVolume(), 0.0)

        val body = BodyWeightSetData(10, 8.0, 40.0, 0.0).withVolumeContext(
            exercise.copy(exerciseType = ExerciseType.BODY_WEIGHT), EquipmentType.DUMBBELLS
        )
        val restored = converter.toSetData(converter.fromSetData(body)) as BodyWeightSetData
        assertEquals(880.0, restored.calculateVolume(), 0.0)
        assertEquals(48.0, restored.getWeight(), 0.0)
    }

    @Test
    fun `rep units do not create a second execution for alternating work`() {
        val bilateral = createExercise("Curl", intraSetRestInSeconds = null)
        val alternating = bilateral.copy(repCountingMode = RepCountingMode.PER_SIDE)
        val paired = bilateral.copy(intraSetRestInSeconds = 0)
        assertEquals("10", bilateral.formatReps(10))
        assertEquals("10/side", alternating.formatReps(10))
        assertEquals("10/lato", alternating.formatReps(10, "/lato"))
        assertEquals("10", paired.formatReps(10, "/lato"))
        assertEquals("10", paired.formatReps(10))
        assertEquals("10", paired.copy(repCountingMode = RepCountingMode.PER_SIDE).formatReps(10))
        assertTrue(paired.hasPairedSideExecution)
        assertNull(WorkoutSetStateFactory().buildUnilateralSetBlock(alternating, createSetState(alternating), 0))
    }

    @Test
    fun `paired countdown runs both timers before round rest with independent stable identities`() {
        val timer = TimedDurationSet(UUID.randomUUID(), 25_000, true, true)
        val exercise = createExercise("Hold", intraSetRestInSeconds = 0).copy(
            exerciseType = ExerciseType.COUNTDOWN,
            timedPerSide = true,
            sets = listOf(timer, timer.copy(id = UUID.randomUUID()))
        )
        val superset = Superset(
            id = UUID.randomUUID(), enabled = true, exercises = listOf(exercise),
            restSecondsByExercise = mapOf(exercise.id to 45)
        )
        fun assemble() = WorkoutSupersetAssemblyService().assemblePreviewChildStates(superset)
        val states = assemble()
        assertEquals(5, states.size)
        assertEquals(45, ((states[2] as WorkoutState.Rest).set as RestSet).timeInSeconds)
        val sides = states.filterIsInstance<WorkoutState.Set>()
        val rows = states.mapNotNull(::toExerciseSetDisplayRowOrNull).filterIsInstance<ExerciseSetDisplayRow.SetRow>()
        assertEquals(listOf("-L", "-R", "-L", "-R"), rows.map { it.sideBadge })
        assertEquals(listOf(1u, 2u, 1u, 2u), sides.map { it.intraSetCounter })
        assertEquals(listOf(1u, 1u, 2u, 2u), sides.map { it.supersetRound })
        assertTrue(sides.all { (it.set as TimedDurationSet).timeInMillis == 25_000 })
        assertNotSame(sides[0].currentSetDataState, sides[1].currentSetDataState)
        assertEquals(4, sides.map { it.set.id }.distinct().size)
        assertEquals(sides.map { it.set.id }, assemble().filterIsInstance<WorkoutState.Set>().map { it.set.id })
    }


    @Test
    fun `superset preview uses runtime assembly order and omits trailing rest`() {
        val firstExercise = createExercise("Press", null).copy(
            sets = listOf(createWeightSet(), createWeightSet())
        )
        val secondExercise = createExercise("Row", null).copy(
            sets = listOf(createWeightSet(), createWeightSet())
        )
        val superset = Superset(
            id = UUID.randomUUID(),
            enabled = true,
            exercises = listOf(firstExercise, secondExercise),
            restSecondsByExercise = mapOf(firstExercise.id to 15, secondExercise.id to 60)
        )

        val states = WorkoutSupersetAssemblyService().assemblePreviewChildStates(superset)

        assertEquals(
            listOf(
                firstExercise.id,
                firstExercise.id,
                secondExercise.id,
                secondExercise.id,
                firstExercise.id,
                firstExercise.id,
                secondExercise.id
            ),
            states.map { state ->
                when (state) {
                    is WorkoutState.Set -> state.exerciseId
                    is WorkoutState.Rest -> state.exerciseId
                    else -> error("Unexpected state: $state")
                }
            }
        )
        assertEquals(
            listOf(15, 60, 15),
            states.filterIsInstance<WorkoutState.Rest>().map { (it.set as RestSet).timeInSeconds }
        )
    }

    @Test
    fun `prepared superset preview inserts calibration for exercises that require it`() {
        val calibrationExercise = createExercise("Press", null).copy(
            requiresLoadCalibration = true,
            sets = listOf(createWeightSet())
        )
        val regularExercise = createExercise("Row", null).copy(
            sets = listOf(createWeightSet())
        )
        val superset = Superset(
            id = UUID.randomUUID(),
            enabled = true,
            exercises = listOf(calibrationExercise, regularExercise),
            restSecondsByExercise = emptyMap()
        )

        val states = WorkoutSupersetAssemblyService().assemblePreparedPreviewChildStates(
            superset = superset,
            bodyWeightKg = 0.0,
            getEquipmentById = { null },
            getAvailableTotals = { emptySet() }
        )

        val calibrationStates = states
            .filterIsInstance<WorkoutState.Set>()
            .filter { it.exerciseId == calibrationExercise.id }

        assertEquals(2, calibrationStates.size)
        assertTrue(calibrationStates.first().isCalibrationSet)
        assertTrue(!calibrationStates.last().isCalibrationSet)
    }

    @Test
    fun `superset keeps a unilateral set and its intra-set rest together`() {
        val factory = WorkoutSetStateFactory()
        val unilateralExercise = createExercise("Split squat", intraSetRestInSeconds = 30)
        val normalExercise = createExercise("Row", intraSetRestInSeconds = null)
        val unilateralSet = createSetState(unilateralExercise)
        val normalSet = createSetState(normalExercise)
        val unilateralBlock = factory.buildUnilateralSetBlock(
            exercise = unilateralExercise,
            setState = unilateralSet,
            setIndex = 1
        ) as ExerciseChildItem.UnilateralSetBlock

        val states = WorkoutSupersetAssemblyService().assembleSupersetChildStates(
            superset = Superset(
                id = UUID.randomUUID(),
                enabled = true,
                exercises = listOf(unilateralExercise, normalExercise),
                restSecondsByExercise = emptyMap()
            ),
            queues = listOf(
                unilateralBlock.childStates.toMutableList(),
                mutableListOf(normalSet)
            )
        )

        assertEquals(
            listOf(
                unilateralSet.set.id,
                (unilateralBlock.childStates[1] as WorkoutState.Rest).set.id,
                unilateralSet.set.id,
                normalSet.set.id
            ),
            states.map {
                when (it) {
                    is WorkoutState.Set -> it.set.id
                    is WorkoutState.Rest -> it.set.id
                    else -> error("Unexpected state: $it")
                }
            }
        )
    }

    @Test
    fun `superset keeps calibration load selection before work rounds`() {
        val calibrationExercise = createExercise("Calibration press", intraSetRestInSeconds = null)
        val normalExercise = createExercise("Row", intraSetRestInSeconds = null)
        val calibrationSelection = createCalibrationLoadSelection(calibrationExercise)
        val calibrationWorkSet = createSetState(calibrationExercise)
        val normalWorkSet = createSetState(normalExercise)

        val states = WorkoutSupersetAssemblyService().assembleSupersetChildStates(
            superset = Superset(
                id = UUID.randomUUID(),
                enabled = true,
                exercises = listOf(calibrationExercise, normalExercise),
                restSecondsByExercise = emptyMap()
            ),
            queues = listOf(
                mutableListOf(calibrationSelection, calibrationWorkSet),
                mutableListOf(normalWorkSet)
            )
        )

        assertEquals(
            listOf(calibrationSelection, calibrationWorkSet, normalWorkSet),
            states
        )
    }

    @Test
    fun `buildUnilateralSetBlock creates distinct states for each side`() {
        val factory = WorkoutSetStateFactory()
        val exercise = Exercise(
            id = UUID.randomUUID(),
            enabled = true,
            name = "Dumbbell Curl",
            notes = "",
            sets = emptyList(),
            exerciseType = ExerciseType.WEIGHT,
            minReps = 8,
            maxReps = 12,
            lowerBoundMaxHRPercent = null,
            upperBoundMaxHRPercent = null,
            equipmentId = null,
            bodyWeightPercentage = null,
            generateWarmUpSets = false,
            keepScreenOn = false,
            showCountDownTimer = false,
            requiresLoadCalibration = false,
            intraSetRestInSeconds = 30
        )
        val setState = WorkoutState.Set(
            exerciseId = exercise.id,
            set = WeightSet(
                id = UUID.randomUUID(),
                reps = 10,
                weight = 12.5,
                subCategory = SetSubCategory.WorkSet
            ),
            setIndex = 1u,
            previousSetData = null,
            currentSetDataState = mutableStateOf(
                WeightSetData(
                    actualReps = 10,
                    actualWeight = 12.5,
                    volume = 125.0
                )
            ),
            hasNoHistory = true,
            skipped = false,
            currentBodyWeight = 0.0,
            streak = 0,
            progressionState = null,
            isWarmupSet = false,
            equipmentId = null
        )

        val block = factory.buildUnilateralSetBlock(
            exercise = exercise,
            setState = setState,
            setIndex = 1
        ) as ExerciseChildItem.UnilateralSetBlock

        val firstSide = block.childStates[0] as WorkoutState.Set
        val rest = block.childStates[1] as WorkoutState.Rest
        val secondSide = block.childStates[2] as WorkoutState.Set

        assertTrue(firstSide.isUnilateral)
        assertTrue(secondSide.isUnilateral)
        assertEquals(1u, firstSide.intraSetCounter)
        assertEquals(2u, secondSide.intraSetCounter)
        assertNotSame(firstSide, secondSide)
        assertSame(secondSide, rest.nextState)
    }

    @Test
    fun `zero intra-set rest keeps paired sides consecutive without a rest state`() {
        val factory = WorkoutSetStateFactory()
        val exercise = createExercise("Pallof press", intraSetRestInSeconds = 0)
        val setState = createSetState(exercise)

        assertTrue(factory.isUnilateralExercise(exercise))
        val block = factory.buildUnilateralSetBlock(exercise, setState, 1)
            as ExerciseChildItem.UnilateralSetBlock

        assertEquals(2, block.childStates.size)
        val firstSide = block.childStates[0] as WorkoutState.Set
        val secondSide = block.childStates[1] as WorkoutState.Set
        assertTrue(firstSide.isUnilateral)
        assertTrue(secondSide.isUnilateral)
        assertEquals(1u, firstSide.intraSetCounter)
        assertEquals(2u, secondSide.intraSetCounter)
        assertNotSame(firstSide, secondSide)
    }

    @Test
    fun `negative intra-set rest is not paired-side execution`() {
        val factory = WorkoutSetStateFactory()
        val exercise = createExercise("Pallof press", intraSetRestInSeconds = -1)

        assertFalse(exercise.hasPairedSideExecution)
        assertFalse(factory.isUnilateralExercise(exercise))
        assertNull(factory.buildUnilateralSetBlock(exercise, createSetState(exercise), 1))
    }

    @Test
    fun `cardio warmup ignores legacy paired-side flag`() {
        val factory = WorkoutSetStateFactory()
        val timedSet = TimedDurationSet(
            id = UUID.randomUUID(),
            timeInMillis = 5 * 60 * 1000,
            autoStart = true,
            autoStop = true
        )
        val exercise = createExercise("Warm-Up", intraSetRestInSeconds = 0).copy(
            exerciseType = ExerciseType.COUNTDOWN,
            sets = listOf(timedSet)
        )
        val setState = WorkoutState.Set(
            exerciseId = exercise.id,
            set = timedSet,
            setIndex = 0u,
            previousSetData = null,
            currentSetDataState = mutableStateOf(initializeSetData(timedSet)),
            hasNoHistory = true,
            skipped = false,
            currentBodyWeight = 0.0,
            streak = 0,
            progressionState = null,
            isWarmupSet = false,
            equipmentId = null
        )

        assertFalse(exercise.hasPairedSideExecution)
        assertFalse(factory.isUnilateralExercise(exercise))
        assertNull(factory.buildUnilateralSetBlock(exercise, setState, 0))

        val states = WorkoutSupersetAssemblyService().assemblePreviewChildStates(
            Superset(
                id = UUID.randomUUID(),
                enabled = true,
                exercises = listOf(exercise),
                restSecondsByExercise = emptyMap()
            )
        )

        val timedState = states.single() as WorkoutState.Set
        // TimedDurationSet has no warm-up subtype and warm-up generation only produces
        // WeightSet/BodyWeightSet instances. This case guards the paired-side behavior only.
        assertFalse(timedState.isWarmupSet)
        assertFalse(timedState.isUnilateral)
        assertNull(timedState.intraSetTotal)
    }

    @Test
    fun `weight exercise keeps intentional paired-side execution`() {
        val factory = WorkoutSetStateFactory()
        val exercise = createExercise("Dumbbell Curl", intraSetRestInSeconds = 0)
        val setState = createSetState(exercise)

        assertTrue(factory.isUnilateralExercise(exercise))
        assertTrue(factory.buildUnilateralSetBlock(exercise, setState, 1) is ExerciseChildItem.UnilateralSetBlock)
    }

    private fun createExercise(name: String, intraSetRestInSeconds: Int?): Exercise = Exercise(
        id = UUID.randomUUID(),
        enabled = true,
        name = name,
        notes = "",
        sets = emptyList(),
        exerciseType = ExerciseType.WEIGHT,
        minReps = 8,
        maxReps = 12,
        lowerBoundMaxHRPercent = null,
        upperBoundMaxHRPercent = null,
        equipmentId = null,
        bodyWeightPercentage = null,
        generateWarmUpSets = false,
        keepScreenOn = false,
        showCountDownTimer = false,
        requiresLoadCalibration = false,
        intraSetRestInSeconds = intraSetRestInSeconds
    )

    private fun createSetState(exercise: Exercise): WorkoutState.Set = WorkoutState.Set(
        exerciseId = exercise.id,
        set = WeightSet(
            id = UUID.randomUUID(),
            reps = 10,
            weight = 12.5,
            subCategory = SetSubCategory.WorkSet
        ),
        setIndex = 1u,
        previousSetData = null,
        currentSetDataState = mutableStateOf(
            WeightSetData(
                actualReps = 10,
                actualWeight = 12.5,
                volume = 125.0
            )
        ),
        hasNoHistory = true,
        skipped = false,
        currentBodyWeight = 0.0,
        streak = 0,
        progressionState = null,
        isWarmupSet = false,
        equipmentId = null
    )

    private fun createWeightSet(): WeightSet = WeightSet(
        id = UUID.randomUUID(),
        reps = 10,
        weight = 12.5,
        subCategory = SetSubCategory.WorkSet
    )

    private fun createCalibrationLoadSelection(exercise: Exercise): WorkoutState.CalibrationLoadSelection {
        val calibrationSet = WeightSet(
            id = UUID.randomUUID(),
            reps = 10,
            weight = 0.0,
            subCategory = SetSubCategory.CalibrationSet
        )
        return WorkoutState.CalibrationLoadSelection(
            exerciseId = exercise.id,
            calibrationSet = calibrationSet,
            setIndex = 0u,
            previousSetData = null,
            currentSetDataState = mutableStateOf(
                WeightSetData(
                    actualReps = 10,
                    actualWeight = 0.0,
                    volume = 0.0
                )
            ),
            equipmentId = null,
            currentBodyWeight = 0.0
        )
    }
}
