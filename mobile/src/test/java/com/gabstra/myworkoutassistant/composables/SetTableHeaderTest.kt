package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.layout.Column
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35])
class SetTableHeaderTest {
    @get:Rule val compose = createComposeRule()

    @Test
    @Config(qualifiers = "it")
    fun italianHeadersFollowTheValuesInEveryPresentation() {
        val strength = SetTableRowUiModel.Data("1", "25 kg", "8")
        val timer = SetTableRowUiModel.Data("2", "00:25", primaryLabel = "DURATION")
        val loaded = SetTableRowUiModel.Data("3", "12 kg", "00:40", "LOAD", "DURATION")
        val rows = mutableStateOf(listOf<SetTableRowUiModel>(strength))
        val presentation = mutableStateOf(SetTablePresentation.COMPACT)
        compose.setContent {
            MyWorkoutAssistantTheme {
                Column { SetTable(rows = rows.value, presentation = presentation.value) }
            }
        }

        fun assertAligned(header: String, value: String) {
            fun center(text: String) = compose.onNodeWithText(text, useUnmergedTree = true)
                .fetchSemanticsNode().boundsInRoot.center.x
            assertEquals(header, center(value), center(header), 2f)
        }

        for (mode in SetTablePresentation.entries) {
            presentation.value = mode
            rows.value = listOf(strength)
            assertAligned("SERIE", "1")
            assertAligned("PESO (KG)", "25")
            assertAligned("RIP.", "8")
            rows.value = listOf(timer)
            assertAligned("TEMPO (HH:MM:SS)", "00:25")
            compose.onNodeWithText("RIP.").assertDoesNotExist()
            rows.value = listOf(loaded)
            assertAligned("PESO (KG)", "12")
            assertAligned("TEMPO (HH:MM:SS)", "00:40")
            rows.value = listOf(strength, timer)
            assertAligned("RISULTATO", "00:25")
            assertAligned("DETTAGLIO", "8")
        }
    }

    @Test
    @Config(qualifiers = "en")
    fun restAndDistanceAreNotLabeledAsReps() {
        val rows = mutableStateOf(listOf<SetTableRowUiModel>(SetTableRowUiModel.Rest("REST 00:30")))
        compose.setContent {
            MyWorkoutAssistantTheme { SetTable(rows.value, presentation = SetTablePresentation.WORKOUT) }
        }
        compose.onNodeWithText("TIME").assertExists()
        compose.onNodeWithText("SET").assertDoesNotExist()
        rows.value = listOf(SetTableRowUiModel.Data("1", "25 kg", "40", "LOAD", "DISTANCE"))
        compose.onNodeWithText("WEIGHT (KG)").assertExists()
        compose.onNodeWithText("DISTANCE (M)").assertExists()
        compose.onNodeWithText("REPS").assertDoesNotExist()
    }
}
