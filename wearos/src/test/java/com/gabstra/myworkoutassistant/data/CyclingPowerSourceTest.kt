package com.gabstra.myworkoutassistant.data

import android.app.Application
import android.Manifest
import android.bluetooth.*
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
        val source = BleCyclingPowerSource(context)
        source.connect("00:11:22:33:44:55")
        val firstCallback = callback!!
        firstCallback.onConnectionStateChange(link, 0, BluetoothProfile.STATE_CONNECTED)
        firstCallback.onServicesDiscovered(link, 0)
        firstCallback.onCharacteristicChanged(link, characteristic, byteArrayOf(0, 0, 100, 0))
        assertNull(source.reading.value)
        firstCallback.onDescriptorWrite(link, descriptor, 0)
        firstCallback.onCharacteristicChanged(link, characteristic, byteArrayOf(0, 0, 100, 0))
        assertEquals(100, source.reading.value!!.measurement.watts)
        firstCallback.onConnectionStateChange(link, 0, BluetoothProfile.STATE_DISCONNECTED)
        assertNull(source.reading.value)
        assertEquals(CyclingPowerStatus.RETRYING, source.status.value)
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(5))
        assertNotSame(firstCallback, callback)
        // Stale notifications from the previous connection must not leak into the new session.
        firstCallback.onCharacteristicChanged(link, characteristic, byteArrayOf(0, 0, 120, 0))
        assertNull(source.reading.value)
        source.close()
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMinutes(2))
        verify(device, times(2)).connectGatt(eq(context), eq(false),
            any(BluetoothGattCallback::class.java), eq(BluetoothDevice.TRANSPORT_LE))
        assertEquals(CyclingPowerStatus.IDLE, source.status.value)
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
