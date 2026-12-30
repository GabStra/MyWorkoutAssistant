package com.gabstra.myworkoutassistant

import com.gabstra.myworkoutassistant.shared.PlanGoal
import android.app.Application
import android.content.Context
import android.util.Log
import androidx.compose.runtime.State
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutManager
import com.gabstra.myworkoutassistant.shared.WorkoutPlan
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.WorkoutStoreValidationException
import com.gabstra.myworkoutassistant.shared.convertUnassignedPlansToUngroupedWorkouts
import com.gabstra.myworkoutassistant.shared.isReservedWorkoutPlanName
import com.gabstra.myworkoutassistant.shared.synchronizeWorkoutPlanMemberships
import com.gabstra.myworkoutassistant.shared.weeklyProgressWorkouts
import com.gabstra.myworkoutassistant.shared.WeeklyProgressResolver
import com.gabstra.myworkoutassistant.shared.WeeklyProgressOverride
import com.gabstra.myworkoutassistant.shared.RecurringWorkoutAuthoring
import com.gabstra.myworkoutassistant.shared.equipments.AccessoryEquipment
import com.gabstra.myworkoutassistant.shared.equipments.EquipmentType
import com.gabstra.myworkoutassistant.shared.equipments.Generic
import com.gabstra.myworkoutassistant.shared.equipments.WeightLoadedEquipment
import com.gabstra.myworkoutassistant.shared.validateWorkoutStoreForRuntimeUse
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.Set
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.ExerciseDefinition
import com.gabstra.myworkoutassistant.shared.ExerciseLibraryPackage
import com.gabstra.myworkoutassistant.shared.PlanUpdatePackage
import com.gabstra.myworkoutassistant.shared.PlanUpdateStatus
import com.gabstra.myworkoutassistant.shared.planUpdate
import com.gabstra.myworkoutassistant.shared.normalizedForImport
import com.gabstra.myworkoutassistant.shared.motion.requireExerciseMovementPayloads
import com.gabstra.myworkoutassistant.shared.motion.restoreExerciseMovementBackups
import com.gabstra.myworkoutassistant.shared.deleteExerciseDefinition
import com.gabstra.myworkoutassistant.shared.effectiveFamilyId
import com.gabstra.myworkoutassistant.shared.addExerciseDefinition
import com.gabstra.myworkoutassistant.shared.normalizeExerciseFamilyMovements
import com.gabstra.myworkoutassistant.shared.normalizedForImport
import com.gabstra.myworkoutassistant.shared.importDefinitionBindings
import com.gabstra.myworkoutassistant.shared.normalizeExerciseFamilyMovementOwnership
import com.gabstra.myworkoutassistant.shared.updateExerciseDefinition
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Rest
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import com.gabstra.myworkoutassistant.shared.workoutcomponents.LoadHistoryPolicy
import com.gabstra.myworkoutassistant.shared.workoutcomponents.WorkoutComponent
import com.gabstra.myworkoutassistant.shared.workout.model.WorkoutSessionStatus
import com.gabstra.myworkoutassistant.shared.workout.model.resolveWorkoutSessionStatus
import com.gabstra.myworkoutassistant.sync.PhoneToWatchSyncCoordinator
import com.gabstra.myworkoutassistant.shared.datalayer.DataLayerPaths
import com.gabstra.myworkoutassistant.shared.datalayer.WorkoutSessionCommandKeys
import com.gabstra.myworkoutassistant.shared.datalayer.PROFILE_ID_KEY
import com.gabstra.myworkoutassistant.shared.datalayer.WorkoutSessionCommandType
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.PutDataMapRequest
import com.google.android.gms.wearable.Wearable
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.time.LocalDate
import java.time.DayOfWeek
import java.util.Calendar
import java.util.UUID

sealed class ScreenData() {
    class Workouts(val selectedTabIndex : Int) : ScreenData()
    class Plans() : ScreenData()
    class SessionPrescriptions(val sessionId: UUID) : ScreenData()
    class Settings() : ScreenData()
    class ErrorLogs() : ScreenData()
    class NewWorkout(val workoutPlanId: UUID? = null) : ScreenData()
    class Workout(val workoutId: UUID) : ScreenData()
    class EditWorkout(val workoutId: UUID) : ScreenData()
    class WorkoutDetail(
        val workoutId: UUID,
        val selectedTabIndex: Int = 0,
        val workoutHistoryId: UUID? = null
    ) : ScreenData()
    class WorkoutHistory(
        val workoutId: UUID,
        val workoutHistoryId: UUID? = null,
        val selectedTabIndex: Int = 2
    ) : ScreenData()
    class ExternalWorkoutSession(
        val externalSessionId: String,
    ) : ScreenData()
    class SensorSessions() : ScreenData()
    class SensorSessionDetail(
        val sessionId: UUID,
        val profileId: String? = null,
    ) : ScreenData()
    class ExerciseDetail(
        val workoutId: UUID,
        val selectedExerciseId: UUID,
        val selectedTabIndex: Int = 0,
        val workoutHistoryId: UUID? = null
    ) : ScreenData()
    class ExerciseHistory(
        val workoutId: UUID,
        val selectedExerciseId: UUID,
        val selectedTabIndex: Int = 0,
        val workoutHistoryId: UUID? = null
    ) : ScreenData()

    /** Multi-turn chat over exported exercise history (tool-backed retrieval). */
    class HistoryChatExercise(
        val workoutId: UUID,
        val exerciseId: UUID,
    ) : ScreenData()

    /** Multi-turn chat over one completed workout session export. */
    class HistoryChatWorkoutSession(
        val workoutId: UUID,
        val workoutHistoryId: UUID,
    ) : ScreenData()

    class NewExercise(val workoutId: UUID, val exerciseDefinitionId: UUID? = null, val skipLibrary: Boolean = false) : ScreenData()
    class EditExercise(val workoutId: UUID, val selectedExerciseId: UUID) : ScreenData()
    class NewExerciseDefinition : ScreenData()
    class EditExerciseDefinition(val exerciseDefinitionId: UUID) : ScreenData()

    class NewSuperset(val workoutId: UUID) : ScreenData()
    class EditSuperset(val workoutId: UUID, val selectedSupersetId: UUID) : ScreenData()

    class NewRest(val workoutId: UUID, val parentExerciseId: UUID?) : ScreenData()
    class EditRest(val workoutId: UUID, val selectedRest: Rest) : ScreenData()

    class NewRestSet(val workoutId: UUID, val parentExerciseId: UUID) : ScreenData()
    class EditRestSet(val workoutId: UUID, val selectedRestSet: RestSet, val parentExerciseId: UUID) : ScreenData()
    class InsertRestSetAfter(val workoutId: UUID, val exerciseId: UUID, val afterSetId: UUID) : ScreenData()
    class InsertRestAfter(val workoutId: UUID, val afterComponentId: UUID) : ScreenData()

    class NewSet(val workoutId: UUID, val parentExerciseId: UUID) : ScreenData()
    class EditSet(val workoutId: UUID, val selectedSet: Set, val parentExerciseId: UUID) : ScreenData()

    class NewEquipment(val equipmentType: EquipmentType) : ScreenData()
    class EditEquipment(val equipmentId: UUID, val equipmentType: EquipmentType) : ScreenData()
    
    /**
     * Converts ScreenData to a Bundle-compatible String key for use with SaveableStateProvider.
     * This is necessary because ScreenData instances cannot be directly used as Bundle keys on Android.
     */
    fun toSaveableKey(): String {
        return when (this) {
            is Workouts -> "Workouts_${selectedTabIndex}"
            is Plans -> "Plans"
            is SessionPrescriptions -> "SessionPrescriptions_${sessionId}"
            is Settings -> "Settings"
            is ErrorLogs -> "ErrorLogs"
            is NewWorkout -> "NewWorkout_${workoutPlanId?.toString() ?: "null"}"
            is Workout -> "Workout_${workoutId}"
            is EditWorkout -> "EditWorkout_${workoutId}"
            is WorkoutDetail -> "WorkoutDetail_${workoutId}_${selectedTabIndex}_${workoutHistoryId?.toString() ?: "null"}"
            is WorkoutHistory -> "WorkoutHistory_${workoutId}_${workoutHistoryId?.toString() ?: "null"}_${selectedTabIndex}"
            is ExternalWorkoutSession -> "ExternalWorkoutSession_${externalSessionId}"
            is SensorSessions -> "SensorSessions"
            is SensorSessionDetail -> "SensorSessionDetail_${profileId ?: "active"}_${sessionId}"
            is ExerciseDetail -> "ExerciseDetail_${workoutId}_${selectedExerciseId}_${selectedTabIndex}_${workoutHistoryId?.toString() ?: "null"}"
            is ExerciseHistory -> "ExerciseHistory_${workoutId}_${selectedExerciseId}_${selectedTabIndex}_${workoutHistoryId?.toString() ?: "null"}"
            is HistoryChatExercise -> "HistoryChatExercise_${workoutId}_${exerciseId}"
            is HistoryChatWorkoutSession -> "HistoryChatWorkoutSession_${workoutId}_${workoutHistoryId}"
            is NewExercise -> "NewExercise_${workoutId}_${exerciseDefinitionId}_${skipLibrary}"
            is EditExercise -> "EditExercise_${workoutId}_${selectedExerciseId}"
            is NewExerciseDefinition -> "NewExerciseDefinition"
            is EditExerciseDefinition -> "EditExerciseDefinition_${exerciseDefinitionId}"
            is NewSuperset -> "NewSuperset_${workoutId}"
            is EditSuperset -> "EditSuperset_${workoutId}_${selectedSupersetId}"
            is NewRest -> "NewRest_${workoutId}_${parentExerciseId?.toString() ?: "null"}"
            is EditRest -> "EditRest_${workoutId}_${selectedRest.id}"
            is NewRestSet -> "NewRestSet_${workoutId}_${parentExerciseId}"
            is EditRestSet -> "EditRestSet_${workoutId}_${selectedRestSet.id}_${parentExerciseId}"
            is InsertRestSetAfter -> "InsertRestSetAfter_${workoutId}_${exerciseId}_${afterSetId}"
            is InsertRestAfter -> "InsertRestAfter_${workoutId}_${afterComponentId}"
            is NewSet -> "NewSet_${workoutId}_${parentExerciseId}"
            is EditSet -> "EditSet_${workoutId}_${selectedSet.id}"
            is NewEquipment -> "NewEquipment_${equipmentType.name}"
            is EditEquipment -> "EditEquipment_${equipmentId}_${equipmentType.name}"
        }
    }

