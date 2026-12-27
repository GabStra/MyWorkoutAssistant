package com.gabstra.myworkoutassistant.shared.cycling

import android.Manifest
import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothGattDescriptor
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.bluetooth.BluetoothStatusCodes
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.ParcelUuid
import android.os.SystemClock
import android.util.Log
import androidx.core.content.ContextCompat
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.util.UUID

data class CyclingPowerDevice(val address: String, val name: String)
enum class CyclingPowerStatus {
    IDLE, SCANNING, CONNECTING, SUBSCRIBED, STREAMING, RETRYING,
    PERMISSION_REQUIRED, BLUETOOTH_UNAVAILABLE, UNSUPPORTED, AMBIGUOUS, FAILED
}

/**
 * Single selected standard CPS peripheral. No bonding, calibration writes, vendor name matching,
 * power doubling, or changes to HR pairings. Callers own its lifetime and must close it.
 * All mutable transport state and notifications are serialized onto the main looper.
 */
@SuppressLint("MissingPermission")
class BleCyclingPowerSource(context: Context, private val onReading: (CyclingPowerReading) -> Unit = {}) {
    private val context = context.applicationContext
    private val handler = Handler(Looper.getMainLooper())
    private val manager get() = context.getSystemService(BluetoothManager::class.java)
    private val mutableStatus = MutableStateFlow(CyclingPowerStatus.IDLE)
    val status = mutableStatus.asStateFlow()
    private val mutableDevices = MutableStateFlow<List<CyclingPowerDevice>>(emptyList())
    val devices = mutableDevices.asStateFlow()
    private val mutableBattery = MutableStateFlow<Int?>(null)
    /** Percent from the standard Battery Service; null when the meter doesn't offer it. */
    val batteryPercent = mutableBattery.asStateFlow()
    private val mutableReading = MutableStateFlow<CyclingPowerReading?>(null)
    val reading = mutableReading.asStateFlow()
    private var scan: ScanCallback? = null
    private var gatt: BluetoothGatt? = null
    private var selectedAddress: String? = null
    private var selectedName: String? = null
    private var nameResolutionScheduled = false
    private var generation = 0
    private var retries = 0
    private var lastReadingMs = 0L
    private var lastScanStartedMs: Long? = null
    private val cadence = CyclingCadenceTracker()
    private val expireCadence = Runnable {
        mutableReading.value = mutableReading.value?.copy(cadenceRpm = null)
    }

    fun scan() = onMain {
        release()
        selectedAddress = null
        selectedName = null
        startScan()
    }

    /** Match the exact configured name, including the L in Assioma's unified channel. */
    fun connectByName(name: String) = onMain {
        if (scan != null && selectedName.equals(name.trim(), ignoreCase = true)) return@onMain
        release()
        selectedAddress = null
        selectedName = name.trim().takeIf { it.isNotEmpty() }
        retries = 0
        if (selectedName == null) mutableStatus.value = CyclingPowerStatus.FAILED else startScan()
    }

