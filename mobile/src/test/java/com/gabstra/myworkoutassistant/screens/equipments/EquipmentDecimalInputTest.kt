package com.gabstra.myworkoutassistant.screens.equipments

import androidx.compose.material3.Text
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertTextContains
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.Modifier
import com.gabstra.myworkoutassistant.shared.equipments.parseNewEquipmentWeight
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35])
class EquipmentDecimalInputTest {
    @get:Rule val composeRule = createComposeRule()

    @Test fun commaDecimalIsAcceptedAndParsed() {
        var value by mutableStateOf("")
        composeRule.setContent {
            EquipmentWeightInput(value, { value = it }, "Weight", Modifier.testTag("weight"))
            Text(parseNewEquipmentWeight(value)?.toString() ?: "invalid", Modifier.testTag("parsed"))
        }
        composeRule.onNodeWithTag("weight").performTextInput("1,25")
        composeRule.onNodeWithTag("weight").assertTextContains("1.25")
        composeRule.onNodeWithTag("parsed").assertTextContains("1.25")
    }
}
