package com.gabstra.myworkoutassistant

import android.app.Activity
import android.content.Intent
import androidx.navigation.NavHostController
import androidx.navigation.createGraph
import androidx.wear.compose.navigation.WearNavigator
import androidx.wear.compose.navigation.composable
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.Screen
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.datalayer.SyncPhase
import io.mockk.every
import io.mockk.clearMocks
import io.mockk.mockk
import io.mockk.verify
import org.junit.Assert.assertEquals
import org.junit.Assert.assertSame
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(manifest = Config.NONE, sdk = [35], application = android.app.Application::class)
class WearDataLayerReceiverNavigationTest {
    @Test
    fun connectingNegotiationSurvivesStartWithoutCapabilityAndEnablesAckOnlyProgress() {
        val context = RuntimeEnvironment.getApplication()
        val appViewModel = mockk<AppViewModel>(relaxed = true)
        val navController = NavHostController(context).apply {
            navigatorProvider.addNavigator(WearNavigator())
            graph = createGraph(startDestination = Screen.WorkoutSelection.route) {
                composable(Screen.WorkoutSelection.route) {}
                composable(Screen.Loading.route) {}
            }
        }
        val receiver = WearDataLayerReceiver(
            navController = navController,
            appViewModel = appViewModel,
            workoutStoreRepository = mockk<WorkoutStoreRepository>(),
            activity = mockk<Activity>(),
        )

        receiver.onReceive(
            context,
            Intent().apply {
                putExtra(DataLayerListenerService.TRANSACTION_ID, "profile-1")
                putExtra(DataLayerListenerService.APP_BACKUP_PROGRESS_UPDATE, "0.0")
                putExtra(DataLayerListenerService.APP_BACKUP_PHASE_UPDATE, SyncPhase.CONNECTING.name)
                putExtra(DataLayerListenerService.APP_BACKUP_ACKNOWLEDGED_PROGRESS, true)
            },
        )
        receiver.onReceive(
            context,
            Intent().apply {
                putExtra(DataLayerListenerService.TRANSACTION_ID, "profile-1")
                putExtra(DataLayerListenerService.APP_BACKUP_START_JSON, "{}")
                putExtra(DataLayerListenerService.APP_BACKUP_START_ACCEPTED, true)
            },
        )

        clearMocks(appViewModel, answers = false, recordedCalls = true)
        receiver.onReceive(
            context,
            Intent().apply {
                putExtra(DataLayerListenerService.TRANSACTION_ID, "profile-1")
                putExtra(DataLayerListenerService.APP_BACKUP_PROGRESS_UPDATE, "0.4")
                putExtra(DataLayerListenerService.APP_BACKUP_PHASE_UPDATE, SyncPhase.TRANSFERRING.name)
                putExtra(DataLayerListenerService.APP_BACKUP_ACKNOWLEDGED_PROGRESS, true)
                putExtra(DataLayerListenerService.APP_BACKUP_LOCAL_RECEIPT, true)
            },
        )
        verify(exactly = 0) { appViewModel.setBackupProgress(any()) }

        receiver.onReceive(
            context,
            Intent().apply {
                putExtra(DataLayerListenerService.TRANSACTION_ID, "profile-1")
                putExtra(DataLayerListenerService.APP_BACKUP_PROGRESS_UPDATE, "0.4")
                putExtra(DataLayerListenerService.APP_BACKUP_PHASE_UPDATE, SyncPhase.TRANSFERRING.name)
                putExtra(DataLayerListenerService.APP_BACKUP_ACKNOWLEDGED_PROGRESS, true)
            },
        )
        verify { appViewModel.setBackupProgress(0.4f) }
    }

