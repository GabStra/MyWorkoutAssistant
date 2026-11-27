package com.gabstra.myworkoutassistant.sync

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.Collections
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

class SensorSessionTransactionRegistryTest {

    private companion object {
        const val STALE_AFTER_MS = 30 * 60 * 1000L
        const val STALE_NOW_MS = 31 * 60 * 1000L
    }

    @Test
    fun `overlapping start keeps the earlier transaction profile and chunk count`() {
        val registry = SensorSessionTransactionRegistry()
        val first = registry.recordStart(
            transactionId = "tx-a",
            expectedChunks = 4,
            payloadProfileId = "profile-a",
            targetProfileId = "profile-a",
            now = 1L,
        )
        val second = registry.recordStart(
            transactionId = "tx-b",
            expectedChunks = 9,
            payloadProfileId = "profile-b",
            targetProfileId = "profile-b",
            now = 2L,
        )

        assertEquals("profile-a", registry.get("tx-a")?.targetProfileId)
        assertEquals(4, registry.get("tx-a")?.expectedChunks)
        assertEquals("profile-b", second.targetProfileId)
        assertEquals(9, second.expectedChunks)
        assertEquals(setOf("tx-a", "tx-b"), registry.snapshot().keys)
        assertEquals(first, registry.get("tx-a"))
    }

    @Test
    fun `scoped cleanup removes only its own transaction`() {
        val registry = SensorSessionTransactionRegistry()
        registry.recordStart("tx-a", 2, "profile-a", "profile-a", now = 1L)
        registry.recordStart("tx-b", 3, "profile-b", "profile-b", now = 2L)

        registry.remove("tx-a")

        assertNull(registry.get("tx-a"))
        assertEquals("profile-b", registry.get("tx-b")?.targetProfileId)
        assertEquals(3, registry.get("tx-b")?.expectedChunks)
    }

    @Test
    fun `missing start retains chunks instead of becoming ready`() {
        val registry = SensorSessionTransactionRegistry()
        val adopted = registry.adoptChunk("tx-a", now = 5L)

        assertEquals(0, adopted.expectedChunks)
        assertFalse(adopted.profileResolved)
        assertEquals(
            SensorSessionValidation.MISSING_START,
            SensorSessionTransferPolicy.classify(adopted, receivedIndices = setOf(0, 1, 2))
        )
        assertEquals("tx-a", registry.get("tx-a")?.transactionId)
    }

    @Test
    fun `late start upgrades an adopted transaction without losing received chunks`() {
        val registry = SensorSessionTransactionRegistry()
        registry.adoptChunk("tx-a", now = 5L)

        registry.recordStart(
            transactionId = "tx-a",
            expectedChunks = 3,
            payloadProfileId = "profile-a",
            targetProfileId = "profile-a",
            now = 6L,
        )

        val state = registry.get("tx-a")!!
        assertTrue(state.profileResolved)
        assertEquals("profile-a", state.targetProfileId)
        assertEquals(
            SensorSessionValidation.READY,
            SensorSessionTransferPolicy.classify(state, receivedIndices = setOf(0, 1, 2))
        )
    }

    @Test
    fun `replayed start cannot rebind an already resolved profile`() {
        val registry = SensorSessionTransactionRegistry()
        registry.recordStart("tx-a", 2, "profile-a", "profile-a", now = 1L)

        registry.recordStart("tx-a", 2, "profile-b", "profile-b", now = 2L)

        assertEquals("profile-a", registry.get("tx-a")?.targetProfileId)
        assertEquals("profile-a", registry.get("tx-a")?.payloadProfileId)
    }