    /**
     * Stable identity for a rendered screen. This stays constant across internal tab/session
     * changes so AnimatedContent and SaveableStateHolder do not create duplicate screen trees.
     */
    fun screenIdentityKey(): String {
        return when (this) {
            is Workouts -> "Workouts"
            is Plans -> "Plans"
            is SessionPrescriptions -> "SessionPrescriptions_${sessionId}"
            is Settings -> "Settings"
            is ErrorLogs -> "ErrorLogs"
            is NewWorkout -> "NewWorkout_${workoutPlanId?.toString() ?: "null"}"
            is Workout -> "Workout_${workoutId}"
            is EditWorkout -> "EditWorkout_${workoutId}"
            is WorkoutDetail -> "WorkoutDetail_${workoutId}"
            is WorkoutHistory -> "WorkoutDetail_${workoutId}"
            is ExternalWorkoutSession -> "ExternalWorkoutSession_${externalSessionId}"
            is SensorSessions -> "SensorSessions"
            is SensorSessionDetail -> "SensorSessionDetail_${profileId ?: "active"}_${sessionId}"
            is ExerciseDetail -> "ExerciseDetail_${workoutId}_${selectedExerciseId}"
            is ExerciseHistory -> "ExerciseDetail_${workoutId}_${selectedExerciseId}"
            is HistoryChatExercise -> "HistoryChatExercise_${workoutId}_${exerciseId}"
            is HistoryChatWorkoutSession -> "HistoryChatWorkoutSession_${workoutId}_${workoutHistoryId}"
            is NewExercise -> "NewExercise_${workoutId}"
            is EditExercise -> "EditExercise_${workoutId}_${selectedExerciseId}"
            is NewExerciseDefinition -> "NewExerciseDefinition"
            is EditExerciseDefinition -> "EditExerciseDefinition_${exerciseDefinitionId}"
            is NewSuperset -> "NewSuperset_${workoutId}"
            is EditSuperset -> "EditSuperset_${workoutId}_${selectedSupersetId}"
            is NewRest -> "NewRest_${workoutId}_${parentExerciseId?.toString() ?: "null"}"
            is EditRest -> "EditRest_${workoutId}_${selectedRest.id}"
            is NewRestSet -> "NewRestSet_${workoutId}_${parentExerciseId}"
            is EditRestSet -> "EditRestSet_${workoutId}_${selectedRestSet.id}_${parentExerciseId}"
            is InsertRestSetAfter -> "InsertRestSetAfter_${workoutId}_${exerciseId}_${afterSetId}"
            is InsertRestAfter -> "InsertRestAfter_${workoutId}_${afterComponentId}"
            is NewSet -> "NewSet_${workoutId}_${parentExerciseId}"
            is EditSet -> "EditSet_${workoutId}_${selectedSet.id}"
            is NewEquipment -> "NewEquipment_${equipmentType.name}"
            is EditEquipment -> "EditEquipment_${equipmentId}_${equipmentType.name}"
        }
    }
}

private fun emptyWorkoutStore(): WorkoutStore {
    return WorkoutStore(
        workouts = emptyList(),
        birthDateYear = 0,
        weightKg = 0.0,
        equipments = emptyList(),
        accessoryEquipments = emptyList(),
        workoutPlans = emptyList(),
        progressionPercentageAmount = 0.0,
        measuredMaxHeartRate = null,
        restingHeartRate = null
    )
}

/**
 * Moves [workoutIds] to [targetPlanId], or detaches them from every plan when it is null.
 * The denormalized plan member lists are synchronized so persistence sees one consistent state.
 */
internal fun WorkoutStore.withWorkoutsMovedToPlan(
    workoutIds: kotlin.collections.Set<UUID>,
    targetPlanId: UUID?,
): WorkoutStore {
    val updatedWorkouts = workouts.map { workout ->
        if (workout.id in workoutIds) workout.copy(workoutPlanId = targetPlanId) else workout
    }
    return copy(workouts = updatedWorkouts).synchronizeWorkoutPlanMemberships()
}

/** Removes [planId] and detaches its workouts without deleting or reassigning any workout. */
internal fun WorkoutStore.withWorkoutPlanDeleted(planId: UUID): WorkoutStore {
    val updatedWorkouts = workouts.map { workout ->
        if (workout.workoutPlanId == planId) workout.copy(workoutPlanId = null) else workout
    }
    val updatedPlans = workoutPlans.filterNot { it.id == planId }
    return copy(
        workouts = updatedWorkouts,
        workoutPlans = updatedPlans,
        planGoals = planGoals?.minus(planId.toString())?.ifEmpty { null },
    )
        .synchronizeWorkoutPlanMemberships()
}

/**
 * Applies only the editable plan settings, leaving membership, order and any other fields on the
 * latest stored plan untouched.
 *
 * @return the updated store, or null when [planId] no longer exists.
 */
internal fun WorkoutStore.withWorkoutPlanSettings(
    planId: UUID,
    name: String,
    suggestNextPrescription: Boolean,
    goal: PlanGoal,
): WorkoutStore? {
    val currentPlan = workoutPlans.firstOrNull { it.id == planId } ?: return null
    val updatedPlan = currentPlan.copy(
        name = name,
        suggestNextPrescription = suggestNextPrescription,
    )
    val key = planId.toString()
    val goals = planGoals.orEmpty().let { if (goal.isEmpty) it - key else it + (key to goal) }.ifEmpty { null }
    if (updatedPlan == currentPlan && goals == planGoals) {
        return this
    }
    return copy(
        planGoals = goals,
        workoutPlans = workoutPlans.map { plan ->
            if (plan.id == planId) updatedPlan else plan
        },
    )
}

private data class AppState(
    val workoutStore: WorkoutStore = emptyWorkoutStore(),
    val selectedWorkoutPlanId: UUID? = null,
    /**
     * False until a plan filter has been chosen, either explicitly by the user or by the
     * initial default resolution. This distinction is required because a null plan id is
     * both the initial "nothing chosen yet" state and the user's explicit "No plan" filter.
     */
    val isWorkoutPlanSelectionResolved: Boolean = false,
)

internal data class WorkoutPlanSelection(
    val planId: UUID?,
    val isResolved: Boolean,
)

/**
 * Keeps [requestedPlanId] only while it names a plan in [plans]; every other request becomes the
 * explicit "No plan" filter instead of selecting a plan that the picker cannot display.
 */
internal fun resolveRequestedWorkoutPlanSelection(
    plans: List<WorkoutPlan>,
    requestedPlanId: UUID?,
): UUID? = requestedPlanId?.takeIf { planId -> plans.any { it.id == planId } }

/**
 * Resolves the plan filter that should stay active after the workout store is normalized or
 * reloaded.
 *
 * An unresolved selection defaults to the first plan once plans exist. Once resolved, the exact
 * choice survives store mutations: an explicit "No plan" selection stays null, and a selected
 * plan that has been deleted falls back to "No plan" so its detached workouts remain visible.
 */
internal fun resolveWorkoutPlanSelection(
    plans: List<WorkoutPlan>,
    workouts: List<Workout>,
    currentSelection: UUID?,
    isResolved: Boolean,
): WorkoutPlanSelection {
    val planIds = plans.mapTo(mutableSetOf()) { it.id }
    if (isResolved) {
        return WorkoutPlanSelection(
            planId = currentSelection?.takeIf { it in planIds },
            isResolved = true,
        )
    }

    if (currentSelection != null && currentSelection in planIds) {
        return WorkoutPlanSelection(currentSelection, isResolved = true)
    }

    val unassignedPlan = plans.firstOrNull { isReservedWorkoutPlanName(it.name) }
    val defaultPlan = when {
        unassignedPlan != null &&
            (plans.size == 1 || workouts.any { it.workoutPlanId == unassignedPlan.id }) ->
            unassignedPlan

        else -> plans.minByOrNull { it.order }
    }
    return WorkoutPlanSelection(
        planId = defaultPlan?.id,
        isResolved = defaultPlan != null,
    )
}

enum class BackupOperation { SAVING, RESTORING }

data class LibraryImportCounts(val added: Int, val updated: Int)

