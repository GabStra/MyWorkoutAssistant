package com.gabstra.myworkoutassistant.preview

import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.foundation.rememberScrollState
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.insights.LiteRtLmBackendPreference
import com.gabstra.myworkoutassistant.insights.RemoteOpenAiConfig
import com.gabstra.myworkoutassistant.insights.WorkoutInsightsMode
import com.gabstra.myworkoutassistant.screens.SettingsScreen
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme

@Preview(name = "Settings English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Settings Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun SettingsScreenFixturePreview() { SettingsFixture(0) }

@Preview(name = "Settings middle English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Settings middle Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun SettingsScreenMiddleFixturePreview() { SettingsFixture(2400) }

@Preview(name = "Settings lower English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Settings lower Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun SettingsScreenLowerFixturePreview() { SettingsFixture(4800) }

@Preview(name = "Settings later English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Settings later Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun SettingsScreenLaterFixturePreview() { SettingsFixture(7200) }

@Preview(name = "Settings last section English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Settings last section Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun SettingsScreenLastFixturePreview() { SettingsFixture(9600) }

@Preview(name = "Settings bottom English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Settings bottom Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun SettingsScreenBottomFixturePreview() { SettingsFixture(20000) }

@Preview(name = "AI local English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "AI local Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun SettingsAiLocalFixturePreview() { SettingsFixture(9600, WorkoutInsightsMode.LOCAL) }

@Preview(name = "AI remote English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "AI remote Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun SettingsAiRemoteFixturePreview() { SettingsFixture(9600, WorkoutInsightsMode.REMOTE) }

@Preview(name = "AI local bottom English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "AI local bottom Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun SettingsAiLocalBottomFixturePreview() { SettingsFixture(20000, WorkoutInsightsMode.LOCAL) }

@Preview(name = "AI remote bottom English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "AI remote bottom Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun SettingsAiRemoteBottomFixturePreview() { SettingsFixture(20000, WorkoutInsightsMode.REMOTE) }

@Composable
private fun SettingsFixture(scroll: Int, mode: WorkoutInsightsMode? = null) {
    val client = remember { previewHealthConnectClient() }
    MyWorkoutAssistantTheme {
        SettingsScreen(
            onSave = {}, onCancel = {},
            workoutStore = WorkoutStore(birthDateYear = 1990, weightKg = 75.0, progressionPercentageAmount = 2.5, restingHeartRate = 60),
            healthConnectClient = client,
            mobileLlmEnabled = mode != null,
            workoutInsightsMode = mode ?: WorkoutInsightsMode.LOCAL,
            liteRtModelPath = null, liteRtModelName = null,
            liteRtBackendPreference = LiteRtLmBackendPreference.CPU,
            remoteInsightsConfig = RemoteOpenAiConfig(), workoutInsightsCustomInstructions = "",
            onImportLiteRtModel = {}, onSaveInsightsSettings = { _, _, _, _, _ -> },
            onClearLiteRtModel = {}, scrollState = rememberScrollState(scroll),
        )
    }
}
