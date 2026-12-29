package com.gabstra.myworkoutassistant.insights

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class WorkoutInsightsPromptBuilderTest {

    @Test
    fun toolEnabledPrompt_pushes_further_investigation_before_final_synthesis() {
        val prompt = buildToolEnabledSystemPrompt(WORKOUT_INSIGHTS_TOOL_SYSTEM_PROMPT)
        val workflow = buildWorkoutSessionToolCallingPrompt(
            workoutLabel = "A Squat/Bench (Workout category: Workout)",
            sessionStatusSummary = "completed normally"
        )

        assertTrue(prompt.contains("Treat the first overview as scouting context, not final evidence"))
        assertTrue(prompt.contains("Investigate further whenever the current evidence is mixed, truncated, generic, or missing exercise-level detail"))
        assertTrue(prompt.contains("Do not write a workout-level risk from a generic overview alone"))
        assertFalse(prompt.contains("next-session guidance"))
        assertFalse(prompt.contains("next-step recommendation"))
        assertTrue(workflow.contains("Treat that overview as a first pass only"))
        assertTrue(workflow.contains("verify the clearest lagging or improving exercise with a narrower retrieval"))
        assertFalse(workflow.contains("next-session guidance"))
        assertFalse(workflow.contains("grounded next-session guidance"))
    }

}
