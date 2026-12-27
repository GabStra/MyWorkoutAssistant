package com.gabstra.myworkoutassistant.shared

import android.content.Context
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.google.gson.JsonParser
import java.io.Reader

/** Only the display projection is lossy. Distinct regions can share the same drawing. */
data class MuscleLayer(val regions: Set<String>, val groups: Set<MuscleGroup>)
data class MuscleDisplay(val primary: MuscleLayer, val secondary: MuscleLayer) {
    val hasMuscles get() = primary.groups.isNotEmpty() || secondary.groups.isNotEmpty()

    fun describe(context: Context): String = listOfNotNull(
        primary.description(context, R.string.anatomy_primary),
        secondary.description(context, R.string.anatomy_secondary)
    ).joinToString(". ")

    private fun MuscleLayer.description(context: Context, format: Int): String? =
        regions.takeIf { it.isNotEmpty() }?.let {
            context.getString(format, it.joinToString { id -> TrainingAnatomy.label(context, id) })
        }
}

class TrainingAnatomy private constructor(private val muscles: Map<String, Muscle>) {
    private data class Muscle(val parent: String?, val tags: Set<MuscleGroup>, val label: String)

    fun display(
        roles: Map<String, List<String>>?,
        primary: Set<MuscleGroup>?,
        secondary: Set<MuscleGroup>?
    ): MuscleDisplay {
        fun layer(role: String, legacy: Set<MuscleGroup>?, excluded: Set<String> = emptySet()): MuscleLayer {
            val known = roles?.get(role).orEmpty().filterTo(linkedSetOf()) { it in muscles }
            if (known.isEmpty()) return MuscleLayer(emptySet(), legacy.orEmpty())
            val regions = known - excluded - known.mapNotNull { muscles.getValue(it).parent }.toSet()
            val tags = regions.flatMapTo(linkedSetOf()) { id ->
                val muscle = muscles.getValue(id)
                // Preserve an existing view choice for aggregate-only data, e.g. front calf.
                val existing = muscle.tags.intersect(legacy.orEmpty())
                if (muscle.parent == null && existing.isNotEmpty()) existing else muscle.tags
            }
            return MuscleLayer(regions, tags)
        }

        val direct = layer("primary", primary)
        val indirect = layer("secondary", secondary, direct.regions)
        return MuscleDisplay(direct, indirect.copy(groups = indirect.groups - direct.groups))
    }

    companion object {
        private var cached: TrainingAnatomy? = null

        @Synchronized
        fun from(context: Context): TrainingAnatomy = cached ?: context.assets
            .open("training_anatomy.json").bufferedReader().use(::read).also { cached = it }

        internal fun read(reader: Reader): TrainingAnatomy {
            val model = JsonParser.parseReader(reader).asJsonObject
            require(model["version"].asInt == 1)
            val muscles = model["muscles"].asJsonObject.entrySet().associate { (id, value) ->
                val entry = value.asJsonObject
                id to Muscle(
                    entry["parent"]?.takeUnless { it.isJsonNull }?.asString,
                    entry["displayTags"].asJsonArray.map { MuscleGroup.valueOf(it.asString) }.toSet(),
                    entry["label"].asString
                )
            }
            require(muscles.values.all { it.tags.isNotEmpty() && (it.parent == null || it.parent in muscles) })
            return TrainingAnatomy(muscles)
        }

        fun label(context: Context, id: String): String = when (id) {
            "chest" -> context.getString(R.string.anatomy_chest)
            "back" -> context.getString(R.string.anatomy_back)
            "lowerBack" -> context.getString(R.string.anatomy_lowerback)
            "quads" -> context.getString(R.string.anatomy_quads)
            "hamstrings" -> context.getString(R.string.anatomy_hamstrings)
            "glutes" -> context.getString(R.string.anatomy_glutes)
            "shoulders" -> context.getString(R.string.anatomy_shoulders)
            "biceps" -> context.getString(R.string.anatomy_biceps)
            "triceps" -> context.getString(R.string.anatomy_triceps)
            "calves" -> context.getString(R.string.anatomy_calves)
            "abs" -> context.getString(R.string.anatomy_abs)
            "obliques" -> context.getString(R.string.anatomy_obliques)
            "adductors" -> context.getString(R.string.anatomy_adductors)
            "forearms" -> context.getString(R.string.anatomy_forearms)
            "traps" -> context.getString(R.string.anatomy_traps)
            "tibialis" -> context.getString(R.string.anatomy_tibialis)
            "neck" -> context.getString(R.string.anatomy_neck)
            "latissimus_dorsi" -> context.getString(R.string.anatomy_latissimus_dorsi)
            "upper_back" -> context.getString(R.string.anatomy_upper_back)
            "deltoid_anterior" -> context.getString(R.string.anatomy_deltoid_anterior)
            "deltoid_lateral" -> context.getString(R.string.anatomy_deltoid_lateral)
            "deltoid_posterior" -> context.getString(R.string.anatomy_deltoid_posterior)
            "pectoralis_clavicular" -> context.getString(R.string.anatomy_pectoralis_clavicular)
            "pectoralis_sternocostal" -> context.getString(R.string.anatomy_pectoralis_sternocostal)
            else -> from(context).muscles[id]?.label ?: id
        }
    }
}

fun Exercise.muscleDisplay(context: Context): MuscleDisplay =
    TrainingAnatomy.from(context).display(trainingMuscles, muscleGroups, secondaryMuscleGroups)
