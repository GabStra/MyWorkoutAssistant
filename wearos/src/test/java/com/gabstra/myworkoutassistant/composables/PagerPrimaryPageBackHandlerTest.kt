package com.gabstra.myworkoutassistant.composables

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PagerPrimaryPageBackHandlerTest {
    @Test
    fun `back leaves primary page handling untouched`() {
        assertFalse(
            shouldNavigatePagerBackToPrimary(
                currentPage = 2,
                primaryPageIndex = 2,
                pageCount = 5,
            )
        )
    }

    @Test
    fun `back from every non-primary page returns to the primary page`() {
        val pages = 0 until 5

        pages
            .filterNot { it == 2 }
            .forEach { currentPage ->
                assertTrue(
                    "page $currentPage must return to the primary page",
                    shouldNavigatePagerBackToPrimary(
                        currentPage = currentPage,
                        primaryPageIndex = 2,
                        pageCount = 5,
                    ),
                )
            }
    }

    @Test
    fun `an unavailable primary page never intercepts back`() {
        listOf(-1, 5).forEach { primaryPageIndex ->
            assertFalse(
                "primary index $primaryPageIndex is outside the pager",
                shouldNavigatePagerBackToPrimary(
                    currentPage = 0,
                    primaryPageIndex = primaryPageIndex,
                    pageCount = 5,
                ),
            )
        }

        assertFalse(
            shouldNavigatePagerBackToPrimary(
                currentPage = 0,
                primaryPageIndex = 0,
                pageCount = 0,
            )
        )
    }
}