    @Test
    fun `concurrent starts never overwrite each other`() {
        val registry = SensorSessionTransactionRegistry()
        val executor = Executors.newFixedThreadPool(4)
        val startGate = CountDownLatch(1)
        val finished = CountDownLatch(120)

        repeat(120) { index ->
            executor.execute {
                startGate.await()
                registry.recordStart(
                    transactionId = "tx-$index",
                    expectedChunks = index + 1,
                    payloadProfileId = "profile-$index",
                    targetProfileId = "profile-$index",
                    now = index.toLong(),
                )
                finished.countDown()
            }
        }
        startGate.countDown()
        assertTrue(finished.await(10, TimeUnit.SECONDS))
        executor.shutdownNow()

        val snapshot = registry.snapshot()
        assertEquals(120, snapshot.size)
        repeat(120) { index ->
            assertEquals("profile-$index", snapshot["tx-$index"]?.targetProfileId)
            assertEquals(index + 1, snapshot["tx-$index"]?.expectedChunks)
        }
    }

    @Test
    fun `stale pruning skips a transaction claimed for processing`() {
        val registry = SensorSessionTransactionRegistry()
        registry.recordStart("tx-a", 2, "profile-a", "profile-a", now = 0L)

        assertTrue(registry.tryBeginProcessing("tx-a") != null)
        val pruned = registry.pruneStale(
            now = STALE_NOW_MS,
            keepTransactionId = null,
            staleAfterMs = STALE_AFTER_MS,
        )

        assertTrue(pruned.isEmpty())
        assertTrue(registry.isProcessing("tx-a"))
        assertEquals("profile-a", registry.get("tx-a")?.targetProfileId)
    }

    @Test
    fun `a transaction pruned as stale cannot subsequently be claimed`() {
        val registry = SensorSessionTransactionRegistry()
        registry.recordStart("tx-a", 2, "profile-a", "profile-a", now = 0L)

        val pruned = registry.pruneStale(
            now = STALE_NOW_MS,
            keepTransactionId = null,
            staleAfterMs = STALE_AFTER_MS,
        )

        assertEquals(listOf("tx-a"), pruned.map { it.transactionId })
        assertNull(registry.tryBeginProcessing("tx-a"))
        assertFalse(registry.isProcessing("tx-a"))
    }

    @Test
    fun `fresh and kept transactions survive stale pruning`() {
        val registry = SensorSessionTransactionRegistry()
        registry.recordStart("tx-fresh", 2, "p", "p", now = STALE_NOW_MS)
        registry.recordStart("tx-kept", 2, "p", "p", now = 0L)
        registry.recordStart("tx-stale", 2, "p", "p", now = 0L)

        val pruned = registry.pruneStale(
            now = STALE_NOW_MS,
            keepTransactionId = "tx-kept",
            staleAfterMs = STALE_AFTER_MS,
        )

        assertEquals(listOf("tx-stale"), pruned.map { it.transactionId })
        assertEquals(setOf("tx-fresh", "tx-kept"), registry.snapshot().keys)
    }

    @Test
    fun `concurrent prune and processing claim never touch the same transaction`() {
        val registry = SensorSessionTransactionRegistry()
        val transactionCount = 120
        repeat(transactionCount) { index ->
            registry.recordStart("tx-$index", 2, "p-$index", "p-$index", now = 0L)
        }
        val executor = Executors.newFixedThreadPool(8)
        val gate = CountDownLatch(1)
        val finished = CountDownLatch(transactionCount * 2)
        val pruned = ConcurrentHashMap.newKeySet<String>()
        val claimed = ConcurrentHashMap.newKeySet<String>()

        repeat(transactionCount) { index ->
            executor.execute {
                gate.await()
                registry.pruneStale(
                    now = STALE_NOW_MS,
                    keepTransactionId = null,
                    staleAfterMs = STALE_AFTER_MS,
                ).forEach { state -> pruned.add(state.transactionId) }
                finished.countDown()
            }
            executor.execute {
                gate.await()
                if (registry.tryBeginProcessing("tx-$index") != null) {
                    claimed.add("tx-$index")
                }
                finished.countDown()
            }
        }
        gate.countDown()
        assertTrue(finished.await(10, TimeUnit.SECONDS))
        executor.shutdownNow()

        assertTrue(Collections.disjoint(pruned, claimed))
        assertEquals(transactionCount, pruned.size + claimed.size)
        pruned.forEach { transactionId -> assertNull(registry.get(transactionId)) }
        claimed.forEach { transactionId -> assertTrue(registry.isProcessing(transactionId)) }
    }
}
