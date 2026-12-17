package com.gabstra.myworkoutassistant.shared

import com.gabstra.myworkoutassistant.shared.equipments.AccessoryEquipment
import com.gabstra.myworkoutassistant.shared.equipments.WeightLoadedEquipment
import com.gabstra.myworkoutassistant.shared.running.RunningResult
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetData
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.workout.model.WorkoutSessionEndReason
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import com.google.gson.JsonObject
import java.io.Writer
import java.time.LocalDate
import java.time.LocalTime
import java.util.UUID

/** Room projection: never load sensor streams into the planning export. */
data class PlanningSession(
    val id: UUID,
    val workoutId: UUID,
    val date: LocalDate,
    val time: LocalTime,
    val duration: Int,
    val durationKnown: Boolean,
    val endReason: WorkoutSessionEndReason,
    val runningResults: List<RunningResult>
)

private fun Exercise.planningFields() = mapOf(
    "type" to "Exercise", "id" to id, "name" to name, "enabled" to enabled,
    "exerciseDefinitionId" to exerciseDefinitionId, "exerciseType" to exerciseType.name,
    "equipmentId" to equipmentId, "bodyWeightPercentage" to bodyWeightPercentage,
    "requiredAccessoryEquipmentIds" to requiredAccessoryEquipmentIds,
    "repCountingMode" to effectiveRepCountingMode.name,
    "timedPerSide" to timedPerSide,
    "intraSetRestInSeconds" to intraSetRestInSeconds,
    "sets" to sets.filterIsInstance<RestSet>().map {
        mapOf("type" to "RestSet", "timeInSeconds" to it.timeInSeconds)
    }
)

private val planningSetFields = setOf(
    "type", "subCategory", "actualReps", "alternatingLoad", "actualWeight", "additionalWeight",
    "relativeBodyWeightInKg", "bodyWeightPercentageSnapshot", "startTimer", "endTimer",
    "autoStop", "hasBeenExecuted", "autoRegulationRIR", "calibrationRIR", "rir", "rpe"
)

/** Generator input only, deliberately not an AppBackup or a restorable workout store. */
fun writePlanningExport(
    writer: Writer,
    profileId: String,
    profileName: String,
    store: WorkoutStore,
    sessions: List<PlanningSession>,
    sets: List<SetHistory>
) {
    val gson = backupGson()
    val json = gson.newJsonWriter(writer)
    val workoutIds = sessions.mapTo(hashSetOf()) { it.workoutId }
    val sessionIds = sessions.mapTo(hashSetOf()) { it.id }
    fun field(key: String, value: Any) {
        json.name(key)
        gson.toJson(value, value.javaClass, json)
    }
    json.beginObject()
    field("format", "workout-planning-v1")
    field("profileId", profileId)
    field("profileName", profileName)
    json.name("trainingData").beginObject()
    json.name("WorkoutStore").beginObject()
    field("exerciseDefinitions", store.exerciseDefinitions)
    field("equipments", store.equipments.map { gson.toJsonTree(it, WeightLoadedEquipment::class.java) })
    field("accessoryEquipments", store.accessoryEquipments.map { gson.toJsonTree(it, AccessoryEquipment::class.java) })
    json.name("workouts").beginArray()
    for (workout in store.workouts) {
        if (workout.id !in workoutIds) continue
        json.beginObject()
        field("id", workout.id)
        field("globalId", workout.globalId)
        field("workoutComponents", workout.workoutComponents.mapNotNull { component ->
            when (component) {
                is Exercise -> component.planningFields()
                is Superset -> mapOf(
                    "type" to "Superset", "exercises" to component.exercises.map { it.planningFields() },
                    "restSecondsByExercise" to component.restSecondsByExercise,
                    "timeCapSeconds" to component.timeCapSeconds, "roundDurationSeconds" to component.roundDurationSeconds,
                    "amrap" to component.amrap, "cadenceMode" to component.cadenceMode?.name
                )
                else -> null
            }
        })
        json.endObject()
    }
    json.endArray().endObject()
    json.name("WorkoutHistories").beginArray()
    for (session in sessions) {
        json.beginObject()
        field("id", session.id)
        field("workoutId", session.workoutId)
        field("isDone", true)
        field("date", session.date)
        field("time", session.time)
        field("duration", session.duration)
        field("durationKnown", session.durationKnown)
        field("endReason", session.endReason.name)
        if (session.runningResults.isNotEmpty()) field("runningResults", session.runningResults.map {
            mapOf("exerciseId" to it.exerciseId, "elapsedTimeMillis" to it.elapsedTimeMillis,
                "distanceMeters" to it.distanceMeters, "averagePaceSecondsPerKilometer" to it.averagePaceSecondsPerKilometer,
                "averageHeartRateBpm" to it.averageHeartRateBpm, "minHeartRateBpm" to it.minHeartRateBpm,
                "maxHeartRateBpm" to it.maxHeartRateBpm)
        })
        json.endObject()
    }
    json.endArray()
    json.name("SetHistories").beginArray()
    for (row in sets) {
        val sessionId = row.workoutHistoryId ?: continue
        if (sessionId !in sessionIds || row.skipped || row.setData is RestSetData) continue
        val data = gson.toJsonTree(row.setData, SetData::class.java).asJsonObject
        // The general backup adapter does not emit recorded effort.
        val effort = when (val set = row.setData) {
            is WeightSetData -> set.autoRegulationRIR to set.calibrationRIR
            is BodyWeightSetData -> set.autoRegulationRIR to set.calibrationRIR
            else -> null
        }
        effort?.first?.let { data.addProperty("autoRegulationRIR", it) }
        effort?.second?.let { data.addProperty("calibrationRIR", it) }
        if (data.get("hasBeenExecuted")?.asBoolean == false) continue
        json.beginObject()
        field("id", row.id)
        field("workoutHistoryId", sessionId)
        row.exerciseId?.let { field("exerciseId", it) }
        row.equipmentIdSnapshot?.let { field("equipmentIdSnapshot", it) }
        row.equipmentNameSnapshot?.let { field("equipmentNameSnapshot", it) }
        row.equipmentTypeSnapshot?.let { field("equipmentTypeSnapshot", it) }
        field("order", row.order.toLong())
        row.executionSequence?.let { field("executionSequence", it.toLong()) }
        row.startTime?.let { field("startTime", it) }
        row.endTime?.let { field("endTime", it) }
        field("setData", JsonObject().apply {
            for (key in planningSetFields) data.get(key)?.let { add(key, it) }
        })
        json.endObject()
    }
    json.endArray().endObject().endObject()
    json.flush()
}
