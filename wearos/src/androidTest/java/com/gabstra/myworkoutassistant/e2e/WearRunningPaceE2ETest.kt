package com.gabstra.myworkoutassistant.e2e

import androidx.activity.ComponentActivity
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalInspectionMode
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.RunningSetScreenPreview
import com.gabstra.myworkoutassistant.composables.RunningSetScreenPreviewState
import com.gabstra.myworkoutassistant.composables.buildRunningSetPreviewFixture
import com.gabstra.myworkoutassistant.services.RunningTrackingState
import com.gabstra.myworkoutassistant.shared.running.RunningEnvironment
import com.gabstra.myworkoutassistant.shared.running.RunningTargetType
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class WearRunningPaceE2ETest {
    @get:Rule val composeRule = createAndroidComposeRule<ComponentActivity>()

    @Test
    fun compactRoundWatchShowsGoalTargetAndMeasuredPaceAndHandlesLostGps() {
        val tracker = mutableStateOf(RunningTrackingState(
            running = true,
            elapsedTimeMillis = 150_000,
            distanceMeters = 500.0,
            locationAvailable = true,
        ))
        composeRule.setContent {
            val fixture = remember {
                buildRunningSetPreviewFixture(
                    RunningEnvironment.OUTDOOR, RunningTargetType.DISTANCE, 5_000.0, 330.0,
                )
            }
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                Box(Modifier.size(198.dp).clip(CircleShape).testTag("round-running-surface")) {
                    // Stable km display and no live sensors or haptics.
                    CompositionLocalProvider(LocalInspectionMode provides true) {
                        RunningSetScreenPreview(fixture, RunningSetScreenPreviewState(tracker.value))
                    }
                }
            }
        }
        val surface = composeRule.onNodeWithTag("round-running-surface").fetchSemanticsNode().boundsInRoot
        val target = composeRule.activity.getString(R.string.run_target_pace, "05:30", "km")
        for (text in listOf(target, "05:00/km", "%.2f".format(5.0) + "\u202fkm")) {
            val node = composeRule.onNodeWithText(text, useUnmergedTree = true).assertIsDisplayed()
            val bounds = node.fetchSemanticsNode().boundsInRoot
            for (point in listOf(bounds.topLeft, bounds.topRight, bounds.bottomLeft, bounds.bottomRight)) {
                assertTrue("$text exceeds the round watch surface", (point - surface.center).getDistance() <= surface.width / 2)
            }
        }
        composeRule.runOnIdle { tracker.value = tracker.value.copy(locationAvailable = false) }
        composeRule.onNodeWithText("—:—", useUnmergedTree = true).assertIsDisplayed()
        composeRule.onNodeWithText("05:30/km", substring = true, useUnmergedTree = true).assertIsDisplayed()
    }
}
