package com.gabstra.myworkoutassistant.sync

import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.io.File
import java.util.Collections
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import kotlin.io.path.createTempDirectory

class ProfileSyncConfirmationStoreTest {
    private lateinit var temporaryDirectory: File

    @Test
    fun `partial receipt revokes prior proof but cannot revoke a newer receipt`() {
        val store = store(newFile())
        assertTrue(store.acceptReceipt(receipt(generation = 3L)))
        assertFalse(store.invalidateThroughGeneration(NODE, INSTALL, PROFILE, 2L))
        assertTrue(store.isContentConfirmed(NODE, INSTALL, PROFILE, digest("payload-1")))
        assertTrue(store.invalidateThroughGeneration(NODE, INSTALL, PROFILE, 3L))
        assertFalse(store.isContentConfirmed(NODE, INSTALL, PROFILE, digest("payload-1")))
    }

    @Before
    fun setUp() {
        temporaryDirectory = createTempDirectory("profile-sync-confirmations").toFile()
    }

    @After
    fun tearDown() {
        temporaryDirectory.deleteRecursively()
    }

    @Test
    fun `absent state never reports a confirmation`() {
        val store = store(newFile())

        assertFalse(
            store.isConfirmed(
                nodeId = NODE,
                installId = INSTALL,
                profileId = PROFILE,
                payloadDigest = digest("payload-1"),
                generation = 1L,
            )
        )
    }

    @Test
    fun `only an explicit applied receipt confirms the exact payload`() {
        val store = store(newFile())
        val receipt = receipt()

        assertTrue(store.acceptReceipt(receipt))
        assertTrue(store.isConfirmed(NODE, INSTALL, PROFILE, digest("payload-1"), 1L))

        // Every key component is part of the identity: any mismatch stays unconfirmed.
        assertFalse(store.isConfirmed(NODE, INSTALL, PROFILE, digest("other"), 1L))
        assertFalse(store.isConfirmed(NODE, INSTALL, PROFILE, digest("payload-1"), 2L))
        assertFalse(store.isConfirmed(NODE, INSTALL, "other-profile", digest("payload-1"), 1L))
        assertFalse(store.isConfirmed("other-node", INSTALL, PROFILE, digest("payload-1"), 1L))
        assertFalse(store.isConfirmed(NODE, "other-install", PROFILE, digest("payload-1"), 1L))
    }

    @Test
    fun `need full and failed receipts never confirm`() {
        listOf(WatchSyncOutcome.NEED_FULL, WatchSyncOutcome.FAILED).forEach { outcome ->
            val store = store(newFile())
            assertFalse(store.acceptReceipt(receipt(outcome = outcome)))
            assertFalse(store.isConfirmed(NODE, INSTALL, PROFILE, digest("payload-1"), 1L))
        }
    }

    @Test
    fun `malformed receipts are rejected`() {
        val store = store(newFile())
        val malformed = listOf(
            receipt(nodeId = " "),
            receipt(installId = ""),
            receipt(profileId = ""),
            receipt(payloadDigest = "   "),
            receipt(generation = -1L),
            receipt(payloadDigest = "x".repeat(129)),
        )

        malformed.forEach { assertFalse(store.acceptReceipt(it)) }
        assertFalse(store.isConfirmed(NODE, INSTALL, PROFILE, digest("payload-1"), 1L))
    }

    @Test
    fun `a new watch install invalidates every prior confirmation`() {
        val stateFile = newFile()
        val store = store(stateFile)
        assertTrue(
            store.acceptReceipt(
                receipt(installId = "install-1", profileId = "profile-a", generation = 7L)
            )
        )
        assertTrue(store.isConfirmed(NODE, "install-1", "profile-a", digest("payload-1"), 7L))

        assertTrue(
            store.acceptReceipt(
                receipt(installId = "install-2", profileId = "profile-b", generation = 0L)
            )
        )

        // The old install's confirmation is gone; the new install only knows profile-b.
        assertFalse(store.isConfirmed(NODE, "install-1", "profile-a", digest("payload-1"), 7L))
        assertFalse(store.isConfirmed(NODE, "install-2", "profile-a", digest("payload-1"), 7L))
        assertTrue(store.isConfirmed(NODE, "install-2", "profile-b", digest("payload-1"), 0L))

        // And the invalidation survives a restart.
        val restarted = store(stateFile)
        assertFalse(restarted.isConfirmed(NODE, "install-1", "profile-a", digest("payload-1"), 7L))
        assertTrue(restarted.isConfirmed(NODE, "install-2", "profile-b", digest("payload-1"), 0L))
    }

