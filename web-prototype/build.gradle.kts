plugins { kotlin("multiplatform") version "2.4.21" }

// The progression and plate code is compiled from the app's own sources, copied at build time.
val sharedRoot = file("../shared/src/main/java/com/gabstra/myworkoutassistant/shared")
val generated = layout.buildDirectory.dir("generated/shared")

val copyShared by tasks.registering {
    val folders = listOf("sets", "equipments")
    val files = listOf(
        "utils/DoubleProgressionHelper.kt", "utils/PlateCalculator.kt", "utils/SimpleSet.kt",
        "utils/WarmupPlanner.kt", "utils/WarmupPlateOptimizer.kt",
        "workoutcomponents/Exercise.kt", "workoutcomponents/WorkoutComponent.kt",
        "workout/assembly/WorkoutSetPreparationService.kt", "workout/session/WorkoutExecutableSets.kt",
        "workout/TimedExerciseCue.kt", "cycling/CyclingPowerTarget.kt", "cycling/CyclingPowerMeasurement.kt",
        "setdata/SetSubCategory.kt", "ProgressionMode.kt",
    )
    val utils = sharedRoot.resolve("Utils.kt")
    val muscles = sharedRoot.resolve("MuscleMap.kt")
    val deload = sharedRoot.resolve("DeloadConfig.kt")
    val calibration = sharedRoot.resolve("utils/CalibrationHelper.kt")
    val progression = sharedRoot.resolve("workout/progression/WorkoutProgressionService.kt")
    val rir = sharedRoot.resolve("workout/rir/WorkoutViewModelRIRApply.kt")
    val duration = sharedRoot.resolve("workout/progression/DurationProgression.kt")
    inputs.files(folders.map { sharedRoot.resolve(it) } + files.map { sharedRoot.resolve(it) } + listOf(utils, muscles, deload, calibration, duration, progression, rir))
    outputs.dir(generated)
    doLast {
        val out = generated.get().asFile.apply { deleteRecursively(); mkdirs() }
        val sources = files.map { sharedRoot.resolve(it) } + folders.flatMap { sharedRoot.resolve(it).listFiles()!!.toList() }
        // @JvmStatic has no meaning in JavaScript and doesn't resolve there.
        sources.forEach { out.resolve(it.name).writeText(it.readText().replace("@JvmStatic", "").replace("@Transient", "")) }

        // Larger files depend on Android or the database, so take only the declarations needed.
        fun text(file: File) = file.readText().replace("\r\n", "\n")
        fun block(file: File, header: String, close: String = "\n}\n"): String {
            val body = text(file)
            val start = body.indexOf(header)
            val end = body.indexOf(close, start)
            check(start >= 0 && end > start) { "'$header' not found in ${file.name}" }
            return body.substring(start, end + close.length) + "\n"
        }
        val base = "package com.gabstra.myworkoutassistant.shared\n\n"
        out.resolve("ExtractedUtils.kt").writeText(
            base + "import kotlin.math.*\nimport java.util.Locale\nimport com.gabstra.myworkoutassistant.shared.utils.format\n\n" +
                listOf("fun Double.round(", "object OneRM {", "enum class ExerciseType", "enum class ExerciseCategory",
                    "fun formatWeight(", "fun getMaxHeartRate(", "fun getEffectiveMaxHeartRate(",
                    "fun getEffectiveRestingHeartRate(", "fun <T> removeRestAndRestPause(", "fun getHeartRateFromPercentage(", "fun getZoneFromPercentage(")
                    .joinToString("") { block(utils, it) } +
                block(utils, "val zoneRanges = arrayOf(", "\n)\n") +
                block(muscles, "enum class MuscleGroup")
        )
        out.resolve("ExtractedDeload.kt").writeText(
            base + "import com.gabstra.myworkoutassistant.shared.workout.state.ProgressionState\n" +
                "import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise\n\n" +
                block(deload, "data class DeloadConfig(") + block(deload, "data class ProgressionDecision(", "\n)\n") +
                text(deload).substring(text(deload).indexOf("fun WorkoutStore.resolveDeloadConfig"))
        )
        out.resolve("ExtractedCalibration.kt").writeText(
            "package com.gabstra.myworkoutassistant.shared.utils\n\nobject CalibrationHelper {\n" +
                block(calibration, "    fun calculateWeightAdjustment(", "\n    }\n") +
                block(calibration, "    fun applyCalibrationAdjustment(", "\n    }\n") + "}\n"
        )
        fun between(file: File, from: String, to: String): String {
            val body = text(file)
            val start = body.indexOf(from)
            val end = body.indexOf(to, start)
            check(start >= 0 && end > start) { "'$from' .. '$to' not found in ${file.name}" }
            return body.substring(start, end)
        }
        // The service itself needs the database; its set-building and planning code does not.
        out.resolve("ExtractedProgression.kt").writeText(
            "package com.gabstra.myworkoutassistant.shared.workout.progression\n\n" +
                listOf("ExerciseSessionSnapshot", "ProgressionMode", "ExerciseType", "SetHistory", "WorkoutStore",
                    "applySetHistoryToProgrammedSet", "removeRestAndRestPause", "resolveDeloadConfig", "toSets",
                    "setdata.SetSubCategory", "sets.BodyWeightSet", "sets.RestSet", "sets.WeightSet",
                    "utils.DoubleProgressionHelper", "utils.SimpleSet", "workout.state.ProgressionState",
                    "workout.session.WorkoutExecutableSets", "workoutcomponents.Exercise", "workoutcomponents.LoadHistoryPolicy")
                    .joinToString("") { "import com.gabstra.myworkoutassistant.shared.$it\n" } +
                "import com.gabstra.myworkoutassistant.shared.sets.Set as WorkoutSet\nimport java.util.UUID\n\n" +
                "class SessionDecision(val progressionState: ProgressionState, val shouldLoadLastSuccessfulSession: Boolean, val lastSuccessfulSession: ExerciseSessionSnapshot)\n\n" +
                "object ProgressionGlue {\n" +
                between(progression, "    fun buildExerciseWithProgression(", "    private suspend fun processExercise(") +
                "    fun plan(exercise: Exercise, previousSets: List<SimpleSet>, availableWeights: kotlin.collections.Set<Double>, sessionDecision: SessionDecision, store: WorkoutStore): DoubleProgressionHelper.Plan {\n" +
                "        fun workoutStoreProvider() = store\n" +
                "        val repsRange = IntRange(exercise.minReps, exercise.maxReps)\n" +
                "        val previousVolume = previousSets.sumOf { it.weight * it.reps }\n" +
                between(progression, "        val nativePlan = when (sessionDecision.progressionState) {", "        // Respect the week's set count") +
                "        return nativePlan\n    }\n}\n"
        )
        out.resolve("ExtractedRounding.kt").writeText(
            "package com.gabstra.myworkoutassistant.shared.utils\n\n" +
                block(rir, "internal fun WorkoutViewModel.roundToNearestAvailableWeight(").replace("internal fun WorkoutViewModel.", "fun ")
        )
        out.resolve("ExtractedDuration.kt").writeText(
            "package com.gabstra.myworkoutassistant.shared.workout.progression\n\nimport java.util.UUID\n\n" +
                block(duration, "data class DurationProgressionConfig(") + block(duration, "data class DurationProgressionSnapshot(", "\n)\n")
        )
    }
}

