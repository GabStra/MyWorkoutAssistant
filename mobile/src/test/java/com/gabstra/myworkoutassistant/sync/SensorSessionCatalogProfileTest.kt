package com.gabstra.myworkoutassistant.sync

import com.gabstra.myworkoutassistant.shared.profile.UserProfile
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class SensorSessionCatalogProfileTest {

    @Test
    fun `unknown profile is never relabelled as the active profile`() {
        val profiles = listOf(
            UserProfile(id = "active", name = "Active profile"),
            UserProfile(id = "other", name = "Other profile"),
        )

        assertEquals(
            "Other profile",
            SensorSessionCatalog.profileNameFrom(profiles, "other")
        )
        assertNull(SensorSessionCatalog.profileNameFrom(profiles, "deleted-profile"))
    }
}
