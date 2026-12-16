/* While this template provides a good starting point for using Wear Compose, you can always
 * take a look at https://github.com/android/wear-os-samples/tree/main/ComposeStarter and
 * https://github.com/android/wear-os-samples/tree/main/ComposeAdvanced to find the most up to date
 * changes to the libraries and their usages.
 */

package com.gabstra.myworkoutassistant

import androidx.compose.foundation.background
import androidx.compose.ui.input.pointer.pointerInput
import com.gabstra.myworkoutassistant.sync.WearVerification
import com.gabstra.myworkoutassistant.shared.datalayer.SyncVerification
import com.gabstra.myworkoutassistant.shared.datalayer.SyncFrameTrace
import com.gabstra.myworkoutassistant.composables.FullScreenLoadingIndicator
import android.Manifest
import android.app.AlarmManager
import android.app.KeyguardManager
import android.app.NotificationManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.util.Log
import android.view.KeyEvent
import androidx.core.content.edit
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.compose.ui.zIndex
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.navigation.NavHostController
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.navigation.SwipeDismissableNavHost
import androidx.wear.compose.navigation.composable
import androidx.wear.compose.navigation.rememberSwipeDismissableNavController
import com.gabstra.myworkoutassistant.composables.EdgeSwipeBackHandler
import com.gabstra.myworkoutassistant.composables.KeepOn
import com.gabstra.myworkoutassistant.composables.PermissionRequestDialog
import com.gabstra.myworkoutassistant.composables.CompletionRecoveryDialog
import com.gabstra.myworkoutassistant.composables.RecoveryDialog
import com.gabstra.myworkoutassistant.composables.WriteSettingsGrantPrompt
import com.gabstra.myworkoutassistant.composables.shouldPromptWriteSettingsGrant
import com.gabstra.myworkoutassistant.composables.WearSyncLoadingContent
import com.gabstra.myworkoutassistant.composables.missingWorkoutPermissions
import com.gabstra.myworkoutassistant.composables.workoutPermissionMessage
import com.gabstra.myworkoutassistant.composables.TutorialOverlay
import com.gabstra.myworkoutassistant.composables.TutorialStep
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.sync.SensorSessionSyncWorker
import com.gabstra.myworkoutassistant.sync.WearWorkoutLifecycleFlushSource
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.data.HapticsViewModelFactory
import com.gabstra.myworkoutassistant.data.PolarViewModel
import com.gabstra.myworkoutassistant.data.Screen
import com.gabstra.myworkoutassistant.data.SensorDataViewModel
import com.gabstra.myworkoutassistant.data.SensorDataViewModelFactory
import com.gabstra.myworkoutassistant.data.TutorialPreferences
import com.gabstra.myworkoutassistant.data.TutorialState
import com.gabstra.myworkoutassistant.data.WhoopHeartRateViewModel
import com.gabstra.myworkoutassistant.data.cancelSyncInProgressNotification
import com.gabstra.myworkoutassistant.services.DisplayRotationSuppression
import com.gabstra.myworkoutassistant.services.RunningTrackingService
import com.gabstra.myworkoutassistant.services.FreeformRecordingService
import com.gabstra.myworkoutassistant.data.cancelWorkoutInProgressNotification
import com.gabstra.myworkoutassistant.data.findActivity
import com.gabstra.myworkoutassistant.data.sendErrorLogsToMobile
import com.gabstra.myworkoutassistant.e2e.E2eRuntimePreferences
import com.gabstra.myworkoutassistant.notifications.FirstLaunchNotificationPermission
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.repository.SamsungSensorDataRepository
import com.gabstra.myworkoutassistant.repository.SensorDataRepository
import com.gabstra.myworkoutassistant.scheduling.WorkoutAlarmScheduler
import com.gabstra.myworkoutassistant.screens.LoadingScreen
import com.gabstra.myworkoutassistant.screens.FreeformRecordingScreen
import com.gabstra.myworkoutassistant.screens.WorkoutDetailScreen
import com.gabstra.myworkoutassistant.screens.LastSessionExercisesScreen
import com.gabstra.myworkoutassistant.screens.WorkoutExercisesScreen
import com.gabstra.myworkoutassistant.screens.WorkoutScreen
import com.gabstra.myworkoutassistant.screens.WorkoutSelectionScreen
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.HeartRateSource
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.sync.publishProfileBinding
import com.gabstra.myworkoutassistant.sync.requestProfileIndex
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workout.model.IncompleteWorkout
import com.gabstra.myworkoutassistant.shared.workout.recovery.RecoveryResumeOptions
import com.gabstra.myworkoutassistant.shared.workout.ui.WorkoutSessionPhase
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.viewmodels.HeartRateChangeViewModel
import com.google.android.gms.wearable.DataClient
import com.google.android.gms.wearable.Wearable
import com.google.android.gms.wearable.MessageClient
import com.gabstra.myworkoutassistant.shared.datalayer.DataLayerPaths
import com.google.android.horologist.annotations.ExperimentalHorologistApi
import com.google.android.horologist.data.WearDataLayerRegistry
import com.google.android.horologist.datalayer.watch.WearDataLayerAppHelper
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.UUID