    private fun startScan() {
        mutableDevices.value = emptyList()
        nameResolutionScheduled = false
        if (!checkAvailable()) {
            if (selectedName != null && mutableStatus.value == CyclingPowerStatus.BLUETOOTH_UNAVAILABLE) {
                scheduleReconnect()
            }
            return
        }
        val remaining = lastScanStartedMs?.let { 8_000L - (SystemClock.elapsedRealtime() - it) } ?: 0L
        if (remaining > 0) {
            mutableStatus.value = CyclingPowerStatus.RETRYING
            val token = generation
            handler.postDelayed({ if (token == generation) startScan() }, remaining)
            return
        }
        mutableStatus.value = CyclingPowerStatus.SCANNING
        var powerAdvertisements = 0
        var nameMatches = 0
        Log.i(TAG, "scan started mode=${if (selectedName == null) "picker" else "configured-name"}")
        val callback = object : ScanCallback() {
            override fun onScanResult(callbackType: Int, result: ScanResult) = onMain {
                if (scan !== this) return@onMain
                guarded {
                    val advertisedName = result.scanRecord?.deviceName ?: result.device.name
                    val device = CyclingPowerDevice(result.device.address, advertisedName ?: "Cycling power")
                    if (result.scanRecord?.serviceUuids?.contains(ParcelUuid(SERVICE_UUID)) == true) powerAdvertisements++
                    mutableDevices.value = (mutableDevices.value.filterNot { it.address == device.address } + device)
                    val target = selectedName
                    if (target != null && advertisedName?.trim()?.equals(target, ignoreCase = true) == true) nameMatches++
                    if (target != null && device.name.trim().equals(target, ignoreCase = true) && !nameResolutionScheduled) {
                        nameResolutionScheduled = true
                        handler.postDelayed({
                            if (scan === this) {
                                val matches = mutableDevices.value.filter { it.name.trim().equals(target, ignoreCase = true) }
                                when (matches.size) {
                                    1 -> {
                                        Log.i(TAG, "configured name found; connecting")
                                        stopScan()
                                        selectedAddress = matches.single().address
                                        connectSelected()
                                    }
                                    in 2..Int.MAX_VALUE -> { Log.w(TAG, "configured name matched multiple devices"); fail(CyclingPowerStatus.AMBIGUOUS, retry = false) }
                                    else -> nameResolutionScheduled = false
                                }
                            }
                        }, 2_000L)
                    }
                }
            }
            override fun onScanFailed(errorCode: Int) = onMain {
                Log.w(TAG, "scan failed code=$errorCode")
                if (scan === this) fail(CyclingPowerStatus.FAILED, retry = selectedName != null)
            }
        }
        scan = callback
        try {
            val scanner = manager?.adapter?.bluetoothLeScanner
            if (scanner == null) {
                fail(CyclingPowerStatus.BLUETOOTH_UNAVAILABLE, retry = selectedName != null)
                return
            }
            val filters = mutableListOf(ScanFilter.Builder().setServiceUuid(ParcelUuid(SERVICE_UUID)).build())
            selectedName?.let { filters.add(ScanFilter.Builder().setDeviceName(it).build()) }
            lastScanStartedMs = SystemClock.elapsedRealtime()
            scanner.startScan(
                filters,
                ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build(), callback)
            handler.postDelayed({
                if (scan === callback) {
                    Log.i(TAG, "scan timed out powerAdvertisements=$powerAdvertisements nameMatches=$nameMatches")
                    if (selectedName != null) fail(CyclingPowerStatus.FAILED)
                    else { stopScan(); mutableStatus.value = CyclingPowerStatus.IDLE }
                }
            }, 15_000)
        } catch (_: SecurityException) {
            fail(CyclingPowerStatus.PERMISSION_REQUIRED, retry = false)
        } catch (_: IllegalStateException) {
            fail(CyclingPowerStatus.BLUETOOTH_UNAVAILABLE, retry = selectedName != null)
        }
    }

    fun connect(address: String, name: String? = null) = onMain {
        release()
        selectedAddress = address
        selectedName = name?.trim()?.takeIf { it.isNotEmpty() }
        retries = 0
        connectSelected()
    }