    @Test
    fun `a stale or conflicting receipt cannot downgrade a newer confirmation`() {
        val store = store(newFile())
        assertTrue(store.acceptReceipt(receipt(payloadDigest = digest("new"), generation = 5L)))

        assertFalse(store.acceptReceipt(receipt(payloadDigest = digest("old"), generation = 4L)))
        assertTrue(store.isConfirmed(NODE, INSTALL, PROFILE, digest("new"), 5L))
        assertFalse(store.isConfirmed(NODE, INSTALL, PROFILE, digest("old"), 4L))

        assertFalse(store.acceptReceipt(receipt(payloadDigest = digest("other"), generation = 5L)))
        assertTrue(store.isConfirmed(NODE, INSTALL, PROFILE, digest("new"), 5L))
        assertFalse(store.isConfirmed(NODE, INSTALL, PROFILE, digest("other"), 5L))
    }

    @Test
    fun `corrupt and unknown-schema state is treated as unconfirmed`() {
        val corruptFile = newFile()
        corruptFile.writeText("{ this is not valid json")
        val corruptStore = store(corruptFile)
        assertFalse(
            corruptStore.isConfirmed(NODE, INSTALL, PROFILE, digest("payload-1"), 1L)
        )

        // A later valid receipt repairs the file instead of inheriting the broken document.
        assertTrue(corruptStore.acceptReceipt(receipt()))
        assertTrue(corruptStore.isConfirmed(NODE, INSTALL, PROFILE, digest("payload-1"), 1L))

        val futureFile = newFile("future.json")
        futureFile.writeText(
            """{"v":99,"nodes":{"$NODE":{"installId":"$INSTALL","profiles":{""" +
                """"$PROFILE":{"payloadDigest":"${digest("payload-1")}","generation":1,""" +
                """"confirmedAtMs":1}}}}}"""
        )
        assertFalse(store(futureFile).isConfirmed(NODE, INSTALL, PROFILE, digest("payload-1"), 1L))
    }

    @Test
    fun `a failed write never reports a confirmation`() {
        // The state path's parent is a regular file, so the temp file cannot be created.
        val blockingParent = File(temporaryDirectory, "blocking-parent").apply {
            writeText("not a directory")
        }
        val store = ProfileSyncConfirmationStore(File(blockingParent, "state.json"))

        assertFalse(store.acceptReceipt(receipt()))
        assertFalse(store.isConfirmed(NODE, INSTALL, PROFILE, digest("payload-1"), 1L))
    }

    @Test
    fun `confirmations survive a restart`() {
        val stateFile = newFile()
        assertTrue(store(stateFile).acceptReceipt(receipt()))

        assertTrue(
            store(stateFile).isConfirmed(NODE, INSTALL, PROFILE, digest("payload-1"), 1L)
        )
    }

    @Test
    fun `concurrent receipts across instances are serialized without loss`() {
        val stateFile = newFile()
        // Two instances over the same file exercise the shared process-wide lock.
        val stores = listOf(store(stateFile), store(stateFile))
        val receiptCount = 24
        val executor = Executors.newFixedThreadPool(8)
        val startGate = CountDownLatch(1)
        val results = Collections.synchronizedList(mutableListOf<Boolean>())
        try {
            repeat(receiptCount) { index ->
                val targetStore = stores[index % stores.size]
                executor.submit {
                    startGate.await()
                    results.add(
                        targetStore.acceptReceipt(
                            receipt(
                                profileId = "profile-$index",
                                payloadDigest = digest("payload-$index"),
                                generation = index.toLong(),
                            )
                        )
                    )
                }
            }
            startGate.countDown()
            executor.shutdown()
            assertTrue(executor.awaitTermination(30, TimeUnit.SECONDS))
        } finally {
            executor.shutdownNow()
        }

        assertEquals(receiptCount, results.size)
        assertTrue(results.all { it })

        // A fresh reader sees a complete, parseable document with every confirmation present.
        val verified = store(stateFile)
        repeat(receiptCount) { index ->
            assertTrue(
                verified.isConfirmed(
                    NODE,
                    INSTALL,
                    "profile-$index",
                    digest("payload-$index"),
                    index.toLong(),
                )
            )
        }
    }