class MainActivity : ComponentActivity() {
    private val alarmManager by lazy { getSystemService(ALARM_SERVICE) as AlarmManager }

    private val notificationManager by lazy { getSystemService(NOTIFICATION_SERVICE) as NotificationManager }

    private val notificationPermissionLauncher =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            // Fire-and-forget: the prompt is asked once per install and sync never depends on
            // its result, so there is nothing to do here beyond keeping the outcome visible.
            Log.d(
                "MainActivity",
                "First-launch POST_NOTIFICATIONS ${if (granted) "granted" else "denied"}",
            )
        }

    private val dataClient by lazy { Wearable.getDataClient(this) }

    private val workoutStoreRepository get() = WorkoutStoreRepository.forActiveProfile(this)

    private val appViewModel: AppViewModel by viewModels()

    private val hapticsViewModel: HapticsViewModel by viewModels {
        HapticsViewModelFactory(applicationContext)
    }

    private val heartRateChangeViewModel: HeartRateChangeViewModel by viewModels()

    private lateinit var myReceiver: BroadcastReceiver
    private lateinit var errorLogReceiver: BroadcastReceiver

    @OptIn(ExperimentalHorologistApi::class)
    private lateinit var appHelper: WearDataLayerAppHelper

    override fun onKeyDown(keyCode: Int, event: KeyEvent?): Boolean {
        if (keyCode == KeyEvent.KEYCODE_STEM_1 && event?.repeatCount == 0) {
            val workoutState = appViewModel.screenState.value
            val activeSet = workoutState.workoutState as? WorkoutState.Set
            val isTrackingRun = workoutState.sessionPhase == WorkoutSessionPhase.ACTIVE &&
                activeSet != null &&
                appViewModel.exercisesById[activeSet.exerciseId]?.exerciseType == ExerciseType.RUNNING &&
                RunningTrackingService.state.value.running
            if (isTrackingRun) {
                appViewModel.openRunningControlsDialog()
                return true
            }
        }
        return super.onKeyDown(keyCode, event)
    }

    // Foreground progress must not wait behind bulk DataItems on the service queue.
    // The same monotonic transaction gate handles service and foreground delivery.
    private val syncProgressListener = MessageClient.OnMessageReceivedListener { event ->
        DataLayerListenerService.receiveProgressAck(applicationContext, event)
    }

    override fun onStart() {
        super.onStart()
        // Rotation suppression is app-wide: any visible app screen holds the hold; the
        // launcher and other apps keep the user's normal auto-rotate behavior.
        DisplayRotationSuppression.acquire(this)
        Wearable.getMessageClient(this).addListener(
            syncProgressListener,
            android.net.Uri.parse("wear://*${DataLayerPaths.SYNC_PROGRESS_ACK_PREFIX}/"),
            MessageClient.FILTER_PREFIX,
        )
    }

    override fun onStop() {
        super.onStop()
        Wearable.getMessageClient(this).removeListener(syncProgressListener)
        DisplayRotationSuppression.release(this)
    }

    override fun onDestroy() {
        super.onDestroy()

        // Don't clear isWorkoutInProgress flag here - it's already cleared when the workout
        // actually ends (in WorkoutScreen and WorkoutCompleteScreen). Clearing it here would
        // cause issues when navigating between activities (e.g., WorkoutAlarmActivity launching
        // MainActivity with FLAG_ACTIVITY_CLEAR_TOP) while a workout is still active.

        if (!isWorkoutInProgress()) {
            cancelWorkoutInProgressNotification(this)
        }

        if (::myReceiver.isInitialized) {
            (myReceiver as? WearDataLayerReceiver)?.dispose()
            unregisterReceiver(myReceiver)
        }
        if (::errorLogReceiver.isInitialized) {
            unregisterReceiver(errorLogReceiver)
        }
    }

    override fun onResume() {
        super.onResume()

        // The athlete is now looking at the app: the background sync notification has no purpose.
        cancelSyncInProgressNotification(this)

        // A WRITE_SETTINGS grant may have landed while the settings screen covered us.
        DisplayRotationSuppression.refresh(this)

        val km = getSystemService(KEYGUARD_SERVICE) as KeyguardManager
        if (km.isKeyguardLocked) {
            km.requestDismissKeyguard(this, null) // callback optional
        }

        if (alarmManager.canScheduleExactAlarms()) {
            val scheduler = WorkoutAlarmScheduler(this)
            scheduler.rescheduleAllWorkouts()
        }
    }

    @OptIn(ExperimentalHorologistApi::class)
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        // Follow the profile selected on the phone. Only safe here, before any profile-scoped
        // state is loaded; see Profiles.applyRemoteIndexJson.
        Profiles.alignActiveProfileWithPhone(applicationContext)
        // Keep the phone's binding for this watch current (covers a switch made off-screen).
        // Waits for the phone's published index: binding before it arrives would claim this
        // watch's default profile, which on a fresh install is not the one the phone is showing.
        lifecycleScope.launch(Dispatchers.IO) {
            val remoteProfileId = Profiles.remoteActiveProfileId(applicationContext)
            if (remoteProfileId == null) {
                // Never been told which profiles exist (fresh install): ask before claiming one.
                android.util.Log.d("ProfileBind", "No remote profile known; requesting the index")
                requestProfileIndex(applicationContext)
                return@launch
            }
            // Nothing stored yet: follow the phone rather than claiming our own empty default.
            if (!Profiles.hasStoredData(
                    applicationContext,
                    Profiles.activeProfileId(applicationContext),
                )
            ) {
                Profiles.alignActiveProfileWithPhone(applicationContext)
            }
            val localProfileId = Profiles.activeProfileId(applicationContext)
            val hasData = Profiles.hasStoredData(applicationContext, localProfileId)
            if (!hasData || localProfileId != remoteProfileId) {
                publishProfileBinding(applicationContext, localProfileId)
            }
        }

        appViewModel.initApplicationContext(applicationContext)

        lifecycleScope.launch(Dispatchers.IO) {
            val prefs = getSharedPreferences("workout_state", MODE_PRIVATE)
            prefs.getBoolean("isWorkoutInProgress", false)
        }

        setShowWhenLocked(true)
        setTurnScreenOn(true)

        // Handle intent if app was launched from notification
        WearNotificationIntentHandler.handle(
            context = this,
            intent = intent,
            notificationManager = notificationManager,
            workoutStoreRepository = workoutStoreRepository,
            appViewModel = appViewModel
        )
        handleFreeformRecordingIntent(intent)

        appViewModel.initDataClient(dataClient)
        val wearDataLayerRegistry = WearDataLayerRegistry.fromContext(this, lifecycleScope)
        appHelper = WearDataLayerAppHelper(this, wearDataLayerRegistry, lifecycleScope)

        // Add lifecycle observer to flush pending syncs on pause/stop
        lifecycle.addObserver(object : LifecycleEventObserver {
            override fun onStateChanged(source: LifecycleOwner, event: Lifecycle.Event) {
                when (event) {
                    Lifecycle.Event.ON_PAUSE -> {
                        lifecycleScope.launch {
                            appViewModel.flushWorkoutSync(WearWorkoutLifecycleFlushSource.Pause)
                        }
                    }
                    Lifecycle.Event.ON_STOP -> {
                        lifecycleScope.launch {
                            appViewModel.flushWorkoutSync(WearWorkoutLifecycleFlushSource.Stop)
                        }
                    }
                    else -> {}
                }
            }
        })

        setContent {
            WearApp(
                dataClient,
                appViewModel,
                hapticsViewModel,
                heartRateChangeViewModel,
                appHelper,
                alarmManager,
                workoutStoreRepository
            ) { navController ->
                if (::myReceiver.isInitialized) return@WearApp
                myReceiver = WearDataLayerReceiver(
                    navController = navController,
                    appViewModel = appViewModel,
                    workoutStoreRepository = workoutStoreRepository,
                    activity = this
                )
                val filter = IntentFilter(DataLayerListenerService.INTENT_ID)
                registerReceiver(myReceiver, filter, RECEIVER_NOT_EXPORTED)

                errorLogReceiver = WearErrorLogSyncReceiver(
                    appContext = applicationContext,
                    toastContext = this,
                    dataClient = dataClient
                )
                val errorLogFilter = IntentFilter(MyApplication.ERROR_LOGGED_ACTION)
                registerReceiver(errorLogReceiver, errorLogFilter, RECEIVER_NOT_EXPORTED)
            }
        }

        maybeRequestNotificationPermissionOnFirstLaunch()
    }

    /**
     * Background phone-sync notifications are dropped silently unless POST_NOTIFICATIONS is
     * granted (runtime permission since Android 13; Wear minSdk 34 is always above it), so ask
     * once at first launch. The ask is persisted whether the user allows or denies: a denial is
     * never re-prompted and never blocks the app, the workout flow or syncs.
     */
    private fun maybeRequestNotificationPermissionOnFirstLaunch() {
        if (!FirstLaunchNotificationPermission.shouldPrompt(
                granted = FirstLaunchNotificationPermission.isGranted(this),
                hasPromptedBefore = FirstLaunchNotificationPermission.hasPromptedBefore(this),
            )
        ) {
            return
        }
        FirstLaunchNotificationPermission.markPrompted(this)
        notificationPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent) // Update the old intent
        WearNotificationIntentHandler.handle(
            context = this,
            intent = intent,
            notificationManager = notificationManager,
            workoutStoreRepository = workoutStoreRepository,
            appViewModel = appViewModel
        )
        handleFreeformRecordingIntent(intent)
    }

    private fun handleFreeformRecordingIntent(intent: Intent?) {
        if (FreeformRecordingService.isOpenRecordingIntent(intent)) {
            appViewModel.requestOpenFreeformRecording()
        }
    }

    private fun isWorkoutInProgress(): Boolean {
        val prefs = getSharedPreferences("workout_state", MODE_PRIVATE)
        return prefs.getBoolean("isWorkoutInProgress", false)
    }
}

