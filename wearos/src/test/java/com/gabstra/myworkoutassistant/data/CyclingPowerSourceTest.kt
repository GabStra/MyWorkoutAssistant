package com.gabstra.myworkoutassistant.data

import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerPreferences
import android.app.Application
import android.Manifest
import android.bluetooth.*
import android.bluetooth.le.*
import android.content.Context
import android.content.pm.PackageManager
import android.os.Looper
import com.gabstra.myworkoutassistant.shared.cycling.BleCyclingPowerSource
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerStatus
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.mockito.ArgumentMatchers.*
import org.mockito.Mockito.*
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import java.time.Duration
import java.util.UUID

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], application = Application::class)
class CyclingPowerSourceTest {
    @Test fun `profile selection keeps legacy devices but respects clearing and replacement`() {
        val context = RuntimeEnvironment.getApplication()
        CyclingPowerPreferences.forget(context)
        val device = com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerDevice("00:11:22:33:44:55", "Assioma Duo")
        CyclingPowerPreferences.select(context, device)
        assertEquals(device, CyclingPowerPreferences.deviceForProfile(context, null))
        assertEquals(device, CyclingPowerPreferences.deviceForProfile(context, "assioma duo"))
        assertNull(CyclingPowerPreferences.deviceForProfile(context, ""))
        assertNull(CyclingPowerPreferences.deviceForProfile(context, "Other"))
        CyclingPowerPreferences.select(context, device, "")
        assertEquals(device, CyclingPowerPreferences.deviceForProfile(context, ""))
        CyclingPowerPreferences.forget(context)
    }

