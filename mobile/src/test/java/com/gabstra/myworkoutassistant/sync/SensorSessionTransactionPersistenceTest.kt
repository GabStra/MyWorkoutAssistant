package com.gabstra.myworkoutassistant.sync

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SensorSessionTransactionPersistenceTest {

    private val legacyTransaction = SensorSessionTransactionState(
        transactionId = "legacy-tx",
        expectedChunks = 3,
        payloadProfileId = "profile-a",
        targetProfileId = "profile-a",
        profileResolved = true,
        retryGeneration = 0,
        updatedAtEpochMs = 1L,
    )

    @Test
    fun `active table supersedes legacy transaction`() {
        val result = SensorSessionTransactionPersistence.resolve(
            activeTransactionsJson = """{"tx-a":{"transactionId":"tx-a"}}""",
            parseActive = {
                mapOf(
                    "tx-a" to SensorSessionTransactionState(
                        transactionId = "tx-a",
                        expectedChunks = 2,
                    )
                )
            },
            legacyTransaction = legacyTransaction,
        )

        assertEquals(listOf("tx-a"), result.transactions.map { it.transactionId })
        assertTrue(result.clearLegacyKeys)
        assertFalse(result.clearActiveTable)
    }

    @Test
    fun `unreadable active table drops legacy transaction instead of resurrecting it`() {
        val result = SensorSessionTransactionPersistence.resolve(
            activeTransactionsJson = "not-json",
            parseActive = { null },
            legacyTransaction = legacyTransaction,
        )

        assertTrue(result.transactions.isEmpty())
        assertTrue(result.clearLegacyKeys)
        assertTrue(result.clearActiveTable)
    }

    @Test
    fun `missing active table migrates the legacy transaction`() {
        val result = SensorSessionTransactionPersistence.resolve(
            activeTransactionsJson = null,
            parseActive = { error("must not parse an absent active table") },
            legacyTransaction = legacyTransaction,
        )

        assertEquals(listOf(legacyTransaction), result.transactions)
        assertFalse(result.clearLegacyKeys)
        assertFalse(result.clearActiveTable)
    }

    @Test
    fun `blank active table still migrates the legacy transaction`() {
        val result = SensorSessionTransactionPersistence.resolve(
            activeTransactionsJson = "  ",
            parseActive = { error("must not parse a blank active table") },
            legacyTransaction = legacyTransaction,
        )

        assertEquals(listOf(legacyTransaction), result.transactions)
        assertFalse(result.clearLegacyKeys)
    }

    @Test
    fun `blank legacy transaction id is ignored`() {
        val result = SensorSessionTransactionPersistence.resolve(
            activeTransactionsJson = null,
            parseActive = { error("must not parse an absent active table") },
            legacyTransaction = legacyTransaction.copy(transactionId = " "),
        )

        assertTrue(result.transactions.isEmpty())
    }
}