// The 3D body is built by the app's own renderer sources. Only the Android drawing is left out.
val rendererRoot = file("../motion-renderer/src/main/java/com/gabstra/myworkoutassistant/motionrenderer")
val generatedMotion = layout.buildDirectory.dir("generated/motion")

val copyRenderer by tasks.registering {
    val verbatim = listOf("FixedRigPlayback.kt", "SharedObjectPlayback.kt", "MaterialPhaseTrack.kt").map { rendererRoot.resolve(it) }
    val renderer = rendererRoot.resolve("SkeletonMotionPreview.kt")
    val theme = sharedRoot.resolve("Theme.kt")
    val scene = file("motion/common/Scene.kt.part")
    inputs.files(verbatim + renderer + theme + scene)
    outputs.dir(generatedMotion)
    doLast {
        val out = generatedMotion.get().asFile.apply { deleteRecursively(); mkdirs() }
        verbatim.forEach { out.resolve(it.name).writeText(it.readText()) }
        val text = renderer.readText().replace("\r\n", "\n")
        fun between(from: String, to: String): String {
            val start = text.indexOf("\n$from")
            val end = text.indexOf("\n$to", start + 1)
            check(start >= 0 && end > start) { "'$from' .. '$to' not found in SkeletonMotionPreview.kt" }
            return text.substring(start, end) + "\n"
        }
        val header = """package com.gabstra.myworkoutassistant.motionrenderer

import androidx.compose.ui.graphics.Color
import com.gabstra.myworkoutassistant.shared.MediumGray
import com.gabstra.myworkoutassistant.shared.MediumLightGray
import com.gabstra.myworkoutassistant.shared.MediumLighterGray
import com.gabstra.myworkoutassistant.shared.Orange
import com.google.gson.JsonArray
import com.google.gson.JsonObject
import com.google.gson.JsonParser
import kotlin.math.*
import com.google.android.filament.Box as FilamentBox
"""
        out.resolve("Renderer.kt").writeText(
            header +
                between("private const val OrbitDegreesPerSecond", "private val SkeletonFallbackBackground") +
                between("private data class SkeletonPalette", "enum class WearMovementPlayback") +
                between("internal data class WearNativeFootGeometry", "@Composable") +
                between("private data class ShadedMeshData", "private fun createSkeletonPreviewEngine") +
                between("private fun GeneratedLowPolyMesh.toShadedMesh", "private const val PreparedMovementVersion") +
                between("private fun parseWearSkeleton", "@Preview") +
                scene.readText()
        )
        val colors = theme.readText().lines().filter { line ->
            listOf("Orange", "MediumGray", "MediumLightGray", "MediumLighterGray").any { line.startsWith("val $it ") }
        }
        check(colors.size == 4) { "Renderer colours not found in Theme.kt" }
        out.resolve("RendererColors.kt").writeText(
            "package com.gabstra.myworkoutassistant.shared\n\nimport androidx.compose.ui.graphics.Color\n\n" + colors.joinToString("\n") + "\n"
        )
    }
}

