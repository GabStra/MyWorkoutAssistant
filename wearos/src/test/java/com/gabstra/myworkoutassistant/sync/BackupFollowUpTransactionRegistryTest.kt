package com.gabstra.myworkoutassistant.sync

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class BackupFollowUpTransactionRegistryTest {

    @Test
    fun `next request cannot overwrite previous transaction follow up flag`() {
        val registry = BackupFollowUpTransactionRegistry()

        registry.remember("profile-1", hasFollowUp = true)
        registry.remember("profile-2", hasFollowUp = false)

        assertTrue(registry.hasFollowUp("profile-1"))
        assertFalse(registry.hasFollowUp("profile-2"))
    }

    @Test
    fun `consuming one transaction keeps other follow up flags intact`() {
        val registry = BackupFollowUpTransactionRegistry()

        registry.remember("profile-1", hasFollowUp = true)
        registry.remember("profile-2", hasFollowUp = true)

        assertTrue(registry.consume("profile-1"))
        assertFalse(registry.consume("profile-1"))
        assertTrue(registry.hasFollowUp("profile-2"))
    }

    @Test
    fun `forgetting rejected transaction removes its follow up flag`() {
        val registry = BackupFollowUpTransactionRegistry()

        registry.remember("profile-1", hasFollowUp = true)
        registry.forget("profile-1")

        assertFalse(registry.hasFollowUp("profile-1"))
    }

    @Test
    fun `registry keeps only the most recent bounded entries`() {
        val registry = BackupFollowUpTransactionRegistry(maxEntries = 2)

        registry.remember("profile-1", hasFollowUp = true)
        registry.remember("profile-2", hasFollowUp = true)
        registry.remember("profile-3", hasFollowUp = true)

        assertFalse(registry.hasFollowUp("profile-1"))
        assertTrue(registry.hasFollowUp("profile-2"))
        assertTrue(registry.hasFollowUp("profile-3"))
    }
}
