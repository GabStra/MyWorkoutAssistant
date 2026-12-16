package com.gabstra.myworkoutassistant.utils.storage

import com.gabstra.myworkoutassistant.withNormalizedCalibration
import com.gabstra.myworkoutassistant.shared.PlanReplacement
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.RestHistory
import com.gabstra.myworkoutassistant.shared.ExerciseSessionProgression
import com.gabstra.myworkoutassistant.shared.ExerciseInfo
import com.gabstra.myworkoutassistant.shared.WorkoutRecord
import com.gabstra.myworkoutassistant.shared.WorkoutSchedule
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.ErrorLog
import com.gabstra.myworkoutassistant.shared.personalSettingsOnly
import com.gabstra.myworkoutassistant.shared.mergedWithPersonalSettingsOf
import com.gabstra.myworkoutassistant.shared.FullBackupSettings
import com.gabstra.myworkoutassistant.shared.ExerciseMovementBackup
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementRef
import com.gabstra.myworkoutassistant.shared.motion.allReferencedMovementRefs
import com.gabstra.myworkoutassistant.shared.motion.resolveMovementJson
import com.gabstra.myworkoutassistant.shared.ImportIdentity
import com.gabstra.myworkoutassistant.shared.reconcileImport
import com.gabstra.myworkoutassistant.shared.validateWorkoutStoreForRuntimeUse
import com.gabstra.myworkoutassistant.shared.adapters.EquipmentAdapter
import com.gabstra.myworkoutassistant.shared.adapters.AccessoryEquipmentAdapter
import com.gabstra.myworkoutassistant.shared.equipments.AccessoryEquipment
import com.gabstra.myworkoutassistant.shared.equipments.WeightLoadedEquipment
import com.google.gson.GsonBuilder
import java.util.UUID

/**
 * Restore currently replaces history rows rather than merging their dependent records.
 * Reject any restore that could remove local-only data, overwrite a divergent row, or
 * revive a locally deleted history.
 */
internal object RestoreHistoryPreflight {
    // Equipment and the individual plates/weights are not value classes. Compare the
    // persisted configuration, not references from two independent deserializations.
    private val equipmentJson = GsonBuilder()
        .registerTypeAdapter(WeightLoadedEquipment::class.java, EquipmentAdapter())
        .registerTypeAdapter(AccessoryEquipment::class.java, AccessoryEquipmentAdapter())
        .create()

    /**
     * An incoming setting is safe only when it is absent or identical to the current value.
     * Device settings are not profile-local, so replacing them can silently discard current
     * user configuration.
     */
    fun settingsConflict(local: FullBackupSettings, incoming: FullBackupSettings?): Boolean {
        if (incoming == null) return false
        fun <T> differs(localValue: T, incomingValue: T?): Boolean =
            incomingValue != null && localValue != incomingValue

        return differs(local.mobileLlmEnabled, incoming.mobileLlmEnabled) ||
            differs(local.workoutInsightsMode, incoming.workoutInsightsMode) ||
            differs(local.remoteBaseUrl, incoming.remoteBaseUrl) ||
            differs(local.remoteApiKey, incoming.remoteApiKey) ||
            differs(local.remoteModel, incoming.remoteModel) ||
            differs(local.customInstructions, incoming.customInstructions) ||
            differs(local.alertSoundEnabled, incoming.alertSoundEnabled) ||
            differs(local.healthConnectProfileId, incoming.healthConnectProfileId)
    }

    /**
     * Movement payloads are content-addressed. A matching movement ID with another hash is a
     * different version, not a safe replacement. Exact duplicate refs are safe to reuse.
     */
    fun movementConflict(
        local: List<ExerciseMovementRef>,
        incoming: List<ExerciseMovementBackup>,
    ): Boolean {
        val localById = local.groupBy { it.movementId }
        return incoming.any { backup ->
            localById[backup.movementRef.movementId]
                ?.any { it.contentHash != backup.movementRef.contentHash } == true
        } || incoming.groupBy { it.movementRef.movementId }
            .values.any { backups -> backups.map { it.movementRef.contentHash }.distinct().size > 1 }
    }

    fun validateFullBackupMovements(
        localStore: WorkoutStore,
        incomingStore: WorkoutStore,
        incoming: List<ExerciseMovementBackup>,
    ) {
        require(!movementConflict(localStore.allReferencedMovementRefs().toList(), incoming)) {
            "Restore contains a different version of an exercise movement already used locally."
        }
        // Resolve/decompress and validate all payloads now, before the shared store or any profile
        // database is changed. The actual storage writer repeats validation as defense in depth.
        incoming.forEach { backup ->
            requireNotNull(backup.resolveMovementJson()) {
                "Exercise movement ${backup.movementRef.movementId} has no payload."
            }
        }
        val available = (localStore.allReferencedMovementRefs().toList() +
            incoming.map { it.movementRef }).map { it.movementId to it.contentHash }.toSet()
        val missing = incomingStore.allReferencedMovementRefs()
            .filterNot { (it.movementId to it.contentHash) in available }
            .map { it.movementId }.distinct().toList()
        require(missing.isEmpty()) { "Restore is missing movement payloads: ${missing.joinToString()}" }
    }

