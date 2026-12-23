package com.gabstra.myworkoutassistant.composables

import android.app.Application
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performSemanticsAction
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.HapticsHelper
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], application = Application::class)
class HeartRateSourceRevealTest {

    @get:Rule
    val compose = createComposeRule()

    @Test
    fun `long press names the source for two seconds then restores the value`() {
        val context = RuntimeEnvironment.getApplication()
        val viewModel = AppViewModel()
        val haptics = HapticsViewModel(context, HapticsHelper(context))
        compose.mainClock.autoAdvance = false
        compose.setContent {
            MyWorkoutAssistantTheme {
                HeartRateCircularChart(
                    appViewModel = viewModel,
                    hapticsViewModel = haptics,
                    hr = 132,
                    age = 30,
                    lowerBoundMaxHRPercent = null,
                    upperBoundMaxHRPercent = null,
                    sourceLabelOverride = "Samsung Health",
                    onCycleSource = {},
                )
            }
        }
        compose.mainClock.advanceTimeBy(100)
        compose.onNodeWithText("132").assertExists()

        compose.onNode(SemanticsMatcher.keyIsDefined(SemanticsActions.OnLongClick))
            .performSemanticsAction(SemanticsActions.OnLongClick)
        compose.mainClock.advanceTimeBy(500)
        compose.onNodeWithText("Samsung Health").assertExists()

        compose.mainClock.advanceTimeBy(2_000)
        compose.onNodeWithText("Samsung Health").assertDoesNotExist()
        compose.onNodeWithText("132").assertExists()
    }
}
