package com.gabstra.myworkoutassistant.sync

import android.app.Application
import com.gabstra.myworkoutassistant.shared.sync.ProfileInventoryBatch
import java.time.Duration
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.shadows.ShadowSystemClock

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], application = Application::class)
class PhoneInventoryBatchTest {
    @Test fun requiresExactManifestPeerAndFreshSingleUseOffer() {
        val batch = PhoneInventoryBatch(listOf("one", "two"))
        val entries = batch.profiles.map { ProfileInventoryBatch.Entry(it, ByteArray(0), byteArrayOf(1)) }
        fun accept(items: List<ProfileInventoryBatch.Entry>) =
            batch.accept("watch", ByteArray(32), ProfileInventoryBatch.encode(items)!!)
        fun take(profile: String, peer: String = "watch") = PhoneInventoryBatch.take(batch.id, profile, peer)
        accept(entries.reversed())
        assertNull(take("one"))
        accept(entries)
        assertNull(take("one", "different"))
        assertNotNull(take("two"))
        assertNull(take("two"))
        accept(entries)
        ShadowSystemClock.advanceBy(Duration.ofSeconds(121))
        assertNull(take("one"))
    }
}