    /** Union distinct shared definitions; conflicting same-identity data is never overwritten. */
    /** Only retire an exact, unused snapshot. Keep edited plans and whole version chains. */
    fun withoutReplacedPlans(
        local: WorkoutStore,
        incoming: WorkoutStore,
        replacements: List<PlanReplacement>,
        usedIds: Set<UUID>,
    ): WorkoutStore {
        if (replacements.isEmpty()) return local
        val protected = usedIds + (local.weeklyProgressOverrides + incoming.weeklyProgressOverrides)
            .flatMap { it.includedWorkoutGlobalIds }
        val retired = replacements.filter { change ->
            val old = change.previousPlan
            val ids = old.workoutIds.toSet()
            val members = local.workouts.filter { it.workoutPlanId == old.id }
            val globals = members.mapTo(mutableSetOf()) { it.globalId }
            val successor = incoming.workoutPlans.singleOrNull { it.id == change.replacementPlanId }
            // A replacement may keep the stable rolling-program identity, but
            // only in the declared successor, with no second owner or version link.
            val continued = incoming.workouts.filter { it.globalId in globals }
            old in local.workoutPlans && incoming.workoutPlans.none { it.id == old.id } &&
                successor != null && incoming.workouts.any { it.workoutPlanId == successor.id && it.id in successor.workoutIds } &&
                ids.isNotEmpty() && members.map { it.id }.toSet() == ids &&
                members.map { it.withNormalizedCalibration() }.toSet() ==
                    change.previousWorkouts.map { it.withNormalizedCalibration() }.toSet() &&
                ids.none { it in protected } && globals.none { it in protected } &&
                (local.workoutPlans + incoming.workoutPlans).none { plan ->
                    plan.id != old.id && plan.workoutIds.any { it in ids }
                } &&
                continued.distinctBy { it.globalId }.size == continued.size &&
                continued.all { it.workoutPlanId == successor.id && it.id in successor.workoutIds &&
                    it.id !in protected && it.previousVersionId == null && it.nextVersionId == null } &&
                (local.workouts.filterNot { it.workoutPlanId == old.id || it in continued } +
                    incoming.workouts.filterNot { it in continued }).none {
                    it.id in ids || it.globalId in globals || it.previousVersionId in ids || it.nextVersionId in ids
                }
        }.mapTo(mutableSetOf()) { it.previousPlan.id }
        if (retired.isEmpty()) return local
        return local.copy(
            workoutPlans = local.workoutPlans.filterNot { it.id in retired },
            workouts = local.workouts.filterNot { it.workoutPlanId in retired },
        )
    }

    fun mergeStores(local: WorkoutStore, backup: WorkoutStore): WorkoutStore =
        prepareStores(local, backup).first

    fun prepareStores(local: WorkoutStore, incoming: WorkoutStore): Pair<WorkoutStore, ImportIdentity> {
        val identity = local.reconcileImport(incoming)
        val backup = identity.store
        fun <T, K> union(
            current: List<T>, incoming: List<T>,
            equivalent: (T, T) -> Boolean = { a, b -> a == b },
            key: (T) -> K,
        ): List<T> {
            val rows = linkedMapOf<K, T>()
            for (row in current + incoming) {
                val old = rows[key(row)]
                require(old == null || equivalent(old, row)) { "Workout definition identity conflict: ${key(row)}" }
                if (old == null) rows[key(row)] = row
            }
            return rows.values.toList()
        }
        val emptyPersonal = WorkoutStore(birthDateYear = 0, weightKg = 0.0, progressionPercentageAmount = 0.0).personalSettingsOnly()
        val localPersonal = local.personalSettingsOnly()
        val backupPersonal = backup.personalSettingsOnly()
        // Explicit watch selections travel with the restored plans. Missing lists in
        // older backups must not reset a profile's existing selection.
        val selected = localPersonal.copy(
            visibleWorkoutPlanIds = backupPersonal.visibleWorkoutPlanIds ?: localPersonal.visibleWorkoutPlanIds,
            visibleWorkoutIds = backupPersonal.visibleWorkoutIds ?: localPersonal.visibleWorkoutIds,
            profileWeeklyProgressOverrides = backupPersonal.profileWeeklyProgressOverrides
                ?: localPersonal.profileWeeklyProgressOverrides,
        )
        val sameSettings = localPersonal.copy(
            visibleWorkoutPlanIds = backupPersonal.visibleWorkoutPlanIds,
            visibleWorkoutIds = backupPersonal.visibleWorkoutIds,
            profileWeeklyProgressOverrides = backupPersonal.profileWeeklyProgressOverrides,
        ) == backupPersonal
        require(sameSettings || localPersonal == emptyPersonal || backupPersonal == emptyPersonal) {
            "Profile settings differ"
        }
        val merged = local.copy(
            schemaVersion = maxOf(local.schemaVersion, backup.schemaVersion),
            workouts = union(local.workouts, backup.workouts, { a, b ->
                a == b || a.withNormalizedCalibration() == b.withNormalizedCalibration()
            }) { it.id },
            exerciseDefinitions = union(local.exerciseDefinitions, backup.exerciseDefinitions) { it.id },
            // Keep a local rename only when the plan ID, membership and all settings agree.
            workoutPlans = union(local.workoutPlans, backup.workoutPlans, { a, b ->
                a.copy(name = b.name) == b
            }) { it.id },
            equipments = union(local.equipments, backup.equipments, { a, b ->
                equipmentJson.toJsonTree(a, WeightLoadedEquipment::class.java) ==
                    equipmentJson.toJsonTree(b, WeightLoadedEquipment::class.java)
            }) { it.id },
            accessoryEquipments = union(local.accessoryEquipments, backup.accessoryEquipments, { a, b ->
                equipmentJson.toJsonTree(a, AccessoryEquipment::class.java) ==
                    equipmentJson.toJsonTree(b, AccessoryEquipment::class.java)
            }) { it.id },
            weeklyProgressOverrides = union(local.weeklyProgressOverrides, backup.weeklyProgressOverrides) { it.weekStart },
        )
        validateWorkoutStoreForRuntimeUse(merged)
        val result = merged.mergedWithPersonalSettingsOf(if (localPersonal == emptyPersonal) backup else selected)
        return result to identity
    }