    @Test
    fun `content confirmation ignores generation but not the install or digest`() {
        val store = store(newFile())
        assertTrue(store.acceptReceipt(receipt(generation = 3L, payloadDigest = digest("content"))))

        // Same content digest, different capture generation: still the same logical payload.
        assertTrue(store.isContentConfirmed(NODE, INSTALL, PROFILE, digest("content")))
        // A different digest or install is never confirmed.
        assertFalse(store.isContentConfirmed(NODE, INSTALL, PROFILE, digest("other")))
        assertFalse(store.isContentConfirmed(NODE, "install-2", PROFILE, digest("content")))
        // The exact-identity lookup still requires the matching generation.
        assertTrue(store.isConfirmed(NODE, INSTALL, PROFILE, digest("content"), 3L))
        assertFalse(store.isConfirmed(NODE, INSTALL, PROFILE, digest("content"), 4L))
    }

    @Test
    fun `a reinstalled watch clears old content confirmations for its node`() {
        val store = store(newFile())
        assertTrue(store.acceptReceipt(receipt(installId = "install-old", payloadDigest = digest("content"))))
        assertTrue(store.isContentConfirmed(NODE, "install-old", PROFILE, digest("content")))

        // A receipt from the new install drops the previous install's confirmations.
        assertTrue(store.acceptReceipt(receipt(installId = "install-new", payloadDigest = digest("content"))))
        assertFalse(store.isContentConfirmed(NODE, "install-old", PROFILE, digest("content")))
        assertTrue(store.isContentConfirmed(NODE, "install-new", PROFILE, digest("content")))
    }

    @Test
    fun `any profile digest confirmation accepts compact without computing full digest`() = runBlocking {
        val store = store(newFile())
        val compact = digest("compact")
        assertTrue(store.acceptReceipt(receipt(payloadDigest = compact)))
        var fullComputed = false

        val confirmed = isAnyProfileDigestConfirmed(
            confirmationStore = store,
            nodeId = NODE,
            installId = INSTALL,
            profileId = PROFILE,
            compactDigest = compact,
            fullDigestProvider = {
                fullComputed = true
                digest("full")
            },
        )

        assertTrue(confirmed)
        assertFalse(fullComputed)
    }

    @Test
    fun `any profile digest confirmation accepts full manual-sync digest when compact differs`() = runBlocking {
        val store = store(newFile())
        val compact = digest("compact")
        val full = digest("full")
        assertTrue(store.acceptReceipt(receipt(payloadDigest = full)))

        assertTrue(
            isAnyProfileDigestConfirmed(
                confirmationStore = store,
                nodeId = NODE,
                installId = INSTALL,
                profileId = PROFILE,
                compactDigest = compact,
                fullDigestProvider = { full },
            )
        )
        assertFalse(
            isAnyProfileDigestConfirmed(
                confirmationStore = store,
                nodeId = NODE,
                installId = "install-other",
                profileId = PROFILE,
                compactDigest = compact,
                fullDigestProvider = { full },
            )
        )
        assertFalse(
            isAnyProfileDigestConfirmed(
                confirmationStore = store,
                nodeId = NODE,
                installId = INSTALL,
                profileId = PROFILE,
                compactDigest = compact,
                fullDigestProvider = { digest("different-full") },
            )
        )
    }

    private fun newFile(name: String = "state.json"): File = File(temporaryDirectory, name)

    private fun store(file: File): ProfileSyncConfirmationStore =
        ProfileSyncConfirmationStore(file, now = { 1_000L })

    private fun receipt(
        nodeId: String = NODE,
        installId: String = INSTALL,
        profileId: String = PROFILE,
        payloadDigest: String = digest("payload-1"),
        generation: Long = 1L,
        outcome: WatchSyncOutcome = WatchSyncOutcome.APPLIED,
        appliedAtMs: Long = 0L,
    ): WatchSyncReceipt = WatchSyncReceipt(
        nodeId = nodeId,
        installId = installId,
        profileId = profileId,
        payloadDigest = payloadDigest,
        generation = generation,
        outcome = outcome,
        appliedAtMs = appliedAtMs,
    )

    private fun digest(seed: String): String =
        seed.toByteArray(Charsets.UTF_8).joinToString("") { "%02x".format(it) }

    private companion object {
        const val NODE = "node-1"
        const val INSTALL = "install-1"
        const val PROFILE = "profile-1"
    }
}
