package com.gabstra.myworkoutassistant.shared

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import org.junit.After
import org.junit.Assert.assertSame
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/**
 * Regression: [AppDatabase.getDatabase] must return one instance per profile database.
 *
 * Room builds databases lazily. `RoomDatabase.isOpen` is false until the first query opens the
 * support database, so using it as a cache-reuse test made consecutive lookups before that
 * first query replace the cached instance. Each returned instance owns its own connection
 * pool for the same file. This test pins the cache contract only; it does not claim to
 * identify which pool held the live watch lock during the completion-save SQLITE_BUSY.
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [30])
class AppDatabaseInstanceCacheTest {

    @After
    fun tearDown() {
        AppDatabase.closeInstance()
    }

    @Test
    fun getDatabase_reusesCachedInstanceBeforeFirstOpen() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val profileId = "instance-cache-regression"

        val first = AppDatabase.getDatabase(context, profileId)
        val second = AppDatabase.getDatabase(context, profileId)

        assertSame(
            "Repeated getDatabase calls before the first query must return the same " +
                "RoomDatabase instance.",
            first,
            second,
        )
    }
}
