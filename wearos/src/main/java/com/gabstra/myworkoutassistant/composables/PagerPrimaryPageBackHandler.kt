package com.gabstra.myworkoutassistant.composables

import androidx.activity.compose.BackHandler
import androidx.compose.runtime.Composable
import androidx.wear.compose.foundation.pager.PagerState
import kotlinx.coroutines.launch

/**
 * Back from any non-primary workout pager page returns to that pager's set/detail page.
 *
 * On the primary page this handler stays disabled so the workout-level back handling keeps
 * owning the existing confirmation dialogs. Navigation only scrolls the pager; it must never
 * advance or mutate the workout state.
 */
@Composable
internal fun PagerPrimaryPageBackHandler(
    pagerState: PagerState,
    primaryPageIndex: Int,
) {
    val scope = rememberWearCoroutineScope()
    BackHandler(
        enabled = shouldNavigatePagerBackToPrimary(
            currentPage = pagerState.currentPage,
            primaryPageIndex = primaryPageIndex,
            pageCount = pagerState.pageCount,
        )
    ) {
        scope.launch {
            pagerState.scrollToPage(primaryPageIndex)
        }
    }
}

internal fun shouldNavigatePagerBackToPrimary(
    currentPage: Int,
    primaryPageIndex: Int,
    pageCount: Int,
): Boolean = pageCount > 0 &&
    primaryPageIndex in 0 until pageCount &&
    currentPage != primaryPageIndex
