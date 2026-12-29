package com.gabstra.myworkoutassistant.insights

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class LiteRtLmContextTokensTest {

    @Test
    fun contextTokens_areCappedByTheModelAndTheAppTarget() {
        assertEquals(16_384, LiteRtLmModelHealth.contextTokensFor(32_768))
        assertEquals(4_096, LiteRtLmModelHealth.contextTokensFor(4_096))
        assertNull(LiteRtLmModelHealth.contextTokensFor(null))
        assertNull(LiteRtLmModelHealth.contextTokensFor(0))
    }
}
