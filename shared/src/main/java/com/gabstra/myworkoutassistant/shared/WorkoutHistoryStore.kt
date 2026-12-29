package com.gabstra.myworkoutassistant.shared

data class WorkoutHistoryStore(
    val WorkoutHistory : WorkoutHistory,
    val SetHistories : List<SetHistory>,
    val ExerciseInfos : List<ExerciseInfo>,
    val WorkoutRecord : WorkoutRecord?,
    val ExerciseSessionProgressions : List<ExerciseSessionProgression>,
    val ErrorLogs: List<ErrorLog> = emptyList(),
    val RestHistories: List<RestHistory> = emptyList(),
    val correctionBaseDigests: List<String>? = null,
    // Captured atomically with a recovery payload. A later restore can supersede an in-flight replay.
    val recoveryGeneration: Long? = null,
    val recoverySender: String? = null,
)