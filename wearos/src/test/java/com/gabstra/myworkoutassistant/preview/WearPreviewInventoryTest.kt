package com.gabstra.myworkoutassistant.preview

import android.app.Application
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/**
 * Inventory-only companion to [WearPreviewRenderTest].
 *
 * Writes the same `wear-preview-scan.json` that the renderer writes, but never renders. The
 * batch script needs the full variant inventory before it can split work into killable
 * processes, and reusing the shared [WearPreviewInventory] scanner keeps identity mapping
 * identical between the inventory step and every render batch.
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], application = Application::class)
class WearPreviewInventoryTest {

    @Test
    fun writesInventory() {
        val previews = WearPreviewInventory.scan()
        assertTrue("ComposablePreviewScanner found no Wear previews", previews.isNotEmpty())
        val file = WearPreviewInventory.writeInventory(previews)
        println("WearPreviewInventoryTest: wrote ${previews.size} preview variants to ${file.absolutePath}")
    }
}
