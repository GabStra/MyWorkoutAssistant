package com.gabstra.myworkoutassistant.e2e

import android.Manifest
import android.os.Build
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothGattDescriptor
import android.bluetooth.BluetoothProfile
import android.bluetooth.BluetoothStatusCodes
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.util.Log
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.gabstra.myworkoutassistant.shared.cycling.BleCyclingPowerSource
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerStatus
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerMeasurement
import com.gabstra.myworkoutassistant.shared.cycling.CyclingCadenceTracker
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.assertNotNull
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.util.UUID
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit

/** Opt-in hardware check; never connects to a sensor during ordinary E2E runs. */
@RunWith(AndroidJUnit4::class)
class CyclingPowerLiveE2ETest {
    @Test fun discoversAndReceivesRealPower() {
        val meterId = InstrumentationRegistry.getArguments().getString("power_meter_id").orEmpty()
        assumeTrue("A power_meter_id is required", meterId.isNotBlank())
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val context = instrumentation.targetContext
        if (Build.VERSION.SDK_INT >= 31) {
            instrumentation.uiAutomation.grantRuntimePermission(context.packageName, Manifest.permission.BLUETOOTH_SCAN)
            instrumentation.uiAutomation.grantRuntimePermission(context.packageName, Manifest.permission.BLUETOOTH_CONNECT)
        }
        val source = BleCyclingPowerSource(context)
        val scanner = requireNotNull(context.getSystemService(BluetoothManager::class.java).adapter.bluetoothLeScanner)
        val found = java.util.concurrent.ConcurrentHashMap<String, String>()
        val advertisementCount = java.util.concurrent.atomic.AtomicInteger()
        val namedCount = java.util.concurrent.atomic.AtomicInteger()
        val callback = object : ScanCallback() {
            override fun onScanResult(callbackType: Int, result: ScanResult) {
                advertisementCount.incrementAndGet()
                val name = result.scanRecord?.deviceName ?: result.device.name ?: return
                namedCount.incrementAndGet()
                if (name.contains(meterId, true) || name.contains("assioma", true)) {
                    found[result.device.address] = name
                    Log.i("CyclingPowerLiveTest", "found meter name=$name advertisedServices=${result.scanRecord?.serviceUuids}")
                }
            }
            override fun onScanFailed(errorCode: Int) { Log.e("CyclingPowerLiveTest", "scan failed code=$errorCode") }
        }
        try {
            scanner.startScan(emptyList(), ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build(), callback)
            val scanDeadline = System.currentTimeMillis() + 20_000
            while (System.currentTimeMillis() < scanDeadline && found.values.none { meterId in it }) Thread.sleep(200)
            scanner.stopScan(callback)
            val name = found.values.firstOrNull { meterId in it }
            assertNotNull("No Bluetooth advertisement matching the requested ID; Assioma names seen=${found.values}; advertisements=${advertisementCount.get()}, named=${namedCount.get()}", name)
            val address = found.entries.first { it.value == name }.key
            val packets = LinkedBlockingQueue<ByteArray>()
            val cccd = UUID.fromString("00002902-0000-1000-8000-00805f9b34fb")
            val rawCallback = object : BluetoothGattCallback() {
                override fun onConnectionStateChange(gatt: BluetoothGatt, status: Int, newState: Int) {
                    if (status == BluetoothGatt.GATT_SUCCESS && newState == BluetoothProfile.STATE_CONNECTED) gatt.discoverServices()
                }
                override fun onServicesDiscovered(gatt: BluetoothGatt, status: Int) {
                    if (status != BluetoothGatt.GATT_SUCCESS) return
                    val characteristic = gatt.getService(BleCyclingPowerSource.SERVICE_UUID)?.getCharacteristic(BleCyclingPowerSource.MEASUREMENT_UUID) ?: return
                    val descriptor = characteristic.getDescriptor(cccd) ?: return
                    if (!gatt.setCharacteristicNotification(characteristic, true)) return
                    if (Build.VERSION.SDK_INT >= 33) {
                        check(gatt.writeDescriptor(descriptor, BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE) == BluetoothStatusCodes.SUCCESS)
                    } else {
                        @Suppress("DEPRECATION")
                        descriptor.value = BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE
                        @Suppress("DEPRECATION")
                        gatt.writeDescriptor(descriptor)
                    }
                }
                override fun onCharacteristicChanged(gatt: BluetoothGatt, characteristic: BluetoothGattCharacteristic, value: ByteArray) {
                    if (characteristic.uuid == BleCyclingPowerSource.MEASUREMENT_UUID) packets.offer(value.copyOf())
                }
            }
            @Suppress("DEPRECATION")
            val rawLink = context.getSystemService(BluetoothManager::class.java).adapter.getRemoteDevice(address)
                .connectGatt(context, false, rawCallback, android.bluetooth.BluetoothDevice.TRANSPORT_LE)
            try {
                val tracker = CyclingCadenceTracker()
                var previousCrank: Int? = null
                var previousTicks: Int? = null
                repeat(5) {
                    val bytes = requireNotNull(packets.poll(20, TimeUnit.SECONDS)) { "No raw Cycling Power notifications" }
                    val flags = (bytes[0].toInt() and 255) or ((bytes[1].toInt() and 255) shl 8)
                    val expectedWatts = ((bytes[2].toInt() and 255) or ((bytes[3].toInt() and 255) shl 8)).toShort().toInt()
                    val measurement = requireNotNull(CyclingPowerMeasurement.decode(bytes))
                    assertEquals(expectedWatts, measurement.watts)
                    if (flags and 1 != 0) assertEquals((bytes[4].toInt() and 255) / 2f, measurement.pedalBalancePercent!!, 0f)
                    val cadence = tracker.update(measurement, android.os.SystemClock.elapsedRealtime())
                    if (flags and 32 != 0) {
                        var offset = 4
                        if (flags and 1 != 0) offset += 1
                        if (flags and 4 != 0) offset += 2
                        if (flags and 16 != 0) offset += 6
                        fun u16(index: Int) = (bytes[index].toInt() and 255) or ((bytes[index + 1].toInt() and 255) shl 8)
                        val crank = u16(offset)
                        val ticks = u16(offset + 2)
                        assertEquals(crank, measurement.crankRevolutions)
                        assertEquals(ticks, measurement.crankEventTicks)
                        if (previousCrank != null && previousTicks != null) {
                            val revolutions = (crank - previousCrank!!) and 0xffff
                            val elapsedTicks = (ticks - previousTicks!!) and 0xffff
                            if (revolutions > 0 && elapsedTicks > 0) {
                                val expected = revolutions * 60f * 1024f / elapsedTicks
                                if (expected <= 300f) assertEquals(expected, cadence!!, 0.001f)
                            }
                        }
                        previousCrank = crank
                        previousTicks = ticks
                    }
                    Log.i("CyclingPowerLiveTest", "decoded watts=${measurement.watts} balance=${measurement.leftBalancePercent} crank=${measurement.crankRevolutions} cadence=$cadence flags=$flags")
                    assertTrue("Unreasonable watts", measurement.watts in -100..3000)
                }
            } finally {
                rawLink.disconnect()
                rawLink.close()
            }
            source.connectByName(requireNotNull(name))
            val connectionDeadline = System.currentTimeMillis() + 45_000
            while (System.currentTimeMillis() < connectionDeadline && source.status.value != CyclingPowerStatus.STREAMING) Thread.sleep(200)
            assertNotNull("No power reading; status=${source.status.value}", source.reading.value)
        } finally {
            scanner.stopScan(callback)
            source.close()
        }
    }
}