kotlin {
    jvm()
    js {
        nodejs()
        useEsModules()
        binaries.executable()
    }
    // Not commonMain: the shared files import java.util.UUID, which JS gets from shim-js.
    sourceSets {
        jvmMain { kotlin.srcDirs(copyShared, "shim", "shim-jvm", "facade", "parity/jvm", "parity/common", copyRenderer, "motion/shim") }
        jvmMain { dependencies { implementation("com.google.code.gson:gson:2.14.0") } }
        jsMain { kotlin.srcDirs(copyShared, "shim", "shim-js", "facade", "parity/js", "parity/common", copyRenderer, "motion/shim", "motion/shim-js", "motion/js") }
    }
}

tasks.register<Sync>("site") {
    dependsOn("jsProductionExecutableCompileSync")
    from(layout.buildDirectory.dir("compileSync/js/main/productionExecutable/kotlin"))
    into("site/kotlin")
}

tasks.register<JavaExec>("parityJvm") {
    val main = kotlin.jvm().compilations.getByName("main")
    classpath(main.output.allOutputs, main.runtimeDependencyFiles)
    mainClass.set("parity.MainKt")
}

tasks.register<JavaExec>("motionParityJvm") {
    val main = kotlin.jvm().compilations.getByName("main")
    classpath(main.output.allOutputs, main.runtimeDependencyFiles)
    mainClass.set("parity.MotionKt")
}

tasks.register<JavaExec>("engineParityJvm") {
    val main = kotlin.jvm().compilations.getByName("main")
    classpath(main.output.allOutputs, main.runtimeDependencyFiles)
    mainClass.set("parity.EngineKt")
}