    @Test
    fun connectingAndTransferEventsKeepTheSameLoadingEntry() {
        val context = RuntimeEnvironment.getApplication()
        val navController = NavHostController(context).apply {
            navigatorProvider.addNavigator(WearNavigator())
            graph = createGraph(startDestination = Screen.WorkoutSelection.route) {
                composable(Screen.WorkoutSelection.route) {}
                composable(Screen.Loading.route) {}
            }
        }
        val receiver = WearDataLayerReceiver(
            navController = navController,
            appViewModel = mockk<AppViewModel>(relaxed = true),
            workoutStoreRepository = mockk<WorkoutStoreRepository>(),
            activity = mockk<Activity>(),
        )
        val connecting = Intent().apply {
            putExtra(DataLayerListenerService.APP_BACKUP_PROGRESS_UPDATE, "0.0")
            putExtra(DataLayerListenerService.APP_BACKUP_PHASE_UPDATE, SyncPhase.CONNECTING.name)
        }
        val transferStart = Intent().apply {
            putExtra(DataLayerListenerService.APP_BACKUP_START_JSON, "{}")
            putExtra(DataLayerListenerService.APP_BACKUP_START_ACCEPTED, true)
        }

        receiver.onReceive(context, connecting)
        val loadingEntry = navController.currentBackStackEntry
        assertEquals(Screen.Loading.route, loadingEntry?.destination?.route)
        receiver.onReceive(context, connecting)
        assertSame(loadingEntry, navController.currentBackStackEntry)

        receiver.onReceive(context, transferStart)
        receiver.onReceive(context, transferStart)
        assertSame(loadingEntry, navController.currentBackStackEntry)
    }

    @Test
    fun followUpProfileKeepsTheSameLoadingEntryAndSession() {
        val context = RuntimeEnvironment.getApplication()
        val navController = NavHostController(context).apply {
            navigatorProvider.addNavigator(WearNavigator())
            graph = createGraph(startDestination = Screen.WorkoutSelection.route) {
                composable(Screen.WorkoutSelection.route) {}
                composable(Screen.Loading.route) {}
            }
        }
        val receiver = WearDataLayerReceiver(
            navController = navController,
            appViewModel = mockk<AppViewModel>(relaxed = true),
            workoutStoreRepository = mockk<WorkoutStoreRepository>(),
            activity = mockk<Activity>(),
        )

        receiver.onReceive(
            context,
            Intent().apply {
                putExtra(DataLayerListenerService.APP_BACKUP_PROGRESS_UPDATE, "0.0")
                putExtra(DataLayerListenerService.APP_BACKUP_PHASE_UPDATE, SyncPhase.CONNECTING.name)
                putExtra(DataLayerListenerService.TRANSACTION_ID, "profile-1")
                putExtra(DataLayerListenerService.APP_BACKUP_MORE_COMING, true)
            },
        )
        val loadingEntry = navController.currentBackStackEntry
        assertEquals(Screen.Loading.route, loadingEntry?.destination?.route)

        receiver.onReceive(
            context,
            Intent().apply {
                putExtra(DataLayerListenerService.APP_BACKUP_START_JSON, "{}")
                putExtra(DataLayerListenerService.APP_BACKUP_START_ACCEPTED, true)
                putExtra(DataLayerListenerService.TRANSACTION_ID, "profile-1")
                putExtra(DataLayerListenerService.APP_BACKUP_MORE_COMING, true)
            },
        )
        receiver.onReceive(
            context,
            Intent().apply {
                putExtra(DataLayerListenerService.APP_BACKUP_PROGRESS_UPDATE, "0.5")
                putExtra(
                    DataLayerListenerService.APP_BACKUP_PHASE_UPDATE,
                    SyncPhase.TRANSFERRING.name
                )
                putExtra(DataLayerListenerService.TRANSACTION_ID, "profile-1")
            },
        )
        receiver.onReceive(
            context,
            Intent().apply {
                putExtra(DataLayerListenerService.APP_BACKUP_END_JSON, "{}")
                putExtra(DataLayerListenerService.APP_BACKUP_MORE_COMING, true)
                putExtra(DataLayerListenerService.TRANSACTION_ID, "profile-1")
            },
        )

        // The next profile is a new transaction but must not create a second loading entry.
        receiver.onReceive(
            context,
            Intent().apply {
                putExtra(DataLayerListenerService.APP_BACKUP_PROGRESS_UPDATE, "0.0")
                putExtra(DataLayerListenerService.APP_BACKUP_PHASE_UPDATE, SyncPhase.CONNECTING.name)
                putExtra(DataLayerListenerService.TRANSACTION_ID, "profile-2")
                putExtra(DataLayerListenerService.APP_BACKUP_MORE_COMING, false)
            },
        )
        receiver.onReceive(
            context,
            Intent().apply {
                putExtra(DataLayerListenerService.APP_BACKUP_START_JSON, "{}")
                putExtra(DataLayerListenerService.APP_BACKUP_START_ACCEPTED, true)
                putExtra(DataLayerListenerService.TRANSACTION_ID, "profile-2")
                putExtra(DataLayerListenerService.APP_BACKUP_MORE_COMING, false)
            },
        )

        assertSame(loadingEntry, navController.currentBackStackEntry)
        assertEquals(Screen.Loading.route, navController.currentBackStackEntry?.destination?.route)
    }

