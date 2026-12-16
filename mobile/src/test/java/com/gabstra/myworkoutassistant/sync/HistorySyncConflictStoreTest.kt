package com.gabstra.myworkoutassistant.sync

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import java.util.UUID

@RunWith(RobolectricTestRunner::class)
class HistorySyncConflictStoreTest {
    @Test fun `flags are durable profile scoped and cleared only for matching session`() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val first = UUID.randomUUID()
        val second = UUID.randomUUID()
        HistorySyncConflictStore.mark(context, "one", first)
        HistorySyncConflictStore.mark(context, "one", second)
        HistorySyncConflictStore.mark(context, "two", first)
        assertEquals(setOf(first, second), HistorySyncConflictStore.ids(context, "one"))
        HistorySyncConflictStore.clear(context, "one", first)
        assertEquals(setOf(second), HistorySyncConflictStore.ids(context, "one"))
        assertEquals(setOf(first), HistorySyncConflictStore.ids(context, "two"))
    }
}