@OptIn(ExperimentalHorologistApi::class)
@Composable
fun WearApp(
    dataClient: DataClient,
    appViewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
    heartRateChangeViewModel: HeartRateChangeViewModel,
    appHelper: WearDataLayerAppHelper,
    alarmManager: AlarmManager,
    workoutStoreRepository: WorkoutStoreRepository,
    onNavControllerAvailable: (NavHostController) -> Unit
) {
    MyWorkoutAssistantTheme {
        val localContext = LocalContext.current
        val resources = LocalResources.current
        val navController = rememberSwipeDismissableNavController()
        val scope = rememberCoroutineScope()
        val navBackStackEntry by navController.currentBackStackEntryAsState()
        val currentRoute = navBackStackEntry?.destination?.route
        val isFreeformRecording = currentRoute == Screen.FreeformRecording.route
        val userSwipeEnabled = currentRoute != null &&
            currentRoute != Screen.Workout.route &&
            currentRoute != Screen.Loading.route &&
            // FreeformRecording owns an exit confirmation BackHandler. The nav host's swipe
            // dismissal pops the destination directly and would bypass it.
            !isFreeformRecording
        val enableManualSwipe =
            currentRoute != null &&
                currentRoute != Screen.Workout.route &&
                currentRoute != Screen.Loading.route &&
                !isFreeformRecording &&
                Build.VERSION.SDK_INT > Build.VERSION_CODES.VANILLA_ICE_CREAM
        val activity = localContext.findActivity()
        val sessionRehydrateRejectedEvent by appViewModel.sessionRehydrateRejectedEvent.collectAsState()
        var handledSessionRehydrateRejectedEvent by remember { mutableStateOf(0L) }
        LaunchedEffect(sessionRehydrateRejectedEvent) {
            if (sessionRehydrateRejectedEvent <= handledSessionRehydrateRejectedEvent) return@LaunchedEffect
            handledSessionRehydrateRejectedEvent = sessionRehydrateRejectedEvent
            if (navController.currentBackStackEntry?.destination?.route != Screen.Workout.route) {
                return@LaunchedEffect
            }
            val rejectedWorkoutId = appViewModel.selectedWorkoutId.value
            val rejectedWorkoutExists = rejectedWorkoutId != null &&
                appViewModel.workouts.value.any { it.id == rejectedWorkoutId }
            navController.navigate(
                if (rejectedWorkoutExists) Screen.WorkoutDetail.route else Screen.WorkoutSelection.route
            ) {
                popUpTo(0) { inclusive = true }
            }
        }
        LaunchedEffect(currentRoute, userSwipeEnabled) {
            Log.d(
                "MainActivity",
                "SwipeDismissableNavHost userSwipeEnabled=$userSwipeEnabled route=$currentRoute"
            )
        }

        LaunchedEffect(localContext, appViewModel) {
            appViewModel.initExerciseHistoryDao(localContext)
            appViewModel.initRestHistoryDao(localContext)
            appViewModel.initWorkoutHistoryDao(localContext)
            appViewModel.initWorkoutScheduleDao(localContext)
            appViewModel.initWorkoutRecordDao(localContext)
            appViewModel.initExerciseInfoDao(localContext)
            appViewModel.initExerciseSessionProgressionDao(localContext)
        }

        var initialized by remember { mutableStateOf(false) }
        val completionRecoveryPending by appViewModel.completionRecoveryPending.collectAsState()
        val completionRecoveryNeedsExplicitApply by appViewModel.completionRecoveryNeedsExplicitApply.collectAsState()
        var confirmKeepCompletion by remember { mutableStateOf(false) }

        if (completionRecoveryPending.isNotEmpty()) {
            CompletionRecoveryDialog(
                confirmKeep = confirmKeepCompletion,
                explicitApply = completionRecoveryNeedsExplicitApply,
                onRetry = { appViewModel.resolveCompletionRecovery(localContext, false) },
                onApplyRecorded = { appViewModel.applyCompletionRecovery(localContext) },
                onKeep = { confirmKeepCompletion = false; appViewModel.resolveCompletionRecovery(localContext, true) },
                onBack = { confirmKeepCompletion = !confirmKeepCompletion },
            )
        }

        var startDestination by remember { mutableStateOf<String?>(null) }
        var tutorialState by remember { mutableStateOf(TutorialState()) }

        var showWorkoutSelectionTutorial by remember { mutableStateOf(false) }
        var showWorkoutHeartRateTutorial by remember { mutableStateOf(false) }
        var showSetScreenTutorial by remember { mutableStateOf(false) }
        var showRestScreenTutorial by remember { mutableStateOf(false) }

        LaunchedEffect(Unit) {
            try {
                val recoveryProfile = Profiles.activeProfileId(localContext)
                val (workoutStore, recoveryPending, needsExplicitApply) = withContext(Dispatchers.IO) {
                    val service = com.gabstra.myworkoutassistant.shared.workout.persistence.CompletionRecoveryService.forDatabase(com.gabstra.myworkoutassistant.shared.AppDatabase.getDatabase(localContext, recoveryProfile), workoutStoreRepository)
                    val pending = service.recoverPending()
                    Triple(workoutStoreRepository.getWorkoutStore(), pending, service.hasAmbiguousLegacyPending())
                }

                appViewModel.updateWorkoutStore(workoutStore)
                appViewModel.setCompletionRecoveryPending(recoveryProfile, recoveryPending, needsExplicitApply)

            } catch (exception: Exception) {
                Log.e("MainActivity", "Failed to load workout repository", exception)
                Toast.makeText(
                    localContext,
                    resources.getString(R.string.wear_load_workouts_failed),
                    Toast.LENGTH_SHORT
                ).show()
            }

            try {

                tutorialState = TutorialPreferences.load(localContext)

                startDestination = Screen.WorkoutSelection.route

                showWorkoutSelectionTutorial = !tutorialState.hasSeenWorkoutSelectionTutorial
                showWorkoutHeartRateTutorial = !tutorialState.hasSeenWorkoutHeartRateTutorial
                showSetScreenTutorial = !tutorialState.hasSeenSetScreenTutorial
                showRestScreenTutorial = !tutorialState.hasSeenRestScreenTutorial
                //showCoachmarks = !tutorialState.hasSeenCoachmarkTutorial

                if (!tutorialState.hasSeenCoachmarkTutorial) {
                    tutorialState = TutorialPreferences.update(localContext, tutorialState) {
                        it.copy(hasSeenCoachmarkTutorial = true)
                    }
                }

                appViewModel.initWorkoutStoreRepository(workoutStoreRepository)

                // Completion can change the workout template. Resolve it before looking up resume.
                appViewModel.completionRecoveryPending.first { it.isEmpty() }

                try {
                    val recoveredFreeformStartedAt =
                        appViewModel.recoverInterruptedFreeformRecording()
                    if (recoveredFreeformStartedAt != null) {
                        FreeformRecordingService.reportRecoveredSession(recoveredFreeformStartedAt)
                        Log.w(
                            "MainActivity",
                            "Recovered an interrupted freeform recording and queued its sync"
                        )
                    }
                } catch (exception: Exception) {
                    Log.e("MainActivity", "Error recovering freeform recording", exception)
                }

                try {
                    appViewModel.maybeShowRecoveryPromptOnLaunch()
                } catch (exception: Exception) {
                    ensureActive()
                    Log.e("MainActivity", "Error checking workout recovery state", exception)
                }
                initialized = true
                onNavControllerAvailable(navController)
            } catch (exception: Exception) {
                ensureActive()
                Log.e("MainActivity", "Error initializing workout store repository", exception)
                // Must set both or LoadingScreen shows forever (!initialized || startDestination == null).
                startDestination = Screen.WorkoutSelection.route
                initialized = true
                try {
                    onNavControllerAvailable(navController)
                } catch (e: Exception) {
                    Log.e("MainActivity", "Error registering receivers after init failure", e)
                }
            }
        }

        val showRecoveryPrompt by appViewModel.showRecoveryPrompt
        val openFreeformRecordingRequest by appViewModel.openFreeformRecordingRequest.collectAsState()
        LaunchedEffect(openFreeformRecordingRequest, initialized, startDestination, showRecoveryPrompt) {
            if (showRecoveryPrompt || !openFreeformRecordingRequest || !initialized || startDestination == null) {
                return@LaunchedEffect
            }
            appViewModel.consumeOpenFreeformRecordingRequest()
            navController.navigate(Screen.FreeformRecording.route) {
                launchSingleTop = true
            }
        }

        val executeStartWorkout = appViewModel.executeStartWorkout.value
        LaunchedEffect(executeStartWorkout, initialized, showRecoveryPrompt) {
            if (!initialized || showRecoveryPrompt || executeStartWorkout == null) return@LaunchedEffect

            try {
                // Check if a workout is already in progress
                val prefs =
                    localContext.getSharedPreferences("workout_state", Context.MODE_PRIVATE)
                val isWorkoutInProgress = prefs.getBoolean("isWorkoutInProgress", false)

                val workoutStore = workoutStoreRepository.getWorkoutStore()
                val workout =
                    workoutStore.workouts.find { it.globalId == executeStartWorkout }

                if (workout == null) {
                    Log.e(
                        "MainActivity",
                        "Workout not found for id: $executeStartWorkout"
                    )
                    return@LaunchedEffect
                }

                appViewModel.setSelectedWorkoutId(workout.id)

                if (isWorkoutInProgress) {
                    // A workout is already active, navigate to WorkoutScreen instead
                    startDestination = Screen.Workout.route
                    navController.navigate(Screen.Workout.route) {
                        popUpTo(0) { inclusive = true }
                    }
                    appViewModel.consumeStartWorkout()
                } else {
                    startDestination = Screen.WorkoutDetail.route
                }
            } catch (exception: Exception) {
                Log.e("MainActivity", "Error executing start workout", exception)
            }
        }

        val hrViewModel: SensorDataViewModel = viewModel(
            factory = SensorDataViewModelFactory(
                sensorDataRepository = SensorDataRepository(localContext),
                samsungSensorDataRepository = SamsungSensorDataRepository(localContext)
            )
        )
        hrViewModel.initApplicationContext(localContext)

        val polarViewModel: PolarViewModel = viewModel()
        val whoopHeartRateViewModel: WhoopHeartRateViewModel = viewModel()

        val nodes by appHelper.connectedAndInstalledNodes.collectAsState(initial = emptyList())

        LaunchedEffect(nodes) {
            try {
                val phoneNode = nodes.firstOrNull()
                appViewModel.phoneNode = phoneNode
                appViewModel.onPhoneConnectionChanged(phoneNode != null)
            } catch (exception: Exception) {
                Log.e("MainActivity", "Error handling nodes update", exception)
            }
        }

        // Sync unsynced workout histories at start when initialized and phone connected (additive)
        LaunchedEffect(initialized, nodes) {
            if (initialized && nodes.firstOrNull() != null) {
                if (E2eRuntimePreferences.isStartupUnsyncedHistorySyncDisabled(localContext)) {
                    Log.d("MainActivity", "Skipping startup unsynced history sync for E2E")
                } else {
                    appViewModel.sendUnsyncedHistories(localContext)
                    // Startup resend for captured sensor sessions (failure-tolerant, WorkManager-backed).
                    SensorSessionSyncWorker.enqueue(localContext)
                }
            }
        }

        // Sync error logs when app opens and phone is connected
        LaunchedEffect(nodes) {
            val phoneNode = nodes.firstOrNull() ?: return@LaunchedEffect

            launch(Dispatchers.IO) {
                try {
                    val errorLogs =
                        (localContext.applicationContext as? MyApplication)?.getErrorLogs()
                            ?: emptyList()
                    if (errorLogs.isNotEmpty()) {
                        val success = sendErrorLogsToMobile(localContext, dataClient, errorLogs)
                        if (success) {
                            withContext(Dispatchers.Main) {
                                Toast.makeText(
                                    localContext,
                                    resources.getString(R.string.wear_error_logs_sent, errorLogs.size),
                                    Toast.LENGTH_SHORT
                                ).show()
                            }
                        } else {
                            Log.e("MainActivity", "Failed to sync error logs to mobile")
                        }
                    }
                } catch (exception: Exception) {
                    Log.e("MainActivity", "Error syncing error logs", exception)
                }
            }
        }

        if (!initialized || startDestination == null) {
            // The startup loader sits outside the nav host, so it needs its own KeepOn to keep
            // the screen on for the whole load (the sync Loading route gets the same inside).
            KeepOn(appViewModel = appViewModel) {
                LoadingScreen(appViewModel)
            }
        } else {
            val enableDimming by appViewModel.enableDimming
            KeepOn(
                appViewModel = appViewModel,
                // Screen-on/wake-lock handling runs for every interactive session screen.
                // All workout execution screens (preparing/set/rest/timer/complete) live under
                // Screen.Workout, so this keeps the screen on for the whole workout, and
                // freeform uses the identical wake mechanism: its keep-screen-on toggle only
                // suspends dimming, it never falls back to the system display timeout. The
                // sync loader is interactive too: one phone sync can cover several profiles
                // and must keep its progress/status visible without a display timeout.
                keepInteractive = currentRoute == Screen.Workout.route ||
                    currentRoute == Screen.FreeformRecording.route ||
                    currentRoute == Screen.Loading.route,
                enableDimming = enableDimming && currentRoute != Screen.Loading.route
            ) {
                EdgeSwipeBackHandler(
                    enabled = enableManualSwipe,
                    onSwipe = {
                        val swipeRoute = navController.currentBackStackEntry?.destination?.route
                        if (swipeRoute == Screen.FreeformRecording.route) {
                            // Route back through the activity dispatcher so the screen's
                            // BackHandler shows its exit confirmation instead of popping here.
                            (activity as? ComponentActivity)
                                ?.onBackPressedDispatcher
                                ?.onBackPressed()
                        } else if (swipeRoute == Screen.WorkoutSelection.route) {
                            activity?.finish()
                        } else {
                            navController.popBackStack()
                        }
                    }
                ) {
                    Box(modifier = Modifier.fillMaxSize()) {
                        SwipeDismissableNavHost(
                            modifier = Modifier.fillMaxSize(),
                            navController = navController,
                            startDestination = startDestination!!,
                            userSwipeEnabled = userSwipeEnabled
                        ) {
                            composable(Screen.WorkoutSelection.route) {
                                Box(modifier = Modifier.fillMaxSize()) {
                                    WorkoutSelectionScreen(
                                        alarmManager,
                                        dataClient,
                                        navController,
                                        appViewModel,
                                        hapticsViewModel,
                                        appHelper,
                                    )
                                    TutorialOverlay(
                                        modifier = Modifier
                                            .fillMaxSize()
                                            .zIndex(1f),
                                        visible = showWorkoutSelectionTutorial && !showRecoveryPrompt,
                                        steps = listOf(
                                            TutorialStep(
                                                stringResource(R.string.wear_tutorial_choose_workout_title),
                                                stringResource(R.string.wear_tutorial_choose_workout_desc),
                                            ),
                                            TutorialStep(
                                                stringResource(R.string.wear_tutorial_watch_sync_title),
                                                stringResource(R.string.wear_tutorial_watch_sync_desc),
                                            )
                                        ),
                                        onDismiss = {
                                            showWorkoutSelectionTutorial = false
                                            tutorialState = TutorialPreferences.update(
                                                localContext,
                                                tutorialState
                                            ) {
                                                it.copy(hasSeenWorkoutSelectionTutorial = true)
                                            }
                                        },
                                        hapticsViewModel = hapticsViewModel,
                                        onVisibilityChange = { isVisible ->
                                            if (isVisible) {
                                                appViewModel.setDimming(false)
                                            } else {
                                                appViewModel.reEvaluateDimmingForCurrentState()
                                            }
                                        }
                                    )
                                }
                            }
                            composable(Screen.WorkoutDetail.route) {
                                WorkoutDetailScreen(
                                    navController,
                                    appViewModel,
                                    hapticsViewModel,
                                    hrViewModel
                                )
                            }
                            composable(Screen.WorkoutExercises.route) {
                                WorkoutExercisesScreen(
                                    navController = navController,
                                    sourceViewModel = appViewModel,
                                    hapticsViewModel = hapticsViewModel,
                                )
                            }
                            composable(Screen.LastSessionExercises.route) {
                                LastSessionExercisesScreen(
                                    navController = navController,
                                    sourceViewModel = appViewModel,
                                    hapticsViewModel = hapticsViewModel,
                                )
                            }
                            composable(Screen.Workout.route) {
                                WorkoutScreen(
                                    navController,
                                    appViewModel,
                                    hapticsViewModel,
                                    heartRateChangeViewModel,
                                    hrViewModel,
                                    polarViewModel,
                                    whoopHeartRateViewModel,
                                    showHeartRateTutorial = showWorkoutHeartRateTutorial,
                                    onDismissHeartRateTutorial = {
                                        showWorkoutHeartRateTutorial = false
                                        tutorialState =
                                            TutorialPreferences.update(
                                                localContext,
                                                tutorialState
                                            ) {
                                                it.copy(hasSeenWorkoutHeartRateTutorial = true)
                                            }
                                    },
                                    showSetScreenTutorial = showSetScreenTutorial,
                                    onDismissSetScreenTutorial = {
                                        showSetScreenTutorial = false
                                        tutorialState =
                                            TutorialPreferences.update(
                                                localContext,
                                                tutorialState
                                            ) {
                                                it.copy(hasSeenSetScreenTutorial = true)
                                            }
                                    },
                                    showRestScreenTutorial = showRestScreenTutorial,
                                    onDismissRestScreenTutorial = {
                                        showRestScreenTutorial = false
                                        tutorialState =
                                            TutorialPreferences.update(
                                                localContext,
                                                tutorialState
                                            ) {
                                                it.copy(hasSeenRestScreenTutorial = true)
                                            }
                                    },
                                )
                            }
                            composable(Screen.FreeformRecording.route) {
                                FreeformRecordingScreen(
                                    navController = navController,
                                    viewModel = appViewModel,
                                    hapticsViewModel = hapticsViewModel,
                                    heartRateChangeViewModel = heartRateChangeViewModel,
                                )
                            }
                            composable(Screen.Loading.route) {
                                val progress by appViewModel.backupProgress
                                val syncPhase by appViewModel.backupSyncPhase
                                val syncProfileName by appViewModel.backupSyncProfileName
                                WearSyncLoadingContent(
                                    syncPhase = syncPhase,
                                    progress = progress,
                                    profileName = syncProfileName,
                                )
                            }
                        }
                        val verification by WearVerification.display.collectAsState()
                        verification?.let { display ->
                            val done = display.status == SyncVerification.UNCHANGED
                            SyncFrameTrace.Observe(
                                if (done) com.gabstra.myworkoutassistant.shared.datalayer.SyncPhase.COMPLETED
                                else com.gabstra.myworkoutassistant.shared.datalayer.SyncPhase.CONNECTING,
                                null, display.status,
                            )
                            FullScreenLoadingIndicator(
                                modifier = Modifier.background(androidx.compose.ui.graphics.Color.Black)
                                    .pointerInput(Unit) {
                                        awaitPointerEventScope {
                                            while (true) awaitPointerEvent().changes.forEach { it.consume() }
                                        }
                                    },
                                text = androidx.compose.ui.res.stringResource(display.status.label),
                                completed = done,
                                animateText = false,
                            )
                        }
                    }
                }
            }

            val recoveryWorkout by appViewModel.recoveryWorkout
            val recoveryPromptUiState by appViewModel.recoveryPromptUiState
            val showRecoveredNotice by appViewModel.showRecoveredWorkoutNotice

            // Defer optional setup to a normal launch, never on top of recovery or its permissions.
            var showWriteSettingsGrantPrompt by remember {
                mutableStateOf(
                    !showRecoveryPrompt && executeStartWorkout == null && !openFreeformRecordingRequest &&
                        !E2eRuntimePreferences.isStartupGrantPromptDisabled(localContext) &&
                        shouldPromptWriteSettingsGrant(localContext)
                )
            }
            if (showWriteSettingsGrantPrompt && currentRoute == Screen.WorkoutSelection.route) {
                WriteSettingsGrantPrompt(
                    onDismiss = { showWriteSettingsGrantPrompt = false }
                )
            }

            var showRecoveryPermissionRationale by remember { mutableStateOf(false) }
            var recoveryPermissionsToRequest by remember { mutableStateOf(emptyList<String>()) }
            var pendingRecoveryResume by remember {
                mutableStateOf<Pair<IncompleteWorkout, RecoveryResumeOptions>?>(null)
            }
            val resumeRecoveredWorkout = {
                appViewModel.consumeStartWorkout()
                val workoutId = appViewModel.selectedWorkoutId.value
                if (workoutId != null) {
                    val prefs = localContext.getSharedPreferences(
                        "workout_state",
                        Context.MODE_PRIVATE
                    )
                    prefs.edit {
                        putBoolean("isWorkoutInProgress", true)
                    }
                    // Navigate before hydration: resumeWorkoutFromRecord does heavy IO first; showing
                    // WorkoutScreen immediately avoids a dead air gap after the recovery dialog closes.
                    navController.navigate(Screen.Workout.route) {
                        popUpTo(0) { inclusive = true }
                    }
                    appViewModel.resumeWorkoutFromRecord(
                        onEnd = {},
                        onRejected = {
                            // The workout template is no longer executable. Leave the persisted
                            // recovery checkpoint intact and return to a screen that explains
                            // the blocker instead of showing a stale session.
                            appViewModel.clearWorkoutInProgressFlag()
                            val rejectedWorkoutId = appViewModel.selectedWorkoutId.value
                            val rejectedWorkoutExists = rejectedWorkoutId != null &&
                                appViewModel.workouts.value.any { it.id == rejectedWorkoutId }
                            navController.navigate(
                                if (rejectedWorkoutExists) Screen.WorkoutDetail.route
                                else Screen.WorkoutSelection.route
                            ) {
                                popUpTo(0) { inclusive = true }
                            }
                        },
                    )
                }
            }

            val permissionLauncherResume =
                androidx.activity.compose.rememberLauncherForActivityResult(
                    androidx.activity.result.contract.ActivityResultContracts.RequestMultiplePermissions()
                ) {
                    pendingRecoveryResume?.let { (incompleteWorkout, recoveryOptions) ->
                        appViewModel.setPendingRecoveryResumeOptions(recoveryOptions)
                        appViewModel.prepareResumeWorkout(incompleteWorkout)
                        resumeRecoveredWorkout()
                    }
                    pendingRecoveryResume = null
                    recoveryPermissionsToRequest = emptyList()
                }

            fun requestRecoveryResume(
                incompleteWorkout: IncompleteWorkout,
                recoveryOptions: RecoveryResumeOptions,
            ) {
                val heartRateSource = appViewModel.workoutStore.workouts
                    .firstOrNull { it.id == incompleteWorkout.workoutId }
                    ?.heartRateSource ?: HeartRateSource.WATCH_SENSOR
                val missingPermissions = missingWorkoutPermissions(
                    localContext,
                    heartRateSource,
                    appViewModel.useSamsungHeartRate.value
                )
                if (missingPermissions.isEmpty()) {
                    appViewModel.hideRecoveryPrompt()
                    appViewModel.setPendingRecoveryResumeOptions(recoveryOptions)
                    appViewModel.prepareResumeWorkout(incompleteWorkout)
                    resumeRecoveredWorkout()
                } else {
                    pendingRecoveryResume = incompleteWorkout to recoveryOptions
                    recoveryPermissionsToRequest = missingPermissions
                    showRecoveryPermissionRationale = true
                }
            }

            LaunchedEffect(showRecoveredNotice) {
                if (!showRecoveredNotice) return@LaunchedEffect
                //Toast.makeText(localContext, "Recovered your workout.", Toast.LENGTH_SHORT).show()
                appViewModel.consumeRecoveredWorkoutNotice()
            }

            LaunchedEffect(showRecoveryPrompt, recoveryWorkout) {
                if (showRecoveryPrompt && recoveryWorkout != null) {
                    appViewModel.setDimming(false)
                    appViewModel.lightScreenUp()
                } else {
                    appViewModel.reEvaluateDimmingForCurrentState()
                }
            }

            RecoveryDialog(
                show = showRecoveryPrompt && !showRecoveryPermissionRationale,
                workout = recoveryWorkout,
                uiState = recoveryPromptUiState,
                onDismiss = {
                    hapticsViewModel.doGentleVibration()
                    appViewModel.dismissRecoveryPrompt()
                },
                onResume = { incompleteWorkout, recoveryOptions ->
                    hapticsViewModel.doGentleVibration()
                    requestRecoveryResume(incompleteWorkout, recoveryOptions)
                },
                onDiscard = { incompleteWorkout ->
                    hapticsViewModel.doGentleVibration()
                    scope.launch {
                        val discardJob =
                            appViewModel.discardIncompleteWorkout(incompleteWorkout)
                        discardJob.join()
                        if (discardJob.isCancelled) {
                            Log.w(
                                "MainActivity",
                                "Recovery discard failed; keeping the recovery prompt available"
                            )
                            return@launch
                        }
                    }
                }
            )

            if (showRecoveryPermissionRationale) {
                PermissionRequestDialog(
                    title = stringResource(R.string.wear_workout_permissions),
                    message = workoutPermissionMessage(recoveryPermissionsToRequest),
                    onContinue = {
                        if (pendingRecoveryResume == null) return@PermissionRequestDialog
                        appViewModel.hideRecoveryPrompt()
                        showRecoveryPermissionRationale = false
                        permissionLauncherResume.launch(recoveryPermissionsToRequest.toTypedArray())
                    },
                    onDismiss = {
                        showRecoveryPermissionRationale = false
                        recoveryPermissionsToRequest = emptyList()
                        pendingRecoveryResume = null
                    },
                )
            }
        }
    }
}