    fun storeConflict(local: WorkoutStore, backup: WorkoutStore): Boolean =
        runCatching { mergeStores(local, backup) }.isFailure

    fun conflict(
        localHistories: List<WorkoutHistory>,
        backupHistories: List<WorkoutHistory>,
        localDeletionIds: Set<UUID>,
        backupDeletionIds: Set<UUID> = emptySet(),
        localSets: List<SetHistory> = emptyList(),
        backupSets: List<SetHistory> = emptyList(),
        localRests: List<RestHistory> = emptyList(),
        backupRests: List<RestHistory> = emptyList(),
        localProgressions: List<ExerciseSessionProgression> = emptyList(),
        backupProgressions: List<ExerciseSessionProgression> = emptyList(),
        localExerciseInfos: List<ExerciseInfo> = emptyList(),
        backupExerciseInfos: List<ExerciseInfo> = emptyList(),
        localSchedules: List<WorkoutSchedule> = emptyList(),
        backupSchedules: List<WorkoutSchedule> = emptyList(),
        localRecords: List<WorkoutRecord> = emptyList(),
        backupRecords: List<WorkoutRecord> = emptyList(),
        localErrorLogs: List<ErrorLog> = emptyList(),
        backupErrorLogs: List<ErrorLog> = emptyList(),
        allowHistoryUnion: Boolean = false,
    ): String? {
        val backupById = backupHistories.associateBy { it.id }
        val localOnly = localHistories.map { it.id }.filterNot(backupById::containsKey)
        if (!allowHistoryUnion && localOnly.isNotEmpty()) {
            return "Restore would remove ${localOnly.size} workout(s) saved only on this device. " +
                "Export or preserve this profile's history before restoring."
        }

        val localById = localHistories.associateBy { it.id }
        if (backupDeletionIds.any { it in localById || it in backupById }) {
            return "Backup deletion conflicts with a retained workout."
        }
        val divergent = backupHistories.any { backup ->
            localById[backup.id]?.let { it != backup } == true
        }
        if (!allowHistoryUnion && divergent) {
            return "Restore contains a workout with the same ID but different data. " +
                "No data was changed; resolve the history conflict or restore to a separate profile."
        }

        fun <T, K> lostOrChanged(local: List<T>, backup: List<T>, key: (T) -> K): Boolean {
            val incoming = backup.associateBy(key)
            if (backup.groupBy(key).values.any { it.distinct().size > 1 }) return true
            return local.any { row ->
                val other = incoming[key(row)]
                if (allowHistoryUnion) other != null && other != row else other != row
            }
        }
        if ((!allowHistoryUnion && (lostOrChanged(localSets, backupSets) { it.id } ||
            lostOrChanged(localRests, backupRests) { it.id } ||
            lostOrChanged(localProgressions, backupProgressions) { it.id })) ||
            lostOrChanged(localExerciseInfos, backupExerciseInfos) { it.id } ||
            lostOrChanged(localSchedules, backupSchedules) { it.id } ||
            lostOrChanged(localRecords, backupRecords) { it.id } ||
            lostOrChanged(localErrorLogs, backupErrorLogs) { it.id } ||
            (localRecords + backupRecords).groupBy { it.workoutId }.values.any { it.distinct().size > 1 }) {
            return "Restore would remove or overwrite workout detail or auxiliary rows."
        }

        val resurrected = backupById.keys.intersect(localDeletionIds)
        if (resurrected.isNotEmpty()) {
            return "Restore would recreate ${resurrected.size} workout(s) deleted on this device. " +
                "No data was changed; use a backup without those workouts or resolve the deletion first."
        }
        return null
    }
}
