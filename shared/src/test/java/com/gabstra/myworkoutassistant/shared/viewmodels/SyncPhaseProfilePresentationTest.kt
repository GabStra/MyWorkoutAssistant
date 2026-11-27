package com.gabstra.myworkoutassistant.shared.viewmodels

import com.gabstra.myworkoutassistant.shared.coroutines.TestDispatcherProvider
import com.gabstra.myworkoutassistant.shared.datalayer.SyncPhase
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/**
 * The sync loader renders the stage and the owning profile name as one state pair. Because the
 * stage is published asynchronously (staged minimum hold and debug gate), both values must change
 * together at publication time, not when the phase is requested.
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [30])
@OptIn(ExperimentalCoroutinesApi::class)
class SyncPhaseProfilePresentationTest {

    private val testDispatcher = StandardTestDispatcher()

    @Before
    fun setUp() {
        Dispatchers.setMain(testDispatcher)
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    @Test
    fun `stage and profile name publish together for every step`() = runTest(testDispatcher) {
        val viewModel = WorkoutViewModel(TestDispatcherProvider(testDispatcher))

        viewModel.setBackupSyncPhase(SyncPhase.TRANSFERRING, "Alice")
        advanceUntilIdle()
        assertEquals(SyncPhase.TRANSFERRING, viewModel.backupSyncPhase.value)
        assertEquals("Alice", viewModel.backupSyncProfileName.value)

        viewModel.setBackupSyncPhase(SyncPhase.PROCESSING, "Alice")
        advanceUntilIdle()
        assertEquals(SyncPhase.PROCESSING, viewModel.backupSyncPhase.value)
        assertEquals("Alice", viewModel.backupSyncProfileName.value)

        // Regression: the completion step must keep the profile of the transaction it completes.
        viewModel.setBackupSyncPhase(SyncPhase.COMPLETED, "Alice")
        advanceUntilIdle()
        assertEquals(SyncPhase.COMPLETED, viewModel.backupSyncPhase.value)
        assertEquals("Alice", viewModel.backupSyncProfileName.value)
    }

    @Test
    fun `next profile replaces the label only when its own stage is published`() =
        runTest(testDispatcher) {
            val viewModel = WorkoutViewModel(TestDispatcherProvider(testDispatcher))

            viewModel.setBackupSyncPhase(SyncPhase.TRANSFERRING, "Alice")
            advanceUntilIdle()

            viewModel.setBackupSyncPhase(SyncPhase.CONNECTING, "Bob")
            advanceUntilIdle()
            assertEquals(SyncPhase.CONNECTING, viewModel.backupSyncPhase.value)
            assertEquals("Bob", viewModel.backupSyncProfileName.value)

            // A legacy (name-less) transaction must not inherit Bob's label.
            viewModel.setBackupSyncPhase(SyncPhase.PROCESSING, null)
            advanceUntilIdle()
            assertEquals(SyncPhase.PROCESSING, viewModel.backupSyncPhase.value)
            assertEquals(null, viewModel.backupSyncProfileName.value)
        }
}