    private fun connectSelected() {
        val address = selectedAddress ?: return
        if (!checkAvailable()) {
            // Bluetooth may be turned back on while the workout remains active.
            if (mutableStatus.value == CyclingPowerStatus.BLUETOOTH_UNAVAILABLE) scheduleReconnect()
            return
        }
        if (!BluetoothAdapter.checkBluetoothAddress(address)) {
            fail(CyclingPowerStatus.FAILED, retry = false)
            return
        }
        val attempt = ++generation
        Log.i(TAG, "connecting to power meter")
        mutableStatus.value = CyclingPowerStatus.CONNECTING
        val callback = object : BluetoothGattCallback() {
            override fun onConnectionStateChange(link: BluetoothGatt, status: Int, newState: Int) = onMain {
                if (!current(link, attempt)) return@onMain
                Log.i(TAG, "connection state=$newState status=$status")
                if (status != BluetoothGatt.GATT_SUCCESS || newState == BluetoothProfile.STATE_DISCONNECTED) {
                    fail(CyclingPowerStatus.FAILED)
                } else if (newState == BluetoothProfile.STATE_CONNECTED) {
                    guarded { if (!link.discoverServices()) fail(CyclingPowerStatus.FAILED) }
                }
            }
            override fun onServicesDiscovered(link: BluetoothGatt, status: Int) = onMain {
                if (!current(link, attempt)) return@onMain
                Log.i(TAG, "service discovery status=$status")
                if (status != BluetoothGatt.GATT_SUCCESS) {
                    fail(CyclingPowerStatus.FAILED)
                    return@onMain
                }
                val characteristic = link.getService(SERVICE_UUID)?.getCharacteristic(MEASUREMENT_UUID)
                val descriptor = characteristic?.getDescriptor(CCCD_UUID)
                if (characteristic == null || descriptor == null ||
                    characteristic.properties and BluetoothGattCharacteristic.PROPERTY_NOTIFY == 0) {
                    fail(CyclingPowerStatus.UNSUPPORTED, retry = false)
                    return@onMain
                }
                guarded {
                    if (!link.setCharacteristicNotification(characteristic, true)) {
                        fail(CyclingPowerStatus.FAILED)
                    } else {
                        val queued = if (Build.VERSION.SDK_INT >= 33) {
                            link.writeDescriptor(descriptor, BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE) ==
                                BluetoothStatusCodes.SUCCESS
                        } else {
                            @Suppress("DEPRECATION")
                            descriptor.value = BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE
                            @Suppress("DEPRECATION")
                            link.writeDescriptor(descriptor)
                        }
                        if (!queued) fail(CyclingPowerStatus.FAILED)
                    }
                }
            }
            override fun onDescriptorWrite(link: BluetoothGatt, descriptor: BluetoothGattDescriptor, status: Int) = onMain {
                if (!current(link, attempt) || descriptor.uuid != CCCD_UUID) return@onMain
                Log.i(TAG, "power notification subscription status=$status")
                if (status != BluetoothGatt.GATT_SUCCESS) fail(CyclingPowerStatus.FAILED)
                else {
                    mutableStatus.value = CyclingPowerStatus.SUBSCRIBED
                    lastReadingMs = SystemClock.elapsedRealtime()
                    watchFreshness(link, attempt)
                    // Only one GATT operation may be in flight, so read after subscribing.
                    guarded {
                        link.getService(BATTERY_SERVICE_UUID)?.getCharacteristic(BATTERY_LEVEL_UUID)
                            ?.let(link::readCharacteristic)
                            ?: Log.i(TAG, "power meter has no battery service")
                    }
                }
            }
            // The platform forwards the newer callback here, so this covers every API level.
            @Deprecated("Legacy Android callback")
            override fun onCharacteristicRead(link: BluetoothGatt, characteristic: BluetoothGattCharacteristic,
                status: Int) {
                if (status != BluetoothGatt.GATT_SUCCESS || characteristic.uuid != BATTERY_LEVEL_UUID) return
                @Suppress("DEPRECATION")
                val level = characteristic.value?.firstOrNull()?.toInt() ?: return
                onMain { if (current(link, attempt)) mutableBattery.value = level.takeIf { it in 0..100 } }
            }
            override fun onCharacteristicChanged(link: BluetoothGatt, characteristic: BluetoothGattCharacteristic,
                value: ByteArray) {
                receive(link, characteristic.uuid, value.copyOf(), attempt)
            }
            @Deprecated("Legacy Android callback")
            override fun onCharacteristicChanged(link: BluetoothGatt, characteristic: BluetoothGattCharacteristic) {
                if (Build.VERSION.SDK_INT < 33) {
                    @Suppress("DEPRECATION")
                    receive(link, characteristic.uuid, characteristic.value?.copyOf() ?: return, attempt)
                }
            }
        }
        guarded {
            @Suppress("DEPRECATION")
            val link = manager?.adapter?.getRemoteDevice(address)
                ?.connectGatt(context, false, callback, BluetoothDevice.TRANSPORT_LE)
            gatt = link
            if (link == null) fail(CyclingPowerStatus.FAILED)
            else handler.postDelayed({
                if (current(link, attempt) && mutableStatus.value == CyclingPowerStatus.CONNECTING)
                    fail(CyclingPowerStatus.FAILED)
            }, 20_000)
        }
    }

    private fun receive(link: BluetoothGatt, uuid: UUID, bytes: ByteArray, attempt: Int) = onMain {
        if (!current(link, attempt) || uuid != MEASUREMENT_UUID ||
            mutableStatus.value !in setOf(CyclingPowerStatus.SUBSCRIBED, CyclingPowerStatus.STREAMING)) return@onMain
        val measurement = CyclingPowerMeasurement.decode(bytes) ?: return@onMain
        val now = SystemClock.elapsedRealtime()
        val sample = CyclingPowerReading(measurement, cadence.update(measurement, now),
            System.currentTimeMillis(), SystemClock.elapsedRealtimeNanos())
        lastReadingMs = now
        // A confirmed new sample establishes recovery; a later dropout starts a fresh backoff.
        retries = 0
        // Hold the last RPM only for the live display, never for recorded samples.
        // Only a new cadence measurement extends the deadline, even if watts keep arriving.
        if (sample.cadenceRpm != null) {
            handler.removeCallbacks(expireCadence)
            handler.postDelayed(expireCadence, 3_000L)
        }
        mutableReading.value = if (sample.cadenceRpm != null) sample
            else sample.copy(cadenceRpm = mutableReading.value?.cadenceRpm)
        if (mutableStatus.value != CyclingPowerStatus.STREAMING) Log.i(TAG, "receiving cycling power measurements")
        mutableStatus.value = CyclingPowerStatus.STREAMING
        onReading(sample)
    }

