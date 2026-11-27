package com.gabstra.myworkoutassistant.composables

import org.junit.Assert.assertEquals
import org.junit.Test

class RunningSetFinalCompletionPersistenceTest {

    @Test
    fun finalSetCompletesWithoutAnIntermediatePush() {
        val calls = mutableListOf<String>()

        persistAndCompleteRunningSet(
            isFinalSet = true,
            recordResultAndStoreSet = { calls += "recordAndStore" },
            pushIntermediateThen = { calls += "intermediatePush" },
            onComplete = { calls += "complete" },
        )

        // The final session is completed by the parent handler's isDone push, which joins the
        // scheduled set store. Waiting on an extra non-final push here only delays the user.
        assertEquals(listOf("recordAndStore", "complete"), calls)
    }

    @Test
    fun nonFinalSetWaitsForTheIntermediatePushToPersistBeforeCompleting() {
        val calls = mutableListOf<String>()
        var persistCallback: (() -> Unit)? = null

        persistAndCompleteRunningSet(
            isFinalSet = false,
            recordResultAndStoreSet = { calls += "recordAndStore" },
            pushIntermediateThen = { onPersisted ->
                calls += "intermediatePush"
                persistCallback = onPersisted
            },
            onComplete = { calls += "complete" },
        )

        // The intermediate push still owns advancing to the next state.
        assertEquals(listOf("recordAndStore", "intermediatePush"), calls)
        persistCallback?.invoke()
        assertEquals(listOf("recordAndStore", "intermediatePush", "complete"), calls)
    }
}