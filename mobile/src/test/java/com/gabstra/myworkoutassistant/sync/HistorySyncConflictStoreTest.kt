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
    @Test fun onlyLatestRestoreReceiptCanClearItsOwnConflicts() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val restored = UUID.randomUUID()
        val later = UUID.randomUUID()
        val store = HistorySyncConflictStore
        store.mark(context, "A", restored)
        check(requireNotNull(store.pending(context, "A")).referencesOnly)
        store.restored(context, "A", listOf(restored))
        val old = requireNotNull(store.pending(context, "A"))
        store.restored(context, "A", listOf(restored))
        val current = requireNotNull(store.pending(context, "A"))
        check(!current.referencesOnly && current.ids == listOf(restored))
        store.mark(context, "A", later)
        store.acknowledge(context, "A", old.token.toString(), "phone", 1)
        store.acknowledge(context, "B", current.token.toString(), "phone", 2)
        assertEquals(current, store.pending(context, "A"))
        store.acknowledge(context, "A", current.token.toString(), "phone", 2)
        assertEquals(setOf(later), store.ids(context, "A"))
        check(store.superseded(context, "A", restored, "phone", 1))
        check(store.superseded(context, "A", restored, null, 0))
        check(!store.superseded(context, "A", later, "phone", 1))
        check(!store.superseded(context, "A", restored, "phone", 2))
        check(!store.superseded(context, "A", restored, "other", 1))
        check(!store.superseded(context, "A", restored, null, null))
    }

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