    private fun watchFreshness(link: BluetoothGatt, attempt: Int) {
        handler.postDelayed({
            if (current(link, attempt)) {
                if (SystemClock.elapsedRealtime() - lastReadingMs >= 15_000) fail(CyclingPowerStatus.FAILED)
                else watchFreshness(link, attempt)
            }
        }, 5_000)
    }

    private fun current(link: BluetoothGatt, attempt: Int) = generation == attempt && gatt === link
    private fun onMain(block: () -> Unit) {
        if (Looper.myLooper() == Looper.getMainLooper()) block() else handler.post(block)
    }
    private fun guarded(block: () -> Unit) {
        try { block() } catch (_: SecurityException) {
            fail(CyclingPowerStatus.PERMISSION_REQUIRED, retry = false)
        } catch (_: IllegalStateException) {
            fail(CyclingPowerStatus.BLUETOOTH_UNAVAILABLE, retry = false)
        }
    }
    private fun checkAvailable(): Boolean {
        if (missingPermissions(context).isNotEmpty()) {
            mutableStatus.value = CyclingPowerStatus.PERMISSION_REQUIRED
            return false
        }
        return try {
            (manager?.adapter?.isEnabled == true).also {
                if (!it) mutableStatus.value = CyclingPowerStatus.BLUETOOTH_UNAVAILABLE
            }
        } catch (_: SecurityException) {
            mutableStatus.value = CyclingPowerStatus.PERMISSION_REQUIRED
            false
        }
    }
    private fun fail(status: CyclingPowerStatus, retry: Boolean = true) {
        Log.w(TAG, "power connection stopped reason=$status retry=$retry")
        release()
        if (retry && (selectedAddress != null || selectedName != null)) {
            mutableStatus.value = CyclingPowerStatus.RETRYING
            scheduleReconnect()
        } else mutableStatus.value = status
    }

    /** Keep trying while the owner holds the source, without unbounded retry frequency. */
    private fun scheduleReconnect() {
        retries = (retries + 1).coerceAtMost(6)
        val token = generation
        handler.postDelayed({
            if (token == generation) {
                if (selectedName != null && (selectedAddress == null || retries >= 3)) {
                    selectedAddress = null
                    startScan()
                } else connectSelected()
            }
        }, retries * 5_000L)
    }
    private fun stopScan() {
        val callback = scan
        scan = null
        if (callback != null) {
            try { manager?.adapter?.bluetoothLeScanner?.stopScan(callback) }
            catch (_: SecurityException) { }
            catch (_: IllegalStateException) { }
        }
    }
    private fun release() {
        generation++
        stopScan()
        val old = gatt
        gatt = null
        try { old?.disconnect() } catch (_: SecurityException) { }
        try { old?.close() } catch (_: SecurityException) { }
        cadence.reset()
        handler.removeCallbacks(expireCadence)
        mutableReading.value = null
        mutableBattery.value = null
    }
    fun close() = onMain {
        selectedAddress = null
        selectedName = null
        release()
        handler.removeCallbacksAndMessages(null)
        mutableStatus.value = CyclingPowerStatus.IDLE
    }

    companion object {
        private const val TAG = "CyclingPower"
        val SERVICE_UUID: UUID = UUID.fromString("00001818-0000-1000-8000-00805f9b34fb")
        val MEASUREMENT_UUID: UUID = UUID.fromString("00002a63-0000-1000-8000-00805f9b34fb")
        private val BATTERY_SERVICE_UUID: UUID = UUID.fromString("0000180f-0000-1000-8000-00805f9b34fb")
        private val BATTERY_LEVEL_UUID: UUID = UUID.fromString("00002a19-0000-1000-8000-00805f9b34fb")
        private val CCCD_UUID: UUID = UUID.fromString("00002902-0000-1000-8000-00805f9b34fb")
        fun missingPermissions(context: Context): List<String> =
            (if (Build.VERSION.SDK_INT >= 31) listOf(Manifest.permission.BLUETOOTH_SCAN,
                Manifest.permission.BLUETOOTH_CONNECT) else listOf(Manifest.permission.ACCESS_FINE_LOCATION))
                .filter { ContextCompat.checkSelfPermission(context, it) != PackageManager.PERMISSION_GRANTED }
    }
}