    @Test fun `name discovery selects only exact matches and rejects duplicates`() {
        val context = mock(Context::class.java)
        val manager = mock(BluetoothManager::class.java)
        val adapter = mock(BluetoothAdapter::class.java)
        val scanner = mock(BluetoothLeScanner::class.java)
        val device = mock(BluetoothDevice::class.java)
        val other = mock(BluetoothDevice::class.java)
        val link = mock(BluetoothGatt::class.java)
        `when`(context.applicationContext).thenReturn(context)
        `when`(context.checkPermission(anyString(), anyInt(), anyInt())).thenReturn(PackageManager.PERMISSION_GRANTED)
        `when`(context.getSystemService(BluetoothManager::class.java)).thenReturn(manager)
        `when`(manager.adapter).thenReturn(adapter)
        `when`(adapter.isEnabled).thenReturn(true)
        `when`(adapter.bluetoothLeScanner).thenReturn(scanner)
        `when`(adapter.getRemoteDevice("00:11:22:33:44:55")).thenReturn(device)
        `when`(device.address).thenReturn("00:11:22:33:44:55")
        `when`(other.address).thenReturn("00:11:22:33:44:66")
        `when`(device.connectGatt(eq(context), eq(false), any(BluetoothGattCallback::class.java), eq(BluetoothDevice.TRANSPORT_LE))).thenReturn(link)
        var callback: ScanCallback? = null
        var filters: List<ScanFilter> = emptyList()
        doAnswer { filters = it.getArgument(0); callback = it.getArgument(2); null }.`when`(scanner).startScan(anyList(), any(ScanSettings::class.java), any(ScanCallback::class.java))
        fun result(peripheral: BluetoothDevice, name: String): ScanResult {
            val result = mock(ScanResult::class.java)
            val record = mock(ScanRecord::class.java)
            `when`(result.device).thenReturn(peripheral)
            `when`(result.scanRecord).thenReturn(record)
            `when`(record.deviceName).thenReturn(name)
            return result
        }
        val source = BleCyclingPowerSource(context)
        source.connectByName("Assioma Duo")
        assertTrue(filters.any { it.deviceName == "Assioma Duo" })
        assertTrue(filters.any { it.serviceUuid?.uuid == BleCyclingPowerSource.SERVICE_UUID })
        callback!!.onScanResult(0, result(other, "Assioma Duo L"))
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(3))
        verify(device, never()).connectGatt(any(), anyBoolean(), any(), anyInt())
        callback!!.onScanResult(0, result(device, "ASSIOMA DUO"))
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(2))
        verify(device).connectGatt(eq(context), eq(false), any(BluetoothGattCallback::class.java), eq(BluetoothDevice.TRANSPORT_LE))
        source.connectByName("Assioma Duo")
        // A new scan is delayed to avoid Android's per-app scan-rate limit.
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(3))
        callback!!.onScanResult(0, result(device, "Assioma Duo"))
        callback!!.onScanResult(0, result(other, "Assioma Duo"))
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(2))
        assertEquals(CyclingPowerStatus.AMBIGUOUS, source.status.value)
        verify(device, times(1)).connectGatt(eq(context), eq(false), any(BluetoothGattCallback::class.java), eq(BluetoothDevice.TRANSPORT_LE))
        source.close()
    }
    @Test fun `power only start requires BLE but not heart rate access`() {
        val context = RuntimeEnvironment.getApplication()
        FreeformSensorPreferences.setHeartRateEnabled(context, false)
        FreeformSensorPreferences.setRunningGpsEnabled(context, false)
        CyclingPowerPreferences.select(context,
            com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerDevice("00:11:22:33:44:55", "Test"))
        shadowOf(context).denyPermissions(Manifest.permission.BLUETOOTH_SCAN,
            Manifest.permission.BLUETOOTH_CONNECT, Manifest.permission.BODY_SENSORS)
        val missing = com.gabstra.myworkoutassistant.services.FreeformRecordingService
            .missingFreeformStartPermissions(context)
        assertTrue(Manifest.permission.BLUETOOTH_SCAN in missing)
        assertTrue(Manifest.permission.BLUETOOTH_CONNECT in missing)
        assertFalse(Manifest.permission.BODY_SENSORS in missing)
        assertFalse("android.permission.health.READ_HEART_RATE" in missing)
    }

    @Test fun `subscription acknowledgement gates readings and close cancels reconnect`() {
        val context = mock(Context::class.java)
        val manager = mock(BluetoothManager::class.java)
        val adapter = mock(BluetoothAdapter::class.java)
        val device = mock(BluetoothDevice::class.java)
        val link = mock(BluetoothGatt::class.java)
        val service = mock(BluetoothGattService::class.java)
        val characteristic = mock(BluetoothGattCharacteristic::class.java)
        val descriptor = mock(BluetoothGattDescriptor::class.java)
        `when`(context.applicationContext).thenReturn(context)
        `when`(context.checkPermission(anyString(), anyInt(), anyInt())).thenReturn(PackageManager.PERMISSION_GRANTED)
        `when`(context.getSystemService(BluetoothManager::class.java)).thenReturn(manager)
        `when`(manager.adapter).thenReturn(adapter)
        `when`(adapter.isEnabled).thenReturn(true)
        `when`(adapter.getRemoteDevice(anyString())).thenReturn(device)
        var callback: BluetoothGattCallback? = null
        `when`(device.connectGatt(eq(context), eq(false), any(BluetoothGattCallback::class.java),
            eq(BluetoothDevice.TRANSPORT_LE))).thenAnswer {
            callback = it.getArgument(2)
            link
        }
        `when`(link.discoverServices()).thenReturn(true)
        `when`(link.getService(BleCyclingPowerSource.SERVICE_UUID)).thenReturn(service)
        `when`(service.getCharacteristic(BleCyclingPowerSource.MEASUREMENT_UUID)).thenReturn(characteristic)
        `when`(characteristic.uuid).thenReturn(BleCyclingPowerSource.MEASUREMENT_UUID)
        `when`(characteristic.properties).thenReturn(BluetoothGattCharacteristic.PROPERTY_NOTIFY)
        `when`(characteristic.getDescriptor(any(UUID::class.java))).thenReturn(descriptor)
        `when`(descriptor.uuid).thenReturn(UUID.fromString("00002902-0000-1000-8000-00805f9b34fb"))
        `when`(link.setCharacteristicNotification(characteristic, true)).thenReturn(true)
        `when`(link.writeDescriptor(eq(descriptor), any(ByteArray::class.java))).thenReturn(BluetoothStatusCodes.SUCCESS)
        val recordedCadences = mutableListOf<Float?>()
        val source = BleCyclingPowerSource(context) { recordedCadences.add(it.cadenceRpm) }
        source.connect("00:11:22:33:44:55")
        val firstCallback = callback!!
        firstCallback.onConnectionStateChange(link, 0, BluetoothProfile.STATE_CONNECTED)
        firstCallback.onServicesDiscovered(link, 0)
        firstCallback.onCharacteristicChanged(link, characteristic, byteArrayOf(0, 0, 100, 0))
        assertNull(source.reading.value)
        firstCallback.onDescriptorWrite(link, descriptor, 0)
        firstCallback.onCharacteristicChanged(link, characteristic, byteArrayOf(0, 0, 100, 0))
        assertEquals(100, source.reading.value!!.measurement.watts)
        val crank = byteArrayOf(32, 0, 100, 0, 2, 0, 0, 4)
        firstCallback.onCharacteristicChanged(link, characteristic, byteArrayOf(32, 0, 100, 0, 1, 0, 0, 0))
        firstCallback.onCharacteristicChanged(link, characteristic, crank)
        assertEquals(60f, recordedCadences.last())
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(1))
        firstCallback.onCharacteristicChanged(link, characteristic, crank)
        assertEquals(60f, source.reading.value!!.cadenceRpm)
        assertNull(recordedCadences.last())
        firstCallback.onCharacteristicChanged(link, characteristic, byteArrayOf(0, 0, 105, 0))
        assertEquals(60f, source.reading.value!!.cadenceRpm)
        assertNull(recordedCadences.last())
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(2))
        assertNull(source.reading.value!!.cadenceRpm)
        assertEquals(105, source.reading.value!!.measurement.watts)
        firstCallback.onConnectionStateChange(link, 0, BluetoothProfile.STATE_DISCONNECTED)
        assertNull(source.reading.value)
        assertEquals(CyclingPowerStatus.RETRYING, source.status.value)
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(5))
        assertNotSame(firstCallback, callback)
        // Stale notifications from the previous connection must not leak into the new session.
        firstCallback.onCharacteristicChanged(link, characteristic, byteArrayOf(0, 0, 120, 0))
        assertNull(source.reading.value)
        // A longer outage must keep retrying beyond the old three-attempt ceiling.
        for (delaySeconds in listOf(10L, 15L, 20L)) {
            callback!!.onConnectionStateChange(link, 0, BluetoothProfile.STATE_DISCONNECTED)
            assertEquals(CyclingPowerStatus.RETRYING, source.status.value)
            shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(delaySeconds))
        }
        verify(device, times(5)).connectGatt(eq(context), eq(false),
            any(BluetoothGattCallback::class.java), eq(BluetoothDevice.TRANSPORT_LE))
        val recovered = callback!!
        recovered.onConnectionStateChange(link, 0, BluetoothProfile.STATE_CONNECTED)
        recovered.onServicesDiscovered(link, 0)
        recovered.onDescriptorWrite(link, descriptor, 0)
        recovered.onCharacteristicChanged(link, characteristic, byteArrayOf(0, 0, 110, 0))
        assertEquals(110, source.reading.value!!.measurement.watts)
        recovered.onConnectionStateChange(link, 0, BluetoothProfile.STATE_DISCONNECTED)
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(5))
        verify(device, times(6)).connectGatt(eq(context), eq(false),
            any(BluetoothGattCallback::class.java), eq(BluetoothDevice.TRANSPORT_LE))
        source.close()
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMinutes(2))
        verify(device, times(6)).connectGatt(eq(context), eq(false),
            any(BluetoothGattCallback::class.java), eq(BluetoothDevice.TRANSPORT_LE))
        assertEquals(CyclingPowerStatus.IDLE, source.status.value)
    }

    @Test fun `bluetooth reenabled during a session triggers reconnect`() {
        val context = mock(Context::class.java)
        val manager = mock(BluetoothManager::class.java)
        val adapter = mock(BluetoothAdapter::class.java)
        val device = mock(BluetoothDevice::class.java)
        val link = mock(BluetoothGatt::class.java)
        `when`(context.applicationContext).thenReturn(context)
        `when`(context.checkPermission(anyString(), anyInt(), anyInt())).thenReturn(PackageManager.PERMISSION_GRANTED)
        `when`(context.getSystemService(BluetoothManager::class.java)).thenReturn(manager)
        `when`(manager.adapter).thenReturn(adapter)
        `when`(adapter.isEnabled).thenReturn(false, true)
        `when`(adapter.getRemoteDevice(anyString())).thenReturn(device)
        `when`(device.connectGatt(eq(context), eq(false), any(BluetoothGattCallback::class.java),
            eq(BluetoothDevice.TRANSPORT_LE))).thenReturn(link)
        val source = BleCyclingPowerSource(context)
        source.connect("00:11:22:33:44:55")
        assertEquals(CyclingPowerStatus.BLUETOOTH_UNAVAILABLE, source.status.value)
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(5))
        assertEquals(CyclingPowerStatus.CONNECTING, source.status.value)
        verify(device).connectGatt(eq(context), eq(false), any(BluetoothGattCallback::class.java),
            eq(BluetoothDevice.TRANSPORT_LE))
        source.close()
    }

    @Test fun `missing permission is terminal and does not touch the adapter`() {
        val context = mock(Context::class.java)
        `when`(context.applicationContext).thenReturn(context)
        `when`(context.checkPermission(anyString(), anyInt(), anyInt())).thenReturn(PackageManager.PERMISSION_DENIED)
        val source = BleCyclingPowerSource(context)
        source.connect("00:11:22:33:44:55")
        assertEquals(CyclingPowerStatus.PERMISSION_REQUIRED, source.status.value)
        verify(context, never()).getSystemService(BluetoothManager::class.java)
        source.close()
    }

    @Test fun `power only capture plan uses external writer and no Android HR sensor`() {
        val plan = planFreeformCaptureSensors(
            setOf(com.gabstra.myworkoutassistant.shared.motion.MotionSensorType.CYCLING_POWER),
            setOf(com.gabstra.myworkoutassistant.shared.motion.MotionSensorType.CYCLING_POWER),
        )
        assertNull(plan.failure)
        assertTrue(plan.cyclingPowerEnabled)
        assertFalse(plan.heartRateEnabled)
        assertTrue(plan.captureSensors.isEmpty())
    }
}
