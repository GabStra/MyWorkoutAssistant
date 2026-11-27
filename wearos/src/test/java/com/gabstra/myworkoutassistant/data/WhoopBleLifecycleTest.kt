package com.gabstra.myworkoutassistant.data

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class WhoopBleLifecycleTest {

    @Test
    fun `intentional close invalidates gatt and scan callbacks`() {
        val lifecycle = WhoopBleLifecycle()
        val gatt = Any()
        val scanCallback = Any()
        assertTrue(lifecycle.attachGatt(gatt))
        assertTrue(lifecycle.attachScan(scanCallback))

        assertTrue(lifecycle.close())

        assertTrue(lifecycle.isClosed)
        assertFalse(lifecycle.isGattCurrent(gatt))
        assertFalse(lifecycle.isScanCurrent(scanCallback))
        assertFalse(lifecycle.attachGatt(Any()))
        assertFalse(lifecycle.attachScan(Any()))
    }

    @Test
    fun `cached address fallback replacement makes the old gatt stale`() {
        val lifecycle = WhoopBleLifecycle()
        val cachedGatt = Any()
        val scannedGatt = Any()
        assertTrue(lifecycle.attachGatt(cachedGatt))

        assertTrue(lifecycle.detachGatt(cachedGatt))
        assertTrue(lifecycle.attachGatt(scannedGatt))

        assertFalse(lifecycle.isGattCurrent(cachedGatt))
        assertTrue(lifecycle.isGattCurrent(scannedGatt))
    }

    @Test
    fun `stale gatt detach cannot clear the replacement connection`() {
        val lifecycle = WhoopBleLifecycle()
        val firstGatt = Any()
        val secondGatt = Any()
        assertTrue(lifecycle.attachGatt(firstGatt))
        assertTrue(lifecycle.detachGatt(firstGatt))
        assertTrue(lifecycle.attachGatt(secondGatt))

        assertFalse(lifecycle.detachGatt(firstGatt))
        assertTrue(lifecycle.isGattCurrent(secondGatt))
    }

    @Test
    fun `stopped scan callback is rejected and stale detach is harmless`() {
        val lifecycle = WhoopBleLifecycle()
        val firstScan = Any()
        val secondScan = Any()
        assertTrue(lifecycle.attachScan(firstScan))
        assertTrue(lifecycle.detachScan(firstScan))
        assertTrue(lifecycle.attachScan(secondScan))

        assertFalse(lifecycle.isScanCurrent(firstScan))
        assertFalse(lifecycle.detachScan(firstScan))
        assertTrue(lifecycle.isScanCurrent(secondScan))
    }

    @Test
    fun `close is idempotent`() {
        val lifecycle = WhoopBleLifecycle()

        assertTrue(lifecycle.close())
        assertFalse(lifecycle.close())
    }

    @Test
    fun `intentional release suppresses disconnect errors`() {
        assertTrue(shouldReportWhoopDisconnectError(manualDisconnect = false))
        assertFalse(shouldReportWhoopDisconnectError(manualDisconnect = true))
    }

    @Test
    fun `released connection attempt cannot publish state`() {
        assertTrue(
            shouldPublishWhoopState(
                attemptId = 7,
                currentAttemptId = 7,
                isSessionSkipped = false,
            )
        )
        assertFalse(
            shouldPublishWhoopState(attemptId = 6, currentAttemptId = 7, isSessionSkipped = false)
        )
        assertFalse(
            shouldPublishWhoopState(attemptId = 7, currentAttemptId = 8, isSessionSkipped = false)
        )
        assertFalse(
            shouldPublishWhoopState(attemptId = 7, currentAttemptId = 7, isSessionSkipped = true)
        )
    }
}