    @Test
    fun lateProgressFromPreviousProfileDoesNotHijackCurrentProfile() {
        val context = RuntimeEnvironment.getApplication()
        val navController = NavHostController(context).apply {
            navigatorProvider.addNavigator(WearNavigator())
            graph = createGraph(startDestination = Screen.WorkoutSelection.route) {
                composable(Screen.WorkoutSelection.route) {}
                composable(Screen.Loading.route) {}
            }
        }
        val appViewModel = mockk<AppViewModel>(relaxed = true)
        val progressValues = mutableListOf<Float>()
        every { appViewModel.setBackupProgress(any()) } answers {
            progressValues += firstArg<Float>()
        }
        val receiver = WearDataLayerReceiver(
            navController = navController,
            appViewModel = appViewModel,
            workoutStoreRepository = mockk<WorkoutStoreRepository>(),
            activity = mockk<Activity>(),
        )

        receiver.onReceive(
            context,
            Intent().apply {
                putExtra(DataLayerListenerService.APP_BACKUP_PROGRESS_UPDATE, "0.0")
                putExtra(DataLayerListenerService.APP_BACKUP_PHASE_UPDATE, SyncPhase.CONNECTING.name)
                putExtra(DataLayerListenerService.TRANSACTION_ID, "profile-1")
                putExtra(DataLayerListenerService.APP_BACKUP_MORE_COMING, true)
            },
        )
        receiver.onReceive(
            context,
            Intent().apply {
                putExtra(DataLayerListenerService.APP_BACKUP_PROGRESS_UPDATE, "1.0")
                putExtra(DataLayerListenerService.APP_BACKUP_PHASE_UPDATE, SyncPhase.TRANSFERRING.name)
                putExtra(DataLayerListenerService.TRANSACTION_ID, "profile-1")
            },
        )
        receiver.onReceive(
            context,
            Intent().apply {
                putExtra(DataLayerListenerService.APP_BACKUP_END_JSON, "{}")
                putExtra(DataLayerListenerService.APP_BACKUP_MORE_COMING, true)
                putExtra(DataLayerListenerService.TRANSACTION_ID, "profile-1")
            },
        )
        receiver.onReceive(
            context,
            Intent().apply {
                putExtra(DataLayerListenerService.APP_BACKUP_PROGRESS_UPDATE, "0.0")
                putExtra(DataLayerListenerService.APP_BACKUP_PHASE_UPDATE, SyncPhase.CONNECTING.name)
                putExtra(DataLayerListenerService.TRANSACTION_ID, "profile-2")
            },
        )

        // The aggregate wire value is 50%, but each profile owns its displayed 0..100%.
        assertEquals(0f, progressValues.last(), 0.0001f)
        val beforeReplay = progressValues.toList()
        // Replayed transfer tick for the previous profile must not complete profile-2's segment.
        receiver.onReceive(
            context,
            Intent().apply {
                putExtra(DataLayerListenerService.APP_BACKUP_PROGRESS_UPDATE, "1.0")
                putExtra(DataLayerListenerService.APP_BACKUP_PHASE_UPDATE, SyncPhase.TRANSFERRING.name)
                putExtra(DataLayerListenerService.TRANSACTION_ID, "profile-1")
            },
        )

        assertEquals(beforeReplay, progressValues)

        // A start containing the only packet must publish the received fraction directly.
        receiver.onReceive(
            context,
            Intent().apply {
                putExtra(DataLayerListenerService.TRANSACTION_ID, "profile-2")
                putExtra(DataLayerListenerService.APP_BACKUP_START_JSON, "{}")
                putExtra(DataLayerListenerService.APP_BACKUP_START_ACCEPTED, true)
                putExtra(DataLayerListenerService.APP_BACKUP_START_FRACTION, 1f)
            },
        )
        assertEquals(listOf(1f), progressValues.drop(beforeReplay.size))
    }
}
