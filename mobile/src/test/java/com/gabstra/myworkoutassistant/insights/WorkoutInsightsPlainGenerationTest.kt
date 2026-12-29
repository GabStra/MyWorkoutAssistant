package com.gabstra.myworkoutassistant.insights

import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class WorkoutInsightsPlainGenerationTest {

    @Test
    fun requestWithoutToolContext_sendsCallerPromptsUnchanged() = runBlocking {
        val sent = mutableListOf<WorkoutInsightsTransportRequest>()

        runWorkoutInsightsGeneration(
            request = WorkoutInsightsRequest(
                title = "watch",
                prompt = "Caller prompt",
                systemPrompt = "Caller system prompt",
            ),
            logTag = "test",
            transportLabel = "test",
            emitChunk = {},
            generateText = { error("Not used without a tool context") },
            streamText = { request, onChunk, _ ->
                sent += request
                onChunk("Reply")
            },
        )

        assertEquals("Caller prompt", sent.single().prompt)
        assertEquals("Caller system prompt", sent.single().systemPrompt)
        assertNull(sent.single().toolContext)
        assertNull(sent.single().maxOutputTokens)
    }
}