class AppViewModel(
    application: Application
) : AndroidViewModel(application) {
    companion object {
        private const val TAG = "AppViewModel"
        private const val DEBUG_TAG = "WorkoutHistDebug"
    }
    private val screenDataStack = mutableStateListOf<ScreenData>(ScreenData.Workouts(0))

    override fun onCleared() {
        // #region agent log
        Log.d(DEBUG_TAG, "AppViewModel.onCleared ViewModelId=${System.identityHashCode(this)} viewModelScope cancelled")
        // #endregion
    }

    private val _state = MutableStateFlow(AppState())
    private val _operationError = MutableStateFlow<String?>(null)
    val operationError = _operationError.asStateFlow()

    fun showOperationError(message: String?) {
        _operationError.value = message
    }

    /** Finish pending edits without scheduling a watch push of the outgoing snapshot. */
    suspend fun flushBeforeRestore() = saveDebouncer.flush()

    private val _backupOperation = MutableStateFlow<BackupOperation?>(null)
    val backupOperation = _backupOperation.asStateFlow()

    fun launchBackup(operation: BackupOperation, action: suspend () -> Unit) {
        viewModelScope.launch {
            if (!_backupOperation.compareAndSet(null, operation)) return@launch
            try {
                action()
            } finally {
                _backupOperation.value = null
            }
        }
    }

    private val _isInitialDataLoaded = MutableStateFlow(false)
    private val _workoutStoreValidationError = MutableStateFlow<WorkoutStoreValidationException?>(null)
    private val _completionRecoveryPending = MutableStateFlow<List<UUID>>(emptyList())
    val completionRecoveryPending = _completionRecoveryPending.asStateFlow()
    private val _completionRecoveryNeedsExplicitApply = MutableStateFlow(false)
    val completionRecoveryNeedsExplicitApply = _completionRecoveryNeedsExplicitApply.asStateFlow()
    private var completionRecoveryProfile: String? = null
    private var _userAge = mutableIntStateOf(0)
    private var pendingExternalPage: String? = null

    /**
     * Load workout store from disk asynchronously. Call once from the UI (e.g. NavHost).
     * When complete, [isInitialDataLoaded] becomes true.
     */
    fun loadWorkoutStore() {
        viewModelScope.launch {
            try {
                val app = getApplication<Application>()
                val recoveryProfileId = com.gabstra.myworkoutassistant.shared.profile.Profiles.activeProfileId(app)
                val repo = WorkoutStoreRepository(
                    com.gabstra.myworkoutassistant.shared.profile.Profiles.directory(app, recoveryProfileId).apply { mkdirs() }, app.filesDir
                )
                val (store, pending, needsExplicitApply) = withContext(Dispatchers.IO) {
                    val service = com.gabstra.myworkoutassistant.shared.workout.persistence.CompletionRecoveryService.forDatabase(AppDatabase.getDatabase(app, recoveryProfileId), repo)
                    val unresolved = service.recoverPending()
                    Triple(repo.getWorkoutStore(), unresolved, service.hasAmbiguousLegacyPending())
                }
                completionRecoveryProfile = recoveryProfileId
                _completionRecoveryPending.value = pending
                _completionRecoveryNeedsExplicitApply.value = needsExplicitApply
                validateWorkoutStoreForRuntimeUse(store)
                _workoutStoreValidationError.value = null
                setWorkoutStoreState(
                    store,
                    triggerSend = false,
                    repairPlanOnlyMembership = true,
                )
                refreshWorkoutHistories(store.workouts)
                _isInitialDataLoaded.value = true
                openPendingExternalPage()
            } catch (e: WorkoutStoreValidationException) {
                Log.e(TAG, "Workout store validation failed during startup load: ${e.userMessage}")
                _workoutStoreValidationError.value = e
                _isInitialDataLoaded.value = true
                openPendingExternalPage()
            } catch (e: Exception) {
                _isInitialDataLoaded.value = true
                openPendingExternalPage()
            }
        }
    }

    fun resolveCompletionRecovery(keepCurrent: Boolean) {
        val profile = completionRecoveryProfile ?: return
        val ids = _completionRecoveryPending.value
        viewModelScope.launch {
            val app = getApplication<Application>()
            val (remaining, store, needsExplicitApply) = withContext(Dispatchers.IO) {
                val repository = WorkoutStoreRepository(Profiles.directory(app, profile).apply { mkdirs() }, app.filesDir)
                val service = com.gabstra.myworkoutassistant.shared.workout.persistence.CompletionRecoveryService.forDatabase(AppDatabase.getDatabase(app, profile), repository)
                if (keepCurrent) service.keepCurrentWorkout(ids)
                // Safe retry only: legacy ambiguous rows stay pending for an explicit choice.
                val pending = service.recoverPending()
                Triple(pending, repository.getWorkoutStore(), service.hasAmbiguousLegacyPending())
            }
            if (Profiles.activeProfileId(app) == profile) {
                _completionRecoveryPending.value = remaining
                _completionRecoveryNeedsExplicitApply.value = needsExplicitApply
                setWorkoutStoreState(store, triggerSend = false, repairPlanOnlyMembership = true)
            }
        }
    }

    /**
     * Explicit user choice to apply the recorded session, including ambiguous legacy rows whose
     * values may overwrite edits made after the session finished.
     */
    fun applyCompletionRecovery() {
        val profile = completionRecoveryProfile ?: return
        viewModelScope.launch {
            val app = getApplication<Application>()
            val (remaining, store, needsExplicitApply) = withContext(Dispatchers.IO) {
                val repository = WorkoutStoreRepository(Profiles.directory(app, profile).apply { mkdirs() }, app.filesDir)
                val service = com.gabstra.myworkoutassistant.shared.workout.persistence.CompletionRecoveryService.forDatabase(AppDatabase.getDatabase(app, profile), repository)
                val pending = service.recoverPending(allowLegacyApply = true)
                Triple(pending, repository.getWorkoutStore(), service.hasAmbiguousLegacyPending())
            }
            if (Profiles.activeProfileId(app) == profile) {
                _completionRecoveryPending.value = remaining
                _completionRecoveryNeedsExplicitApply.value = needsExplicitApply
                setWorkoutStoreState(store, triggerSend = false, repairPlanOnlyMembership = true)
            }
        }
    }

    /**
     * Turns motion recording on or off for the watch session that is currently running.
     * The watch validates and applies it; its next heartbeat reports the resulting state back.
     */
    fun setWatchMotionCaptureEnabled(workoutId: UUID, enabled: Boolean) {
        val application = getApplication<Application>()
        viewModelScope.launch(Dispatchers.IO) {
            val request = PutDataMapRequest.create(
                DataLayerPaths.WORKOUT_SESSION_COMMAND_PATH
            ).apply {
                dataMap.putString(
                    WorkoutSessionCommandKeys.COMMAND,
                    WorkoutSessionCommandType.MOTION_CAPTURE.wireValue
                )
                dataMap.putString(WorkoutSessionCommandKeys.WORKOUT_ID, workoutId.toString())
                dataMap.putBoolean(WorkoutSessionCommandKeys.ENABLED, enabled)
                // Every connected watch receives this item; only the one on this profile acts.
                dataMap.putString(PROFILE_ID_KEY, Profiles.activeProfileId(application))
                dataMap.putLong(
                    WorkoutSessionCommandKeys.SENT_AT_EPOCH_MS,
                    System.currentTimeMillis()
                )
            }.asPutDataRequest().setUrgent()

            runCatching {
                Tasks.await(Wearable.getDataClient(application).putDataItem(request))
                val db = AppDatabase.getDatabase(application)
                db.workoutRecordDao().getWorkoutRecordByWorkoutId(workoutId)?.let { record ->
                    db.workoutRecordDao().insert(record.copy(motionCaptureEnabled = enabled))
                }
            }.onFailure { exception ->
                Log.w(TAG, "Failed to send motion capture command for $workoutId", exception)
            }
            refreshWorkoutHistories(workoutStore.workouts)
        }
    }

    fun openExternalPage(page: String?) {
        if (!_isInitialDataLoaded.value) {
            pendingExternalPage = page
            return
        }
        navigateToExternalPage(page)
    }

    private fun openPendingExternalPage() {
        val page = pendingExternalPage ?: return
        pendingExternalPage = null
        navigateToExternalPage(page)
    }

    private fun navigateToExternalPage(page: String?) {
        when (page) {
            "workouts" -> setScreenData(ScreenData.Workouts(1))
            "settings" -> setScreenData(ScreenData.Settings())
        }
    }

    // Convert currentScreenData to a MutableState
    var currentScreenData: ScreenData by mutableStateOf(screenDataStack.lastOrNull() ?: ScreenData.Workouts(0))
        private set

    // Debouncer for workout saves
    private val saveDebouncer = WorkoutSaveDebouncer(viewModelScope, debounceDelayMs = 5000L)

    val userAge: State<Int> = _userAge

    val workoutStoreFlow: StateFlow<WorkoutStore> = _state
        .map { it.workoutStore }
        .stateIn(
            scope = viewModelScope,
            started = SharingStarted.WhileSubscribed(5_000),
            initialValue = _state.value.workoutStore
        )

    val workoutsFlow: StateFlow<List<Workout>> = workoutStoreFlow
        .map { it.workouts }
        .stateIn(
            scope = viewModelScope,
            started = SharingStarted.WhileSubscribed(5_000),
            initialValue = _state.value.workoutStore.workouts
        )

    val workoutPlansFlow: StateFlow<List<WorkoutPlan>> = workoutStoreFlow
        .map { sortWorkoutPlansWithUnassignedLast(it.workoutPlans) }
        .stateIn(
            scope = viewModelScope,
            started = SharingStarted.WhileSubscribed(5_000),
            initialValue = _state.value.workoutStore.workoutPlans
        )

    val equipmentsFlow: StateFlow<List<WeightLoadedEquipment>> = workoutStoreFlow
        .map { it.equipments }
        .stateIn(
            scope = viewModelScope,
            started = SharingStarted.WhileSubscribed(5_000),
            initialValue = _state.value.workoutStore.equipments
        )

    val accessoryEquipmentsFlow: StateFlow<List<AccessoryEquipment>> = workoutStoreFlow
        .map { it.accessoryEquipments }
        .stateIn(
            scope = viewModelScope,
            started = SharingStarted.WhileSubscribed(5_000),
            initialValue = _state.value.workoutStore.accessoryEquipments
        )

    val selectedWorkoutPlanIdFlow: StateFlow<UUID?> = _state
        .map { it.selectedWorkoutPlanId }
        .stateIn(
            scope = viewModelScope,
            started = SharingStarted.WhileSubscribed(5_000),
            initialValue = _state.value.selectedWorkoutPlanId
        )

    val workoutStore: WorkoutStore
        get() = _state.value.workoutStore

    private val _updateNotificationFlow = MutableStateFlow<String?>(null)
    val updateNotificationFlow = _updateNotificationFlow.asStateFlow()
    val workoutStoreValidationError: StateFlow<WorkoutStoreValidationException?> =
        _workoutStoreValidationError.asStateFlow()

    var selectedHomeTab by mutableIntStateOf(0)
        private set

    fun setSelectedWorkoutPlanId(planId: UUID?) {
        _state.update { current ->
            current.copy(
                selectedWorkoutPlanId = resolveRequestedWorkoutPlanSelection(
                    plans = current.workoutStore.workoutPlans,
                    requestedPlanId = planId,
                ),
                isWorkoutPlanSelectionResolved = true,
            )
        }
    }

    fun triggerUpdate() {
        _updateNotificationFlow.value = System.currentTimeMillis().toString()
    }

    fun scheduleHistorySync(context: Context) {
        viewModelScope.launch {
            PhoneToWatchSyncCoordinator.onPhoneDataPersisted(context.applicationContext, explicitHistoryChange = true)
        }
    }

    fun clearWorkoutStoreValidationError() {
        _workoutStoreValidationError.value = null
    }

    var checkedHealthPermission by mutableStateOf(false)
        private set

    fun setHealthPermissionsChecked() {
        checkedHealthPermission = true
    }

    var hasHealthPermissions by mutableStateOf(false)
        private set

    fun setHealthPermissions(hasPermissions: Boolean) {
        hasHealthPermissions = hasPermissions
    }

    private val _updateMobileFlow = MutableStateFlow<String?>(null)
    val updateMobileFlow = _updateMobileFlow.asStateFlow()

    fun triggerMobile() {
        _updateMobileFlow.value = System.currentTimeMillis().toString()
    }

    val isInitialDataLoaded: StateFlow<Boolean> = _isInitialDataLoaded.asStateFlow()

    fun setInitialDataLoaded(loaded: Boolean) {
        _isInitialDataLoaded.value = loaded
    }

    fun setHomeTab(tabIndex: Int) {
        selectedHomeTab = tabIndex
        if (currentScreenData is ScreenData.Workouts && screenDataStack.isNotEmpty()) {
            val updatedRoot = ScreenData.Workouts(tabIndex)
            screenDataStack[screenDataStack.lastIndex] = updatedRoot
            currentScreenData = updatedRoot
        }
    }

    fun initScreenData(screenData: ScreenData) {
        screenDataStack.clear()
        currentScreenData = screenData
    }

    fun setScreenData(screenData: ScreenData,skipStack: Boolean = false) {
        // Note: Cannot log here without context - logging moved to composables
        currentScreenData = screenData
        if(!skipStack){
            screenDataStack.add(screenData)
        }
    }

    //function to update current screen data
    fun updateScreenData(screenData: ScreenData) {
        currentScreenData = screenData
        screenDataStack[screenDataStack.size - 1] = screenData
    }

    fun updateScreenDataIfChanged(screenData: ScreenData) {
        if (currentScreenData.toSaveableKey() != screenData.toSaveableKey()) {
            updateScreenData(screenData)
        }
    }

    fun goBack(): Boolean {
        if (screenDataStack.size > 1) {
            screenDataStack.removeAt(screenDataStack.size - 1)
            currentScreenData = screenDataStack.last()
            return true
        } else if (screenDataStack.size == 1) {
            // Handle the case where stack size is 1
            // You can perform some action here if needed
            return false
        }
        return false
    }

    fun navigationStack(): List<ScreenData> = screenDataStack.toList()

    fun popToScreen(screen: ScreenData) {
        // Breadcrumb items retain the exact ScreenData instance from the navigation stack.
        // Rendering identities are intentionally shared by related pages (for example,
        // workout detail and workout history), so they cannot identify a breadcrumb target.
        val targetIndex = screenDataStack.indexOfLast { it === screen }
        if (targetIndex < 0) return
        while (screenDataStack.lastIndex > targetIndex) {
            screenDataStack.removeAt(screenDataStack.lastIndex)
        }
        currentScreenData = screenDataStack.last()
    }

    fun openWorkoutPlanFromBreadcrumb(planId: UUID) {
        setSelectedWorkoutPlanId(planId)
        screenDataStack.clear()
        val root = ScreenData.Workouts(1)
        screenDataStack.add(root)
        currentScreenData = root
        selectedHomeTab = 1
    }

    fun addExerciseDefinition(definition: ExerciseDefinition) {
        updateWorkoutStore(workoutStore.addExerciseDefinition(definition))
    }

    fun updateExerciseDefinition(definition: ExerciseDefinition) {
        updateWorkoutStore(workoutStore.updateExerciseDefinition(definition))
    }

    fun deleteExerciseDefinition(definitionId: UUID) {
        updateWorkoutStore(workoutStore.deleteExerciseDefinition(definitionId))
    }

    /**
     * Applies the changes of [update] that still match, versioning workouts that have history as
     * editing them would. Returns the number of changes applied.
     */
    suspend fun applyPlanUpdate(update: PlanUpdatePackage): Int {
        val context = getApplication<Application>()
        update.library?.takeIf { it.exerciseDefinitions.isNotEmpty() }?.let { library ->
            withContext(Dispatchers.IO) {
                restoreExerciseMovementBackups(context, library.exerciseMovements)
                requireExerciseMovementPayloads(
                    context,
                    workoutStore.copy(
                        exerciseDefinitions = library.exerciseDefinitions.normalizedForImport(),
                        workouts = emptyList(),
                    ),
                )
            }
            importExerciseLibrary(library)
        }
        val currentWorkouts = workouts
        val result = workoutStore.copy(workouts = currentWorkouts).planUpdate(update.changes)
        val withHistory = withContext(Dispatchers.IO) {
            val dao = AppDatabase.getDatabase(context).workoutHistoryDao()
            result.workouts.map { (old, _) ->
                WorkoutManager.workoutVersionIds(old, currentWorkouts)
                    .any { versionId -> dao.workoutHistoryExistsByWorkoutId(versionId) }
            }
        }
        check(workouts == currentWorkouts) { context.getString(R.string.loc_workout_list_changed) }
        val updatedWorkouts = result.workouts.zip(withHistory)
            .fold(currentWorkouts) { list, (change, hasHistory) ->
                applyWorkoutUpdate(list, change.first, change.second, hasHistory)
            }
        val candidate = workoutStore.copy(workouts = updatedWorkouts).synchronizeWorkoutPlanMemberships()
        validateWorkoutStoreForRuntimeUse(candidate)
        updateWorkoutStore(candidate)
        scheduleWorkoutSave(context)
        return result.rows.count { it.status == PlanUpdateStatus.APPLY }
    }

    fun importExerciseLibrary(exerciseLibrary: ExerciseLibraryPackage): LibraryImportCounts {
        require(exerciseLibrary.exerciseDefinitions.isNotEmpty()) {
            getApplication<Application>().getString(R.string.loc_library_empty)
        }
        val appContext = getApplication<Application>()

        fun <T> mergeReferencesById(
            existing: List<T>,
            imported: List<T>,
            idOf: (T) -> UUID,
            kindOf: (T) -> String,
            itemLabel: String,
        ): List<T> {
            val existingById = existing.associateBy(idOf)
            imported.forEach { importedItem ->
                val id = idOf(importedItem)
                val existingItem = existingById[id] ?: return@forEach
                require(kindOf(existingItem) == kindOf(importedItem)) {
                    appContext.getString(
                        R.string.loc_library_type_conflict,
                        itemLabel,
                        id.toString(),
                        kindOf(existingItem),
                        kindOf(importedItem)
                    )
                }
            }
            return existing + imported.filterNot { idOf(it) in existingById }
        }

        val existingPrimaryIds = workoutStore.equipments.mapTo(mutableSetOf()) { it.id }
        val existingAccessoryIds = workoutStore.accessoryEquipments.mapTo(mutableSetOf()) { it.id }
        val importedPrimaryIds = exerciseLibrary.equipments.mapTo(mutableSetOf()) { it.id }
        val importedAccessoryIds = exerciseLibrary.accessoryEquipments.mapTo(mutableSetOf()) { it.id }
        require((importedPrimaryIds intersect existingAccessoryIds).isEmpty()) {
            appContext.getString(
                R.string.loc_library_primary_id_conflict,
                (importedPrimaryIds intersect existingAccessoryIds).toString()
            )
        }
        require((importedAccessoryIds intersect existingPrimaryIds).isEmpty()) {
            appContext.getString(
                R.string.loc_library_accessory_id_conflict,
                (importedAccessoryIds intersect existingPrimaryIds).toString()
            )
        }

        val mergedEquipment = mergeReferencesById(
            workoutStore.equipments,
            exerciseLibrary.equipments,
            { it.id },
            { it.type.name },
            appContext.getString(R.string.loc_equipment_label),
        )
        val mergedAccessories = mergeReferencesById(
            workoutStore.accessoryEquipments,
            exerciseLibrary.accessoryEquipments,
            { it.id },
            { EquipmentType.ACCESSORY.name },
            appContext.getString(R.string.loc_accessory_equipment_label),
        )
        val normalized = exerciseLibrary.exerciseDefinitions.normalizedForImport()
        val bindings = workoutStore.importDefinitionBindings(normalized)
        val importedDefinitions = normalized.filterNot { definition ->
            bindings[definition.id]?.let { it.id != definition.id } == true
        }
        val importedDefinitionsById = importedDefinitions.associateBy { it.id }
        importedDefinitions.forEach { importedDefinition ->
            val existingDefinition = workoutStore.exerciseDefinitions
                .firstOrNull { it.id == importedDefinition.id }
                ?: return@forEach
            require(
                existingDefinition.copy(movementRef = importedDefinition.movementRef) ==
                    importedDefinition
            ) {
                appContext.getString(
                    R.string.loc_definition_conflict,
                    importedDefinition.id.toString()
                )
            }
        }
        val mergedDefinitions = (
            workoutStore.exerciseDefinitions.map { existingDefinition ->
                importedDefinitionsById[existingDefinition.id] ?: existingDefinition
            } + importedDefinitions.filterNot { importedDefinition ->
                workoutStore.exerciseDefinitions.any { it.id == importedDefinition.id }
            }
        ).normalizeExerciseFamilyMovements()
        val equipmentIds = mergedEquipment.mapTo(mutableSetOf()) { it.id }
        val accessoryIds = mergedAccessories.mapTo(mutableSetOf()) { it.id }
        importedDefinitions.forEach { definition ->
            require(definition.equipmentId == null || definition.equipmentId in equipmentIds) {
                appContext.getString(
                    R.string.loc_definition_missing_equipment,
                    definition.name,
                    definition.equipmentId?.toString().orEmpty()
                )
            }
            val missingAccessories = definition.requiredAccessoryEquipmentIds.orEmpty()
                .filterNot { it in accessoryIds || it in equipmentIds }
            require(missingAccessories.isEmpty()) {
                appContext.getString(
                    R.string.loc_definition_missing_accessories,
                    definition.name,
                    missingAccessories.toString()
                )
            }
        }

        val previous = workoutStore.exerciseDefinitions.associateBy { it.id }
        val merged = workoutStore.copy(
            exerciseDefinitions = mergedDefinitions,
            equipments = mergedEquipment,
            accessoryEquipments = mergedAccessories,
        ).normalizeExerciseFamilyMovementOwnership()
        updateWorkoutStore(merged)
        // An existing definition may only differ in its movement, so that is what an update means.
        return LibraryImportCounts(
            added = merged.exerciseDefinitions.count { it.id !in previous },
            updated = merged.exerciseDefinitions.count {
                previous[it.id]?.let { old -> old.movementRef != it.movementRef } == true
            },
        )
    }
    /**
     * The active plan filter, including the explicit "No plan" (null) selection.
     *
     * Default selection and stale-plan fallback are resolved by [setWorkoutStoreState], so this
     * flow must not substitute another plan for a user-chosen null.
     */
    val effectiveSelectedWorkoutPlanIdFlow: StateFlow<UUID?> = selectedWorkoutPlanIdFlow

    private val _groupedWorkoutHistories = MutableStateFlow<Map<LocalDate, List<WorkoutHistory>>?>(null)
    val groupedWorkoutHistories: StateFlow<Map<LocalDate, List<WorkoutHistory>>?> = _groupedWorkoutHistories.asStateFlow()

    private val _workoutHistorySessionStatuses =
        MutableStateFlow<Map<UUID, WorkoutSessionStatus?>?>(null)
    val workoutHistorySessionStatuses: StateFlow<Map<UUID, WorkoutSessionStatus?>?> =
        _workoutHistorySessionStatuses.asStateFlow()

    private val _workoutByIdForHistories = MutableStateFlow<Map<UUID, Workout>?>(null)
    val workoutByIdForHistories: StateFlow<Map<UUID, Workout>?> = _workoutByIdForHistories.asStateFlow()

    fun loadWorkoutHistories(workoutsForHistory: List<Workout>) {
        // #region agent log
        Log.d(DEBUG_TAG, "loadWorkoutHistories entry H1 workoutCount=${workoutsForHistory.size}")
        // #endregion
        viewModelScope.launch {
            refreshWorkoutHistories(workoutsForHistory)
        }
    }

    private suspend fun refreshWorkoutHistories(workoutsForHistory: List<Workout>) {
        val viewModelId = System.identityHashCode(this)
        // #region agent log
        Log.d(DEBUG_TAG, "refreshWorkoutHistories job started ViewModelId=$viewModelId")
        // #endregion
        try {
            val grouped = withContext(Dispatchers.IO) {
                val db = AppDatabase.getDatabase(getApplication<Application>())
                val workoutHistoryDao = db.workoutHistoryDao()
                val setHistoryDao = db.setHistoryDao()
                val all = workoutHistoryDao.getAllWorkoutHistories()
                val preferredWorkoutByGlobalId = workoutsForHistory
                    .groupBy { it.globalId }
                    .mapValues { (_, workoutsForGlobalId) ->
                        workoutsForGlobalId.firstOrNull { it.isActive } ?: workoutsForGlobalId.first()
                    }
                val workoutHistoryIdsWithSets = setHistoryDao.getAllSetHistories()
                    .mapNotNull { it.workoutHistoryId }
                    .toSet()
                val filtered = all.filter { history ->
                    workoutHistoryIdsWithSets.contains(history.id) &&
                        history.globalId in preferredWorkoutByGlobalId
                }
                val groupedMap = filtered.groupBy { it.date }
                val recordsByHistoryId =
                    db.workoutRecordDao().getAll().associateBy { it.workoutHistoryId }
                val sessionStatuses = filtered.associate { history ->
                    history.id to runCatching {
                        resolveWorkoutSessionStatus(history, recordsByHistoryId[history.id])
                    }.onFailure { e ->
                        Log.e(
                            DEBUG_TAG,
                            "resolveWorkoutSessionStatus failed historyId=${history.id}",
                            e
                        )
                    }.getOrNull()
                }
                // #region agent log
                Log.d(DEBUG_TAG, "refreshWorkoutHistories H2 allCount=${all.size} workoutCount=${workoutsForHistory.size} groupedSize=${groupedMap.size}")
                // #endregion
                groupedMap to sessionStatuses
            }
            val byId = workoutsForHistory.associateBy { it.id }.toMutableMap()
            val preferredWorkoutByGlobalId = workoutsForHistory
                .groupBy { it.globalId }
                .mapValues { (_, workoutsForGlobalId) ->
                    workoutsForGlobalId.firstOrNull { it.isActive } ?: workoutsForGlobalId.first()
                }

            grouped.first.values.asSequence()
                .flatten()
                .forEach { history ->
                    val resolvedWorkout = preferredWorkoutByGlobalId[history.globalId]
                    if (resolvedWorkout != null) {
                        byId.putIfAbsent(history.workoutId, resolvedWorkout)
                    }
                }
            _groupedWorkoutHistories.value = grouped.first
            _workoutHistorySessionStatuses.value = grouped.second
            _workoutByIdForHistories.value = byId
            // #region agent log
            Log.d(DEBUG_TAG, "refreshWorkoutHistories set groupedSize=${grouped.first.size}")
            // #endregion
        } catch (e: Exception) {
            if (_groupedWorkoutHistories.value == null) {
                _groupedWorkoutHistories.value = emptyMap()
            }
            if (_workoutHistorySessionStatuses.value == null) {
                _workoutHistorySessionStatuses.value = emptyMap()
            }
            if (_workoutByIdForHistories.value == null) {
                _workoutByIdForHistories.value = workoutsForHistory.associateBy { it.id }
            }
            // #region agent log
            Log.e(DEBUG_TAG, "refreshWorkoutHistories error ViewModelId=$viewModelId (ViewModel cleared = Activity destroyed; look for MainActivity.finish log for stack trace)", e)
            // #endregion
        }
    }

    fun getEquipmentById(equipmentId: UUID): WeightLoadedEquipment? {
        return (equipments + generic).find { it.id == equipmentId }
    }

    fun getAccessoryEquipmentById(equipmentId: UUID): AccessoryEquipment? {
        return workoutStore.accessoryEquipments.find { it.id == equipmentId }
    }

    fun getLinkedSupportName(id: UUID): String? {
        return getAccessoryEquipmentById(id)?.name ?: getEquipmentById(id)?.name
    }

    fun getWorkoutById(workoutId: UUID): Workout? {
        return workouts.find { it.id == workoutId }
    }

    fun getExerciseById(workout: Workout, exerciseId: UUID): Exercise? {
        return findExerciseInComponents(workout.workoutComponents, exerciseId)
    }

    private fun findExerciseInComponents(components: List<WorkoutComponent>, exerciseId: UUID): Exercise? {
        for (component in components) {
            if (component is Exercise && component.id == exerciseId) {
                return component
            }
            if (component is Superset) {
                val exerciseInSuperset = findExerciseInComponents(component.exercises, exerciseId)
                if (exerciseInSuperset != null) {
                    return exerciseInSuperset
                }
            }
        }
        return null
    }

    var workouts: List<Workout>
        get() = workoutStore.workouts
        private set(value) {
            setWorkoutStoreState(workoutStore.copy(workouts = value))
        }

    var equipments: List<WeightLoadedEquipment>
        get() = workoutStore.equipments
        private set(value) {
            setWorkoutStoreState(workoutStore.copy(equipments = value))
        }

    public val GENERIC_ID = UUID.fromString("babe5d97-a86d-4ec2-84b6-634034aa847c")
    private val generic = Generic(GENERIC_ID, name = "Generic")

    val equipmentsFlowWithGeneric: StateFlow<List<WeightLoadedEquipment>> = equipmentsFlow
        .map { equipments ->
            if (equipments.any { it.id == GENERIC_ID }) equipments
            else equipments + generic
        }
        .stateIn(
            scope = viewModelScope,
            started = SharingStarted.WhileSubscribed(5_000),
            initialValue = run {
                val base = workoutStore.equipments
                if (base.any { it.id == GENERIC_ID }) base else base + generic
            }
        )

    private fun adjustWorkouts(workouts: List<Workout>): List<Workout> {
        return workouts.map { workout ->
            val adjustedWorkoutComponents = workout.workoutComponents.map { workoutComponent ->
                when (workoutComponent) {
                    is Exercise -> {
                        val normalizedExercise = normalizeCalibrationSubcategories(workoutComponent)
                        normalizedExercise.copy(
                            sets = ensureRestSeparatedBySets(normalizedExercise.sets),
                            requiredAccessoryEquipmentIds = normalizedExercise.requiredAccessoryEquipmentIds ?: emptyList()
                        )
                    }
                    is Superset -> workoutComponent.copy(exercises = workoutComponent.exercises.map { exercise ->
                        val normalizedExercise = normalizeCalibrationSubcategories(exercise)
                        normalizedExercise.copy(
                            sets = ensureRestSeparatedBySets(normalizedExercise.sets),
                            requiredAccessoryEquipmentIds = normalizedExercise.requiredAccessoryEquipmentIds ?: emptyList()
                        )
                    })
                    is Rest -> workoutComponent
                }
            }

            workout.copy(workoutComponents = ensureRestSeparatedByExercises(adjustedWorkoutComponents))
        }
    }

    /**
     * @param repairPlanOnlyMembership true for data loaded from storage, where legacy one-sided
     * plan membership must be backfilled instead of erased. Imported stores are repaired before
     * merging. Explicit user moves and deletes pass false so their synchronized state stays
     * authoritative.
     */
    private fun normalizeWorkoutStore(
        newWorkoutStore: WorkoutStore,
        repairPlanOnlyMembership: Boolean = false,
    ): WorkoutStore {
        val adjustedWorkouts = adjustWorkouts(newWorkoutStore.workouts)
        val validWorkoutGlobalIds = adjustedWorkouts.map { it.globalId }.toSet()
        fun normalizeRules(rules: List<WeeklyProgressOverride>) = rules
            .groupBy { it.weekStart }
            .values
            .map { overridesForWeek ->
                val latestOverride = overridesForWeek.last()
                latestOverride.copy(
                    includedWorkoutGlobalIds = latestOverride.includedWorkoutGlobalIds
                        .asSequence()
                        .filter { it in validWorkoutGlobalIds }
                        .distinct()
                        .sortedBy { it.toString() }
                        .toList()
                )
            }
            .sortedBy { it.weekStart }

        return newWorkoutStore.copy(
            workouts = adjustedWorkouts,
            weeklyProgressOverrides = normalizeRules(newWorkoutStore.weeklyProgressOverrides),
            profileWeeklyProgressOverrides = newWorkoutStore.profileWeeklyProgressOverrides?.let(::normalizeRules),
        ).convertUnassignedPlansToUngroupedWorkouts(repairPlanOnlyMembership)
    }

    private fun setWorkoutStoreState(
        newWorkoutStore: WorkoutStore,
        triggerSend: Boolean = true,
        repairPlanOnlyMembership: Boolean = false,
    ) {
        val normalizedStore = normalizeWorkoutStore(
            newWorkoutStore,
            repairPlanOnlyMembership = repairPlanOnlyMembership,
        )
        val currentYear = Calendar.getInstance().get(Calendar.YEAR)
        _userAge.intValue = currentYear - normalizedStore.birthDateYear
        val currentState = _state.value
        val selection = resolveWorkoutPlanSelection(
            plans = normalizedStore.workoutPlans,
            workouts = normalizedStore.workouts,
            currentSelection = currentState.selectedWorkoutPlanId,
            isResolved = currentState.isWorkoutPlanSelectionResolved,
        )
        _state.update { current ->
            current.copy(
                workoutStore = normalizedStore,
                selectedWorkoutPlanId = selection.planId,
                isWorkoutPlanSelectionResolved = selection.isResolved,
            )
        }
        if (triggerSend) {
            triggerMobile()
        }
    }

    fun updateWorkoutStore(
        newWorkoutStore: WorkoutStore,
        triggerSend: Boolean = true,
        repairPlanOnlyMembership: Boolean = false,
    ) {
        val cleanedWorkoutStore = fixExercisesWithInvalidEquipmentIds(newWorkoutStore)
        setWorkoutStoreState(
            cleanedWorkoutStore,
            triggerSend = triggerSend,
            repairPlanOnlyMembership = repairPlanOnlyMembership,
        )
    }

    fun getWeeklyProgressOverride(weekStart: LocalDate, firstDayOfWeek: DayOfWeek = DayOfWeek.MONDAY): WeeklyProgressOverride? {
        val canonicalWeekStart = getStartOfWeek(weekStart, firstDayOfWeek)
        return weeklyOverridesForLocale(workoutStore.effectiveWeeklyProgressOverrides, firstDayOfWeek)
            .asSequence()
            .filter { !it.weekStart.isAfter(canonicalWeekStart) }
            .maxByOrNull { it.weekStart }
    }

    fun setWeeklyProgressOverride(
        weekStart: LocalDate,
        includedWorkoutGlobalIds: kotlin.collections.Set<UUID>,
        firstDayOfWeek: DayOfWeek = DayOfWeek.MONDAY,
    ) {
        val canonicalWeekStart = getStartOfWeek(weekStart, firstDayOfWeek)
        val goals = WeeklyProgressResolver.goalsForWeek(workoutStore.weeklyProgressWorkouts(), canonicalWeekStart.plusDays(6))
        val existingOverrides = workoutStore.effectiveWeeklyProgressOverrides
        val cleanedOverrides = withoutWeeklyOverridesInWeek(existingOverrides, canonicalWeekStart, firstDayOfWeek)

        if (goals.isEmpty()) {
            if (cleanedOverrides != existingOverrides) {
                setWorkoutStoreState(
                    workoutStore.copy(profileWeeklyProgressOverrides = cleanedOverrides)
                )
            }
            return
        }

        val normalizedIncludedWorkoutGlobalIds = goals.filter { it.includedBy(includedWorkoutGlobalIds) }
            .flatMap { it.globalIds }
            .sortedBy { it.toString() }
        val previousSelection = weeklyOverridesForLocale(cleanedOverrides, firstDayOfWeek)
            .filter { !it.weekStart.isAfter(canonicalWeekStart) }
            .maxByOrNull { it.weekStart }
            ?.includedWorkoutGlobalIds?.toSet()
        val previousEffectiveIncludedWorkoutGlobalIds = goals.filter { it.includedBy(previousSelection) }
            .flatMapTo(mutableSetOf()) { it.globalIds }

        if (normalizedIncludedWorkoutGlobalIds.toSet() == previousEffectiveIncludedWorkoutGlobalIds) {
            if (cleanedOverrides != existingOverrides) {
                setWorkoutStoreState(
                    workoutStore.copy(profileWeeklyProgressOverrides = cleanedOverrides)
                )
            }
            return
        }

        val updatedOverrides = (cleanedOverrides + WeeklyProgressOverride(
            weekStart = canonicalWeekStart,
            includedWorkoutGlobalIds = normalizedIncludedWorkoutGlobalIds
        )).sortedBy { it.weekStart }

        if (updatedOverrides != existingOverrides) {
            setWorkoutStoreState(
                workoutStore.copy(profileWeeklyProgressOverrides = updatedOverrides)
            )
        }
    }

    fun clearWeeklyProgressOverride(weekStart: LocalDate, firstDayOfWeek: DayOfWeek = DayOfWeek.MONDAY) {
        val canonicalWeekStart = getStartOfWeek(weekStart, firstDayOfWeek)
        val updatedOverrides = withoutWeeklyOverridesInWeek(
            workoutStore.effectiveWeeklyProgressOverrides, canonicalWeekStart, firstDayOfWeek,
        )

        if (updatedOverrides.size == workoutStore.effectiveWeeklyProgressOverrides.size) {
            return
        }

        setWorkoutStoreState(
            workoutStore.copy(profileWeeklyProgressOverrides = updatedOverrides)
        )
    }
    
    /**
     * Retroactively fixes exercises that have non-existent equipment IDs assigned.
     * For WEIGHT exercises, sets equipmentId to GENERIC_ID if the equipment doesn't exist.
     * For other exercise types, sets equipmentId to null if the equipment doesn't exist.
     */
    private fun fixExercisesWithInvalidEquipmentIds(workoutStore: WorkoutStore): WorkoutStore {
        val validEquipmentIds = workoutStore.equipments.map { it.id }.toSet()
        val genericId = GENERIC_ID
        
        // Ensure GENERIC_ID is in the valid equipment list
        val allValidEquipmentIds = if (validEquipmentIds.contains(genericId)) {
            validEquipmentIds
        } else {
            validEquipmentIds + genericId
        }
        
        fun fixExerciseInComponents(components: List<WorkoutComponent>): List<WorkoutComponent> {
            return components.map { component ->
                when (component) {
                    is Exercise -> {
                        val needsFix = component.equipmentId != null && 
                                     !allValidEquipmentIds.contains(component.equipmentId)
                        if (needsFix) {
                            val fixedEquipmentId = when (component.exerciseType) {
                                ExerciseType.WEIGHT -> genericId
                                else -> null
                            }
                            component.copy(equipmentId = fixedEquipmentId)
                        } else {
                            component
                        }
                    }
                    is Superset -> {
                        val fixedExercises = component.exercises.map { exercise ->
                            val needsFix = exercise.equipmentId != null && 
                                         !allValidEquipmentIds.contains(exercise.equipmentId)
                            if (needsFix) {
                                val fixedEquipmentId = when (exercise.exerciseType) {
                                    ExerciseType.WEIGHT -> genericId
                                    else -> null
                                }
                                exercise.copy(equipmentId = fixedEquipmentId)
                            } else {
                                exercise
                            }
                        }
                        component.copy(exercises = fixedExercises)
                    }
                    else -> component
                }
            }
        }
        
        val fixedWorkouts = workoutStore.workouts.map { workout ->
            val fixedComponents = fixExerciseInComponents(workout.workoutComponents)
            workout.copy(workoutComponents = fixedComponents)
        }
        
        return workoutStore.copy(workouts = fixedWorkouts)
    }

    fun updateEquipments(newEquipments: List<WeightLoadedEquipment>) {
        equipments = newEquipments
        scheduleWorkoutSave(getApplication<Application>())
    }

    var accessoryEquipments: List<AccessoryEquipment>
        get() = workoutStore.accessoryEquipments
        private set(value) {
            setWorkoutStoreState(workoutStore.copy(accessoryEquipments = value))
        }

    fun updateAccessoryEquipments(newAccessories: List<AccessoryEquipment>) {
        accessoryEquipments = newAccessories
        scheduleWorkoutSave(getApplication<Application>())
    }

    fun updateWorkouts(newWorkouts: List<Workout>) {
        setWorkoutStoreState(workoutStore.copy(workouts = newWorkouts))
    }

    /**
     * Reorders workouts within a plan (or unassigned when planId is null).
     * Assigns order = index to each workout in newOrderedWorkouts.
     * Preserves all other workouts (including inactive/versioned entries) to avoid dropping history chains.
     */
    fun reorderWorkoutsInPlan(planId: UUID?, newOrderedWorkouts: List<Workout>) {
        if (newOrderedWorkouts.isEmpty()) {
            return
        }

        val orderByWorkoutId = newOrderedWorkouts
            .mapIndexed { index, workout -> workout.id to index }
            .toMap()

        val updatedWorkouts = workouts.map { workout ->
            val isTargetPlan = workout.workoutPlanId == planId
            val newOrder = orderByWorkoutId[workout.id]
            if (isTargetPlan && newOrder != null) {
                workout.copy(order = newOrder)
            } else {
                workout
            }
        }

        updateWorkouts(updatedWorkouts)
    }

    fun deleteWorkoutsById(workoutIdsToDelete: kotlin.collections.Set<UUID>) {
        deleteWorkouts(workoutIdsToDelete)
    }

    fun deleteWorkouts(workoutIdsToDelete: kotlin.collections.Set<UUID>) {
        if (workoutIdsToDelete.isEmpty()) {
            return
        }

        val globalIdsToDelete = workouts
            .filter { it.id in workoutIdsToDelete }
            .map { it.globalId }
            .toSet()

        // Keep the exact versions needed to interpret recorded sets, not launchable templates.
        val archivedGlobals = workouts.filter { it.globalId in globalIdsToDelete && it.recurringSessionId != null }
            .mapTo(mutableSetOf()) { it.globalId }
        val remainingWorkouts = workouts
            .mapNotNull { workout ->
                when (workout.globalId) {
                    in archivedGlobals -> workout.copy(isActive = false, enabled = false, workoutPlanId = null)
                    in globalIdsToDelete -> null
                    else -> workout
                }
            }
            .mapIndexed { index, workout -> workout.copy(order = index) }

        // An explicit delete is authoritative: remove the deleted IDs from every plan list now
        // so a later conservative repair cannot treat those stale references as membership.
        setWorkoutStoreState(
            workoutStore.copy(workouts = remainingWorkouts)
                .synchronizeWorkoutPlanMemberships()
        )
        val session = currentScreenData as? ScreenData.SessionPrescriptions
        if (session != null && remainingWorkouts.none { it.isActive && it.recurringSessionId == session.sessionId }) {
            // The session has no more templates to manage. Its recordings remain in Calendar.
            goBack()
        }
    }

    private fun applyWorkoutUpdate(
        currentWorkouts: List<Workout>,
        oldWorkout: Workout,
        updatedWorkout: Workout,
        hasHistory: Boolean
    ): List<Workout> {
        return if (hasHistory) {
            WorkoutManager.updateWorkout(currentWorkouts, oldWorkout, updatedWorkout)
        } else {
            WorkoutManager.updateWorkoutOld(currentWorkouts, oldWorkout, updatedWorkout)
        }
    }

    fun updateWorkoutVersioned(oldWorkout: Workout, updatedWorkout: Workout, hasHistory: Boolean) {
        workouts = applyWorkoutUpdate(workouts, oldWorkout, updatedWorkout, hasHistory)
    }

    suspend fun startRecurringSession(workoutId: UUID) {
        val currentWorkouts = workouts
        val workout = currentWorkouts.singleOrNull { it.id == workoutId }
            ?: error(getApplication<Application>().getString(R.string.loc_selected_workout_unavailable))
        val updatedWorkout = RecurringWorkoutAuthoring.startFamily(
            workout = workout,
            defaultLoadPolicy = LoadHistoryPolicy.LAST_WORKING_LOAD,
        )
        val hasHistory = withContext(Dispatchers.IO) {
            val dao = AppDatabase.getDatabase(getApplication()).workoutHistoryDao()
            WorkoutManager.workoutVersionIds(workout, currentWorkouts)
                .any { versionId -> dao.workoutHistoryExistsByWorkoutId(versionId) }
        }
        check(workouts == currentWorkouts) {
            getApplication<Application>().getString(R.string.loc_workout_list_changed)
        }
        val updatedWorkouts = if (hasHistory) {
            WorkoutManager.updateWorkout(currentWorkouts, workout, updatedWorkout)
        } else {
            WorkoutManager.updateWorkoutOld(currentWorkouts, workout, updatedWorkout)
        }
        val candidateStore = workoutStore.copy(workouts = updatedWorkouts)
        validateWorkoutStoreForRuntimeUse(candidateStore)
        updateWorkoutStore(candidateStore)
        scheduleWorkoutSave(getApplication())
    }

    fun updateWorkoutComponentVersioned(
        parentWorkout: Workout,
        oldWorkoutComponent: WorkoutComponent,
        updatedWorkoutComponent: WorkoutComponent,
        hasHistory: Boolean
    ) {
        val updatedComponents = WorkoutManager.updateWorkoutComponentsRecursively(
            parentWorkout.workoutComponents,
            oldWorkoutComponent,
            updatedWorkoutComponent
        )
        val updatedWorkout = parentWorkout.copy(workoutComponents = updatedComponents)
        updateWorkoutVersioned(parentWorkout, updatedWorkout, hasHistory)
    }

    fun addWorkoutComponentVersioned(
        workout: Workout,
        newWorkoutComponent: WorkoutComponent,
        hasHistory: Boolean
    ) {
        val updatedWorkout = workout.copy(workoutComponents = workout.workoutComponents + newWorkoutComponent)
        updateWorkoutVersioned(workout, updatedWorkout, hasHistory)
    }

    fun addSetToExerciseVersioned(
        workout: Workout,
        exercise: Exercise,
        newSet: Set,
        hasHistory: Boolean
    ) {
        val updatedComponents = WorkoutManager.addSetToExerciseRecursively(
            workout.workoutComponents,
            exercise,
            newSet
        )
        val updatedWorkout = workout.copy(workoutComponents = updatedComponents)
        updateWorkoutVersioned(workout, updatedWorkout, hasHistory)
    }

    fun updateSetInExerciseVersioned(
        workout: Workout,
        exercise: Exercise,
        oldSet: Set,
        updatedSet: Set,
        hasHistory: Boolean
    ) {
        val updatedComponents = WorkoutManager.updateSetInExerciseRecursively(
            workout.workoutComponents,
            exercise,
            oldSet,
            updatedSet
        )
        val updatedWorkout = workout.copy(workoutComponents = updatedComponents)
        updateWorkoutVersioned(workout, updatedWorkout, hasHistory)
    }

    fun moveComponentsVersioned(
        sourceWorkout: Workout,
        componentsToMove: List<WorkoutComponent>,
        targetWorkout: Workout,
        sourceHasHistory: Boolean,
        targetHasHistory: Boolean
    ) {
        val updatedWorkouts = WorkoutManager.moveWorkoutComponents(
            workouts,
            sourceWorkout,
            componentsToMove,
            targetWorkout
        )
        val updatedSourceWorkout = updatedWorkouts.firstOrNull { it.id == sourceWorkout.id } ?: return
        // Find target workout by globalId and isActive to handle versioned workouts correctly
        val updatedTargetWorkout = updatedWorkouts.firstOrNull { it.globalId == targetWorkout.globalId && it.isActive } ?: return

        var nextWorkouts = workouts
        nextWorkouts = applyWorkoutUpdate(nextWorkouts, sourceWorkout, updatedSourceWorkout, sourceHasHistory)
        nextWorkouts = applyWorkoutUpdate(nextWorkouts, targetWorkout, updatedTargetWorkout, targetHasHistory)
        workouts = nextWorkouts
    }

    fun addNewWorkout(newWorkout: Workout) {
        workouts = workouts + newWorkout.copy(order = workouts.size)
    }

    /**
     * Imports a WorkoutStore and merges it with the existing one.
     * 
     * @param importedWorkoutStore The WorkoutStore to import
     * @param conflictResolution How to handle ID conflicts (default: GENERATE_NEW_IDS)
     */
    fun importWorkoutStore(
        importedWorkoutStore: WorkoutStore,
        conflictResolution: ConflictResolution = ConflictResolution.SKIP_DUPLICATES
    ) {
        // Repair the incoming data before merging it into the current, already-authoritative
        // state. This backfills legacy plan-only membership for newly imported workouts while
        // ensuring an imported stale plan list cannot reattach a workout the user detached here.
        val repairedImportedStore =
            importedWorkoutStore.convertUnassignedPlansToUngroupedWorkouts(
                repairPlanOnlyMembership = true,
            )
        val merged = mergeWorkoutStore(workoutStore, repairedImportedStore, conflictResolution)
        validateWorkoutStoreForRuntimeUse(merged)
        updateWorkoutStore(merged)
    }

    // Workout Plan Helper Methods
    
    /**
     * Legacy sentinel name, kept only for display ordering of any stale in-memory entry.
     *
     * The name is reserved: [WorkoutStoreRepository.migrateWorkoutStore] and
     * [normalizeWorkoutStore] dissolve every persisted plan with this exact name into ungrouped
     * workouts, and the plan mutation methods below refuse to create or rename a plan to it.
     */
    fun isUnassignedPlan(plan: WorkoutPlan?): Boolean {
        return plan != null && isReservedWorkoutPlanName(plan.name)
    }
    
    fun getWorkoutPlanById(planId: UUID): WorkoutPlan? {
        return workoutStore.workoutPlans.find { it.id == planId }
    }
    
    fun getAllWorkoutPlans(): List<WorkoutPlan> {
        // Safety net: deduplicate by ID before sorting to prevent displaying duplicates
        return sortWorkoutPlansWithUnassignedLast(workoutStore.workoutPlans.distinctBy { it.id })
    }

    private fun sortWorkoutPlansWithUnassignedLast(plans: List<WorkoutPlan>): List<WorkoutPlan> {
        return plans.sortedWith(
            compareBy<WorkoutPlan>(
                { isUnassignedPlan(it) },
                { it.order }
            )
        )
    }

    fun getSelectableWorkoutPlans(currentPlanId: UUID?): List<WorkoutPlan> {
        return getAllWorkoutPlans()
            .filter { plan -> plan.id != currentPlanId }
    }
    
    fun getWorkoutsByPlan(planId: UUID?): List<Workout> {
        return if (planId == null) {
            // Orphaned plan IDs stay attached to their workouts, but they belong in the no-plan
            // bucket so they remain reachable instead of silently disappearing.
            val knownPlanIds = workoutStore.workoutPlans.mapTo(mutableSetOf()) { it.id }
            workouts.filter { workout ->
                workout.workoutPlanId == null || workout.workoutPlanId !in knownPlanIds
            }
        } else {
            workouts.filter { it.workoutPlanId == planId }
        }
    }
    
    /**
     * @return true when the rename was applied; false when the plan is missing or [newName] is
     * the reserved name.
     */
    fun updateWorkoutPlanName(planId: UUID, newName: String): Boolean {
        if (isReservedWorkoutPlanName(newName)) {
            Log.w(TAG, "Refusing to rename plan $planId to reserved name '$newName'")
            return false
        }
        if (workoutStore.workoutPlans.none { it.id == planId }) {
            return false
        }
        val updatedPlans = workoutStore.workoutPlans.map { plan ->
            if (plan.id == planId) {
                plan.copy(name = newName)
            } else {
                plan
            }
        }
        setWorkoutStoreState(workoutStore.copy(workoutPlans = updatedPlans))
        return true
    }

    fun moveWorkoutToPlan(workoutId: UUID, targetPlanId: UUID?): Boolean =
        moveWorkoutsToPlan(setOf(workoutId), targetPlanId)

    /**
     * Moves [workoutIds] to [targetPlanId], or detaches them when it is null.
     *
     * @return false when there is nothing to move or [targetPlanId] no longer exists. Callers must
     * not report success in that case because the workouts were left untouched.
     */
    fun moveWorkoutsToPlan(workoutIds: kotlin.collections.Set<UUID>, targetPlanId: UUID?): Boolean {
        if (workoutIds.isEmpty()) {
            return false
        }

        if (targetPlanId != null && getWorkoutPlanById(targetPlanId) == null) {
            return false
        }

        setWorkoutStoreState(workoutStore.withWorkoutsMovedToPlan(workoutIds, targetPlanId))
        return true
    }
    
    fun getEquipmentForPlan(planId: UUID): List<WeightLoadedEquipment> {
        val planWorkouts = getWorkoutsByPlan(planId)
        val equipmentIds = mutableSetOf<UUID>()
        
        planWorkouts.forEach { workout ->
            workout.workoutComponents.forEach { component ->
                when (component) {
                    is Exercise -> {
                        component.equipmentId?.let { equipmentIds.add(it) }
                        component.requiredAccessoryEquipmentIds?.forEach { supportId ->
                            if (workoutStore.equipments.any { it.id == supportId }) {
                                equipmentIds.add(supportId)
                            }
                        }
                    }
                    is Superset -> {
                        component.exercises.forEach { exercise ->
                            exercise.equipmentId?.let { equipmentIds.add(it) }
                            exercise.requiredAccessoryEquipmentIds?.forEach { supportId ->
                                if (workoutStore.equipments.any { it.id == supportId }) {
                                    equipmentIds.add(supportId)
                                }
                            }
                        }
                    }
                    is Rest -> { /* No equipment */ }
                }
            }
        }
        
        return workoutStore.equipments.filter { it.id in equipmentIds }
    }
    
    fun getAccessoriesForPlan(planId: UUID): List<AccessoryEquipment> {
        val planWorkouts = getWorkoutsByPlan(planId)
        val accessoryIds = mutableSetOf<UUID>()
        
        planWorkouts.forEach { workout ->
            workout.workoutComponents.forEach { component ->
                when (component) {
                    is Exercise -> {
                        component.requiredAccessoryEquipmentIds?.forEach { accessoryIds.add(it) }
                    }
                    is Superset -> {
                        component.exercises.forEach { exercise ->
                            exercise.requiredAccessoryEquipmentIds?.forEach { accessoryIds.add(it) }
                        }
                    }
                    is Rest -> { /* No accessories */ }
                }
            }
        }
        
        return workoutStore.accessoryEquipments.filter { it.id in accessoryIds }
    }
    
    /**
     * Adds [plan] unless its ID already exists or its name is the reserved "Unassigned" name.
     *
     * @return true when the plan was added.
     */
    fun addWorkoutPlan(plan: WorkoutPlan): Boolean {
        if (isReservedWorkoutPlanName(plan.name)) {
            Log.w(TAG, "Refusing to create plan ${plan.id} with reserved name '${plan.name}'")
            return false
        }
        // Check if plan with same ID already exists (idempotent behavior)
        if (workoutStore.workoutPlans.any { it.id == plan.id }) {
            // Plan already exists, skip adding to prevent duplicates
            return false
        }
        val updatedPlans = workoutStore.workoutPlans + plan
        setWorkoutStoreState(workoutStore.copy(workoutPlans = updatedPlans))
        return true
    }
    
    /**
     * Replaces the plan with the same ID.
     *
     * @return false when the plan is missing or [updatedPlan] uses the reserved "Unassigned" name.
     */
    fun updateWorkoutPlan(updatedPlan: WorkoutPlan): Boolean {
        if (isReservedWorkoutPlanName(updatedPlan.name)) {
            Log.w(TAG, "Refusing to rename plan ${updatedPlan.id} to reserved name '${updatedPlan.name}'")
            return false
        }
        if (workoutStore.workoutPlans.none { it.id == updatedPlan.id }) {
            return false
        }
        val updatedPlans = workoutStore.workoutPlans.map { plan ->
            if (plan.id == updatedPlan.id) {
                updatedPlan
            } else {
                plan
            }
        }
        setWorkoutStoreState(workoutStore.copy(workoutPlans = updatedPlans))
        return true
    }

    /**
     * Updates only the editable settings of the currently stored plan, so a dialog opened before a
     * concurrent membership change cannot overwrite that newer membership with a stale snapshot.
     *
     * @return false when the plan is missing or [newName] is the reserved name.
     */
    fun updateWorkoutPlanSettings(
        planId: UUID,
        newName: String,
        suggestNextPrescription: Boolean,
        goal: PlanGoal,
    ): Boolean {
        if (isReservedWorkoutPlanName(newName)) {
            Log.w(TAG, "Refusing to rename plan $planId to reserved name '$newName'")
            return false
        }
        val updatedStore = workoutStore.withWorkoutPlanSettings(
            planId = planId,
            name = newName,
            suggestNextPrescription = suggestNextPrescription,
            goal = goal,
        ) ?: return false
        setWorkoutStoreState(updatedStore)
        return true
    }

    fun deleteWorkoutPlan(planId: UUID) {
        if (getWorkoutPlanById(planId) == null) {
            return
        }
        setWorkoutStoreState(workoutStore.withWorkoutPlanDeleted(planId))
    }
    
    /**
     * Schedules a debounced save of the workout store.
     * If a save is already scheduled, it cancels the previous one and schedules a new one.
     *
     * @param context The application context
     * @param workoutStoreRepository The repository for saving workout store
     * @param db The app database
     */
    fun scheduleWorkoutSave(
        context: Context,
        workoutStoreRepository: WorkoutStoreRepository,
        db: AppDatabase
    ) {
        viewModelScope.launch {
            saveDebouncer.schedule {
                // Never persist empty store before initial load completed (prevents overwriting file when Activity/ViewModel recreated and load not yet applied)
                if (workoutStore.workouts.isEmpty() && !_isInitialDataLoaded.value) {
                    return@schedule
                }
                saveWorkoutStoreWithBackup(context, workoutStore, workoutStoreRepository, db)
                PhoneToWatchSyncCoordinator.onPhoneDataPersisted(context)
            }
        }
    }

    /**
     * Schedules a debounced save of the workout store using context-only version.
     * Use this in composables where you only have access to context.
     *
     * @param context The application context
     */
    fun scheduleWorkoutSave(context: Context) {
        viewModelScope.launch {
            saveDebouncer.schedule {
                // Never persist empty store before initial load completed (prevents overwriting file when Activity/ViewModel recreated and load not yet applied)
                if (workoutStore.workouts.isEmpty() && !_isInitialDataLoaded.value) {
                    return@schedule
                }
                saveWorkoutStoreWithBackupFromContext(context, workoutStore)
                PhoneToWatchSyncCoordinator.onPhoneDataPersisted(context)
            }
        }
    }

    /**
     * Immediately executes any pending debounced save operation.
     * Only saves if a save was actually scheduled via scheduleWorkoutSave().
     * If no save is pending, this is a no-op.
     *
     * @param context The application context
     * @param workoutStoreRepository The repository for saving workout store
     * @param db The app database
     */
    suspend fun flushWorkoutSave(
        context: Context,
        workoutStoreRepository: WorkoutStoreRepository,
        db: AppDatabase
    ) {
        // Only flush if there's a pending save - flush() is a no-op if no save is scheduled
        saveDebouncer.flush()
        // Persisting and syncing must move together: a settings save otherwise waits for the
        // coordinator's long debounce and can be lost if the process goes away first.
        PhoneToWatchSyncCoordinator.flushDebouncedSyncToWatch(context)
    }

    /**
     * Immediately executes any pending debounced save operation using context-only version.
     * Only saves if a save was actually scheduled via scheduleWorkoutSave().
     * If no save is pending, this is a no-op.
     *
     * @param context The application context
     */
    suspend fun flushWorkoutSave(context: Context) {
        // Only flush if there's a pending save - flush() is a no-op if no save is scheduled
        saveDebouncer.flush()
        PhoneToWatchSyncCoordinator.flushDebouncedSyncToWatch(context)
    }
}
