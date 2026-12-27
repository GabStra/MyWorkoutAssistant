package com.gabstra.myworkoutassistant.data

import android.Manifest
import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothGattConnectionSettings
import android.bluetooth.BluetoothGattDescriptor
import android.bluetooth.BluetoothGattService
import android.bluetooth.BluetoothManager
import android.bluetooth.le.BluetoothLeScanner
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.util.Log
import androidx.annotation.RequiresApi
import androidx.core.content.ContextCompat
import androidx.core.util.size
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.shared.ExternalHeartRateConfig
import com.gabstra.myworkoutassistant.shared.HeartRateSource
import com.gabstra.myworkoutassistant.shared.WhoopHeartRateConfig
import io.reactivex.rxjava3.core.BackpressureStrategy
import io.reactivex.rxjava3.core.Flowable
import io.reactivex.rxjava3.core.FlowableEmitter
import io.reactivex.rxjava3.disposables.Disposable
import java.util.UUID
import java.util.concurrent.atomic.AtomicLong

class WhoopHeartRateViewModel : BaseExternalHeartRateViewModel(HeartRateSource.WHOOP_BLE) {
    private var whoopStreamDisposable: Disposable? = null
    private var whoopClient: WhoopBleClient? = null
    // Invalidates callbacks and emissions from clients released by a newer attempt.
    private val whoopAttemptId = AtomicLong(0L)

    override fun hasUsableConfig(config: ExternalHeartRateConfig?): Boolean =
        config is WhoopHeartRateConfig &&
            (!config.deviceId.isNullOrBlank() || !config.displayName.isNullOrBlank())

    override fun connectToConfiguredDevice(config: ExternalHeartRateConfig) {
        val whoopConfig = config as? WhoopHeartRateConfig ?: run {
            publishConnectionState(
                ExternalHeartRateConnectionState.MissingConfiguration(
                    source = source,
                    message = hrMessage(
                        R.string.wear_hr_configure_source_first,
                        source.displayName()
                    )
                )
            )
            return
        }

        val context = applicationContext ?: return
        stopWhoopStreaming()
        val attemptId = whoopAttemptId.incrementAndGet()
        publishConnectionState(
            ExternalHeartRateConnectionState.Connecting(
                source = source,
                message = context.getString(R.string.wear_hr_connecting_whoop)
            )
        )

        val client = WhoopBleClient(
            context = context,
            config = whoopConfig,
            onStateChange = { state ->
                if (shouldPublishWhoopState(attemptId, whoopAttemptId.get(), isSessionSkipped)) {
                    publishConnectionState(state)
                    if (state is ExternalHeartRateConnectionState.Connected ||
                        state is ExternalHeartRateConnectionState.Streaming
                    ) {
                        markConnectedThisSession()
                    }
                }
            },
            onBatteryPercent = { percent ->
                if (shouldPublishWhoopState(attemptId, whoopAttemptId.get(), isSessionSkipped)) {
                    publishBatteryPercent(percent)
                }
            },
            onRrIntervals = { rr ->
                if (shouldPublishWhoopState(attemptId, whoopAttemptId.get(), isSessionSkipped)) {
                    publishRrIntervals(rr)
                }
            },
        )
        whoopClient = client
        whoopStreamDisposable = client.bpmStream(whoopConfig.deviceId.orEmpty())
            // BLE callbacks are delivered on the main looper; keep setup and teardown on the
            // same thread so callback identity checks cannot race a pending assignment.
            .subscribeOn(io.reactivex.rxjava3.android.schedulers.AndroidSchedulers.mainThread())
            .observeOn(io.reactivex.rxjava3.android.schedulers.AndroidSchedulers.mainThread())
            .subscribe(
                { bpm ->
                    if (attemptId != whoopAttemptId.get()) {
                        return@subscribe
                    }
                    publishHeartRate(bpm)
                    publishConnectionState(
                        ExternalHeartRateConnectionState.Streaming(
                            source = source,
                            message = context.getString(R.string.wear_hr_streaming_whoop),
                            deviceLabel = whoopConfig.displayName ?: whoopConfig.deviceId
                        )
                    )
                    markConnectedThisSession()
                },
                { error ->
                    if (attemptId != whoopAttemptId.get()) {
                        return@subscribe
                    }
                    Log.e("WhoopHeartRateViewModel", "WHOOP streaming error", error)
                    publishHeartRate(null)
                    if (!isSessionSkipped) {
                        publishConnectionState(
                            ExternalHeartRateConnectionState.Error(
                                source = source,
                                message = error.message ?: context.getString(
                                    R.string.wear_hr_couldnt_connect_whoop
                                )
                            )
                        )
                    }
                }
            )
    }

    override fun releaseDeviceResources() {
        publishHeartRate(null)
        stopWhoopStreaming()
    }

    private fun stopWhoopStreaming() {
        whoopAttemptId.incrementAndGet()
        whoopStreamDisposable?.dispose()
        whoopStreamDisposable = null
        whoopClient?.cleanup()
        whoopClient = null
    }
}

/** Keeps state from a released client out of a newer connection attempt. */
internal fun shouldPublishWhoopState(
    attemptId: Long,
    currentAttemptId: Long,
    isSessionSkipped: Boolean,
): Boolean = attemptId == currentAttemptId && !isSessionSkipped

/** An intentional release must never surface a disconnect as a user-visible error. */
internal fun shouldReportWhoopDisconnectError(manualDisconnect: Boolean): Boolean = !manualDisconnect

interface HrBpmSource {
    fun bpmStream(deviceId: String): Flowable<Int>
}

/**
 * Owns the identity of the GATT connection and scan callback that may still affect a WHOOP
 * client. Closing the lifecycle is permanent, so callbacks queued after an intentional release
 * cannot disconnect, reconnect or clean up a newer connection owned by the same client.
 */
internal class WhoopBleLifecycle {
    @Volatile
    private var closed = false
    @Volatile
    private var gattToken: Any? = null
    @Volatile
    private var scanToken: Any? = null

    val isClosed: Boolean
        get() = closed

    @Synchronized
    fun attachGatt(token: Any): Boolean {
        if (closed) return false
        gattToken = token
        return true
    }

    fun isGattCurrent(token: Any): Boolean = !closed && gattToken === token

    @Synchronized
    fun detachGatt(token: Any): Boolean {
        if (gattToken !== token) return false
        gattToken = null
        return true
    }

    @Synchronized
    fun attachScan(token: Any): Boolean {
        if (closed) return false
        scanToken = token
        return true
    }

    fun isScanCurrent(token: Any): Boolean = !closed && scanToken === token

    @Synchronized
    fun detachScan(token: Any): Boolean {
        if (scanToken !== token) return false
        scanToken = null
        return true
    }

    /** Returns true only for the first close, so cleanup remains idempotent. */
    @Synchronized
    fun close(): Boolean {
        if (closed) return false
        closed = true
        gattToken = null
        scanToken = null
        return true
    }
}

private class WhoopBleClient(
    private val context: Context,
    private val config: WhoopHeartRateConfig,
    private val onStateChange: (ExternalHeartRateConnectionState) -> Unit,
    private val onRrIntervals: (List<Int>) -> Unit,
    private val onBatteryPercent: (Int) -> Unit = {},
) : HrBpmSource {
    companion object {
        private const val TAG = "WhoopBleClient"
        private const val GATT_CONNECTION_SETTINGS_API = 37
        private val BATTERY_SERVICE_UUID: UUID = UUID.fromString("0000180F-0000-1000-8000-00805F9B34FB")
        private val BATTERY_LEVEL_UUID: UUID = UUID.fromString("00002A19-0000-1000-8000-00805F9B34FB")
        private val HEART_RATE_SERVICE_UUID =
            UUID.fromString("0000180D-0000-1000-8000-00805F9B34FB")
        private val HEART_RATE_MEASUREMENT_UUID =
            UUID.fromString("00002A37-0000-1000-8000-00805F9B34FB")
        private val CLIENT_CHARACTERISTIC_CONFIG_UUID =
            UUID.fromString("00002902-0000-1000-8000-00805F9B34FB")
        private const val SCAN_TIMEOUT_MS = 10_000L
        private const val CACHED_ADDRESS_TIMEOUT_MS = 3_000L
        private const val PREF_LAST_ADDRESS = "last_address"
        // BuildConfig generation is disabled for this module; keep per-sample logging off in
        // every build. Flip locally only when diagnosing the heart-rate stream.
        private const val LOG_HEART_RATE_SAMPLES = false
    }

    private val handler = Handler(Looper.getMainLooper())
    private val prefs = context.getSharedPreferences("whoop_ble", Context.MODE_PRIVATE)
    private val lifecycle = WhoopBleLifecycle()
    @Volatile
    private var scanCallback: ScanCallback? = null
    @Volatile
    private var scanTimeout: Runnable? = null
    @Volatile
    private var bluetoothGatt: BluetoothGatt? = null
    @Volatile
    private var flowEmitter: FlowableEmitter<Int>? = null
    @Volatile
    private var manualDisconnect = false
    private var linkEstablished = false
    private var usingCachedAddress = false
    private var cachedAddressFallback: Runnable? = null
    private val loggedScanDeviceAddresses = mutableSetOf<String>()
    // Bluetooth names/addresses are fixed for a connection; resolve the label once per GATT.
    private var cachedLabelGatt: BluetoothGatt? = null
    private var cachedLabelValue: String? = null

    private fun hasPermission(permission: String): Boolean =
        ContextCompat.checkSelfPermission(context, permission) == PackageManager.PERMISSION_GRANTED

    private fun hasBluetoothScanPermission(): Boolean {
        return hasPermission(Manifest.permission.BLUETOOTH_SCAN)
    }

    private fun hasBluetoothConnectPermission(): Boolean {
        return hasPermission(Manifest.permission.BLUETOOTH_CONNECT)
    }

    private fun ensureBluetoothScanPermission(): Boolean {
        if (hasBluetoothScanPermission()) return true
        failTerminal(context.getString(R.string.wear_hr_bluetooth_scan_permission))
        return false
    }

    private fun ensureBluetoothConnectPermission(): Boolean {
        if (hasBluetoothConnectPermission()) return true
        failTerminal(context.getString(R.string.wear_hr_bluetooth_connect_permission))
        return false
    }

    private fun configuredDeviceLabel(): String {
        return config.displayName?.trim()?.takeIf { it.isNotEmpty() }
            ?: context.getString(R.string.wear_hr_your_whoop)
    }

    @SuppressLint("MissingPermission")
    private fun bluetoothDeviceAddress(device: BluetoothDevice): String = device.address

    @SuppressLint("MissingPermission")
    private fun bluetoothDeviceName(device: BluetoothDevice): String? = device.name

    private fun deviceAddressOrUnknown(device: BluetoothDevice): String {
        val configuredAddress = config.deviceId?.trim().orEmpty()
        return if (hasBluetoothConnectPermission()) {
            bluetoothDeviceAddress(device)
        } else {
            configuredAddress.ifBlank { "<unknown>" }
        }
    }

    private fun deviceNameOrNull(device: BluetoothDevice): String? {
        return if (hasBluetoothConnectPermission()) {
            bluetoothDeviceName(device)
        } else {
            config.displayName?.trim()?.takeIf { it.isNotEmpty() }
        }
    }

    private fun deviceLabel(device: BluetoothDevice): String = deviceNameOrNull(device) ?: configuredDeviceLabel()

    @SuppressLint("MissingPermission")
    private fun gattDeviceAddress(gatt: BluetoothGatt): String = gatt.device.address

    @SuppressLint("MissingPermission")
    private fun gattDeviceName(gatt: BluetoothGatt): String? = gatt.device.name

    private fun gattAddressOrUnknown(gatt: BluetoothGatt): String {
        val configuredAddress = config.deviceId?.trim().orEmpty()
        return if (hasBluetoothConnectPermission()) {
            gattDeviceAddress(gatt)
        } else {
            configuredAddress.ifBlank { "<unknown>" }
        }
    }

    private fun gattLabel(gatt: BluetoothGatt): String {
        cachedLabelValue?.let { cached ->
            if (cachedLabelGatt === gatt) return cached
        }

        val label = if (!hasBluetoothConnectPermission()) {
            config.displayName?.trim()?.takeIf { it.isNotEmpty() }
                ?: config.deviceId?.trim()?.takeIf { it.isNotEmpty() }
                ?: context.getString(R.string.wear_hr_your_whoop)
        } else {
            gattDeviceName(gatt) ?: gattDeviceAddress(gatt)
        }
        cachedLabelGatt = gatt
        cachedLabelValue = label
        return label
    }

    @SuppressLint("MissingPermission")
    private fun disconnectGattQuietly(gatt: BluetoothGatt) {
        runCatching { gatt.disconnect() }
        runCatching { gatt.close() }
    }

    @SuppressLint("MissingPermission")
    private fun startScan(
        scanner: BluetoothLeScanner,
        settings: ScanSettings,
        callback: ScanCallback,
    ) {
        scanner.startScan(emptyList<ScanFilter>(), settings, callback)
    }

    @SuppressLint("MissingPermission")
    private fun stopScan(
        scanner: BluetoothLeScanner?,
        callback: ScanCallback,
    ) {
        scanner?.stopScan(callback)
    }

    @SuppressLint("MissingPermission")
    private fun connectGatt(device: BluetoothDevice): BluetoothGatt? {
        return if (Build.VERSION.SDK_INT >= GATT_CONNECTION_SETTINGS_API) {
            connectGattWithConnectionSettings(device)
        } else {
            connectGattLegacy(device)
        }
    }

    @RequiresApi(GATT_CONNECTION_SETTINGS_API)
    @SuppressLint("MissingPermission")
    private fun connectGattWithConnectionSettings(device: BluetoothDevice): BluetoothGatt? {
        val settings = BluetoothGattConnectionSettings.Builder()
            .setAutoConnectEnabled(false)
            .setTransport(BluetoothDevice.TRANSPORT_LE)
            .build()
        return device.connectGatt(settings, context.mainExecutor, gattCallback)
    }

    @Suppress("DEPRECATION")
    @SuppressLint("MissingPermission")
    private fun connectGattLegacy(device: BluetoothDevice): BluetoothGatt? {
        return device.connectGatt(
            context,
            false,
            gattCallback,
            BluetoothDevice.TRANSPORT_LE,
            BluetoothDevice.PHY_LE_1M_MASK,
            handler
        )
    }

    @SuppressLint("MissingPermission")
    private fun setCharacteristicNotification(
        gatt: BluetoothGatt,
        characteristic: BluetoothGattCharacteristic,
        enabled: Boolean,
    ): Boolean = gatt.setCharacteristicNotification(characteristic, enabled)

    @SuppressLint("MissingPermission")
    private fun writeDescriptor(
        gatt: BluetoothGatt,
        descriptor: BluetoothGattDescriptor,
    ) {
        gatt.writeDescriptor(
            descriptor,
            BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE
        )
    }

    @SuppressLint("MissingPermission")
    private fun discoverServices(gatt: BluetoothGatt) {
        gatt.discoverServices()
    }

    override fun bpmStream(deviceId: String): Flowable<Int> {
        return Flowable.create({ emitter ->
            if (lifecycle.isClosed) {
                emitter.tryOnError(IllegalStateException("WHOOP client is closed"))
                return@create
            }
            flowEmitter = emitter
            manualDisconnect = false
            emitter.setCancellable { cleanup() }
            connectOrScan()
        }, BackpressureStrategy.LATEST)
    }

    fun cleanup() {
        // Mark the disconnect intentional before touching GATT: any callback already queued by
        // the BLE stack must not be reported as a user-visible connection error.
        manualDisconnect = true
        if (!lifecycle.close()) return
        stopScan()
        scanTimeout?.let { handler.removeCallbacks(it) }
        scanTimeout = null
        handler.removeCallbacksAndMessages(null)
        cachedAddressFallback = null
        linkEstablished = false
        usingCachedAddress = false
        val gatt = bluetoothGatt
        bluetoothGatt = null
        gatt?.let {
            if (hasBluetoothConnectPermission()) {
                disconnectGattQuietly(it)
            }
        }
        flowEmitter = null
    }

    /** True only while [gatt] is the connection this client is still allowed to mutate. */
    private fun isCurrentGatt(gatt: BluetoothGatt): Boolean =
        bluetoothGatt === gatt && lifecycle.isGattCurrent(gatt)

    private fun clearActiveGatt(gatt: BluetoothGatt) {
        if (bluetoothGatt === gatt) {
            bluetoothGatt = null
        }
        lifecycle.detachGatt(gatt)
    }

    private fun connectOrScan() {
        val bluetoothManager = context.getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager
        val adapter = bluetoothManager?.adapter
        if (adapter == null) {
            failTerminal(context.getString(R.string.wear_hr_bluetooth_unavailable_watch))
            return
        }
        if (!adapter.isEnabled) {
            failTerminal(context.getString(R.string.wear_hr_bluetooth_off))
            return
        }

        linkEstablished = false
        usingCachedAddress = false

        val explicitDeviceId = config.deviceId?.trim().orEmpty()
        if (explicitDeviceId.isNotEmpty()) {
            val device = runCatching { adapter.getRemoteDevice(explicitDeviceId) }.getOrNull()
            if (device != null) {
                connectToGatt(device)
                return
            }
        }

        if (!ensureBluetoothScanPermission() || !ensureBluetoothConnectPermission()) {
            return
        }

        val scanner = adapter.bluetoothLeScanner
        if (scanner == null) {
            failTerminal(context.getString(R.string.wear_hr_ble_scanning_unavailable))
            return
        }

        // Remembering the address skips the advertising wait (seconds) on later connects.
        // If the strap no longer answers there, fall back to a scan and forget the address.
        val cachedAddress = prefs.getString(PREF_LAST_ADDRESS, null)?.trim().orEmpty()
        if (explicitDeviceId.isEmpty() && cachedAddress.isNotEmpty()) {
            val device = runCatching { adapter.getRemoteDevice(cachedAddress) }.getOrNull()
            if (device != null) {
                Log.d(TAG, "Trying remembered WHOOP address $cachedAddress before scanning")
                usingCachedAddress = true
                val gatt = connectToGatt(device) ?: return
                val fallback = Runnable {
                    cachedAddressFallback = null
                    if (lifecycle.isClosed || linkEstablished || !isCurrentGatt(gatt)) {
                        return@Runnable
                    }
                    Log.d(TAG, "Remembered WHOOP address did not answer; clearing it and scanning")
                    prefs.edit().remove(PREF_LAST_ADDRESS).apply()
                    usingCachedAddress = false
                    clearActiveGatt(gatt)
                    if (hasBluetoothConnectPermission()) disconnectGattQuietly(gatt)
                    scanForWhoop(adapter, scanner)
                }
                cachedAddressFallback = fallback
                handler.postDelayed(fallback, CACHED_ADDRESS_TIMEOUT_MS)
                if (linkEstablished || lifecycle.isClosed) {
                    handler.removeCallbacks(fallback)
                    cachedAddressFallback = null
                }
                return
            }
        }

        scanForWhoop(adapter, scanner)
    }

    private fun scanForWhoop(adapter: BluetoothAdapter, scanner: BluetoothLeScanner) {
        if (lifecycle.isClosed) return
        usingCachedAddress = false
        loggedScanDeviceAddresses.clear()
        Log.d(
            TAG,
            "Starting WHOOP scan. expectedAddress=${config.deviceId?.trim().orEmpty().ifBlank { "<none>" }}, " +
                "expectedName=${config.displayName?.trim().orEmpty().ifBlank { "<none>" }}, " +
                "timeoutMs=$SCAN_TIMEOUT_MS"
        )

        onStateChange(
            ExternalHeartRateConnectionState.Connecting(
                source = HeartRateSource.WHOOP_BLE,
                message = context.getString(R.string.wear_hr_scanning_whoop)
            )
        )

        val callback = object : ScanCallback() {
            override fun onScanResult(callbackType: Int, result: ScanResult) {
                if (!lifecycle.isScanCurrent(this)) return
                if (!ensureBluetoothScanPermission() || !ensureBluetoothConnectPermission()) {
                    return
                }
                val didMatch = matchesDevice(result)
                logDiscoveredDevice(result, didMatch)
                if (!didMatch) return
                val address = deviceAddressOrUnknown(result.device)
                Log.d(
                    TAG,
                    "WHOOP scan matched device $address; stopping scan and connecting"
                )
                if (address.isNotBlank() && address != "<unknown>") {
                    prefs.edit().putString(PREF_LAST_ADDRESS, address).apply()
                }
                stopScan()
                connectToGatt(result.device)
            }

            override fun onScanFailed(errorCode: Int) {
                if (!lifecycle.isScanCurrent(this)) return
                Log.e(TAG, "WHOOP scan failed with errorCode=$errorCode")
                failTerminal(
                    context.getString(R.string.wear_hr_whoop_scan_failed, errorCode)
                )
            }
        }
        scanCallback = callback
        if (!lifecycle.attachScan(callback)) {
            scanCallback = null
            return
        }

        val settings = ScanSettings.Builder()
            .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY)
            .build()

        startScan(scanner, settings, callback)
        val timeout = Runnable {
            scanTimeout = null
            if (lifecycle.isScanCurrent(callback)) {
                Log.d(TAG, "WHOOP scan timed out after ${SCAN_TIMEOUT_MS}ms without a match")
                stopScan()
                failTerminal(context.getString(R.string.wear_hr_couldnt_find_whoop))
            }
        }
        scanTimeout = timeout
        handler.postDelayed(timeout, SCAN_TIMEOUT_MS)
    }

    private fun matchesDevice(result: ScanResult): Boolean {
        val device = result.device
        if (!hasBluetoothConnectPermission()) {
            return false
        }
        val deviceName = result.scanRecord?.deviceName ?: deviceNameOrNull(device)
        val explicitDeviceId = config.deviceId?.trim().orEmpty()
        if (explicitDeviceId.isNotEmpty()) {
            return deviceAddressOrUnknown(device).equals(explicitDeviceId, ignoreCase = true)
        }

        val preferredName = config.displayName?.trim().orEmpty()
        if (preferredName.isNotEmpty()) {
            return deviceName?.contains(preferredName, ignoreCase = true) == true
        }

        return deviceName?.contains("WHOOP", ignoreCase = true) == true
    }

    private fun logDiscoveredDevice(result: ScanResult, didMatch: Boolean) {
        val device = result.device
        val address = deviceAddressOrUnknown(device)
        if (!loggedScanDeviceAddresses.add(address)) {
            return
        }

        val advertisedName = result.scanRecord?.deviceName
        val deviceName = deviceNameOrNull(device)
        val serviceUuids = result.scanRecord?.serviceUuids
            ?.joinToString(prefix = "[", postfix = "]") { it.uuid.toString() }
            ?: "[]"
        val manufacturerDataKeys = result.scanRecord?.manufacturerSpecificData
            ?.let { data -> (0 until data.size).joinToString(prefix = "[", postfix = "]") { index -> data.keyAt(index).toString() } }
            ?: "[]"
        val configuredAddress = config.deviceId?.trim().orEmpty()
        val configuredName = config.displayName?.trim().orEmpty()
        val addressMatches = configuredAddress.isNotEmpty() &&
            address.equals(configuredAddress, ignoreCase = true)
        val advertisedNameMatches = configuredName.isNotEmpty() &&
            (advertisedName?.contains(configuredName, ignoreCase = true) == true)
        val deviceNameMatches = configuredName.isNotEmpty() &&
            (deviceName?.contains(configuredName, ignoreCase = true) == true)
        val defaultWhoopNameMatch = configuredName.isBlank() &&
            configuredAddress.isBlank() &&
            listOfNotNull(advertisedName, deviceName).any { it.contains("WHOOP", ignoreCase = true) }
        val advertisesHeartRateService = result.scanRecord?.serviceUuids?.any {
            it.uuid == HEART_RATE_SERVICE_UUID
        } == true

        Log.d(
            TAG,
            "WHOOP scan saw device: address=$address, advertisedName=${advertisedName ?: "<none>"}, " +
                "deviceName=${deviceName ?: "<none>"}, rssi=${result.rssi}, " +
                "advertisesHeartRateService=$advertisesHeartRateService, serviceUuids=$serviceUuids, " +
                "manufacturerIds=$manufacturerDataKeys, addressMatches=$addressMatches, " +
                "advertisedNameMatches=$advertisedNameMatches, deviceNameMatches=$deviceNameMatches, " +
                "defaultWhoopNameMatch=$defaultWhoopNameMatch, matched=$didMatch"
        )
    }

    private fun connectToGatt(device: BluetoothDevice): BluetoothGatt? {
        if (lifecycle.isClosed) return null
        if (!ensureBluetoothConnectPermission()) {
            return null
        }

        val address = deviceAddressOrUnknown(device)
        val name = deviceNameOrNull(device)
        val label = deviceLabel(device)
        Log.d(
            TAG,
            "Connecting to GATT device address=$address, name=${name ?: "<none>"}"
        )
        onStateChange(
            ExternalHeartRateConnectionState.Connecting(
                source = HeartRateSource.WHOOP_BLE,
                message = context.getString(R.string.wear_hr_connecting_label, label)
            )
        )
        bluetoothGatt?.let { existing ->
            Log.w(TAG, "Replacing an existing GATT connection before reconnecting")
            clearActiveGatt(existing)
            if (hasBluetoothConnectPermission()) disconnectGattQuietly(existing)
        }
        val gatt = connectGatt(device)
        if (gatt == null) {
            failTerminal(context.getString(R.string.wear_hr_couldnt_connect_label, label))
            return null
        }
        bluetoothGatt = gatt
        if (!lifecycle.attachGatt(gatt)) {
            bluetoothGatt = null
            disconnectGattQuietly(gatt)
            return null
        }
        return gatt
    }

    private fun stopScan() {
        val bluetoothManager = context.getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager
        val adapter = bluetoothManager?.adapter
        val scanner: BluetoothLeScanner? = adapter?.bluetoothLeScanner
        scanCallback?.let { callback ->
            Log.d(TAG, "Stopping WHOOP BLE scan")
            // Clear identity before the platform call so a re-entrant scan result is ignored.
            scanCallback = null
            lifecycle.detachScan(callback)
            if (hasBluetoothScanPermission()) {
                runCatching { stopScan(scanner, callback) }
            }
        }
        scanTimeout?.let { handler.removeCallbacks(it) }
        scanTimeout = null
    }

    private fun failTerminal(message: String) {
        if (lifecycle.isClosed) return
        Log.e(TAG, "WHOOP terminal failure: $message")
        onStateChange(
            ExternalHeartRateConnectionState.Error(
                source = HeartRateSource.WHOOP_BLE,
                message = message
            )
        )
        flowEmitter?.tryOnError(IllegalStateException(message))
        cleanup()
    }

    private fun enableNotifications(
        gatt: BluetoothGatt,
        characteristic: BluetoothGattCharacteristic,
    ) {
        if (!ensureBluetoothConnectPermission()) {
            return
        }

        if (!setCharacteristicNotification(gatt, characteristic, true)) {
            failTerminal(context.getString(R.string.wear_hr_couldnt_subscribe_whoop))
            return
        }

        val descriptor = characteristic.getDescriptor(CLIENT_CHARACTERISTIC_CONFIG_UUID)
        if (descriptor == null) {
            // Subscribed, but don't claim streaming until the strap actually sends a sample.
            onStateChange(
                ExternalHeartRateConnectionState.Connected(
                    source = HeartRateSource.WHOOP_BLE,
                    message = context.getString(R.string.wear_hr_connected_enable_broadcast),
                    deviceLabel = config.displayName ?: config.deviceId
                )
            )
            return
        }

        writeDescriptor(gatt, descriptor)
    }

    /** RR intervals are present when bit 0x10 is set; each is uint16 LE in 1/1024 s. */
    private fun parseRrIntervals(value: ByteArray): List<Int> {
        if (value.size < 2) return emptyList()
        val flags = value[0].toInt() and 0xFF
        if (flags and 0x10 == 0) return emptyList()
        var offset = if (flags and 0x01 != 0) 3 else 2
        val intervals = ArrayList<Int>()
        while (offset + 1 < value.size) {
            val raw = (value[offset].toInt() and 0xFF) or
                ((value[offset + 1].toInt() and 0xFF) shl 8)
            intervals.add((raw * 1000) / 1024)
            offset += 2
        }
        return intervals
    }

    private fun parseHeartRate(value: ByteArray): Int? {
        if (value.size < 2) return null
        val flags = value[0].toInt() and 0xFF
        val isUInt16 = flags and 0x01 != 0
        return if (isUInt16) {
            if (value.size < 3) null
            else (value[1].toInt() and 0xFF) or ((value[2].toInt() and 0xFF) shl 8)
        } else {
            value[1].toInt() and 0xFF
        }
    }

    private val gattCallback = object : BluetoothGattCallback() {
        override fun onConnectionStateChange(gatt: BluetoothGatt, status: Int, newState: Int) {
            if (!isCurrentGatt(gatt)) {
                Log.d(TAG, "Ignoring stale GATT connection callback: status=$status, newState=$newState")
                return
            }
            if (!hasBluetoothConnectPermission()) {
                failTerminal(
                    context.getString(R.string.wear_hr_bluetooth_connect_permission_removed)
                )
                return
            }

            Log.d(
                TAG,
                "GATT connection state changed: address=${gattAddressOrUnknown(gatt)}, " +
                    "name=${gattDeviceName(gatt) ?: "<none>"}, status=$status, newState=$newState"
            )
            if (status != BluetoothGatt.GATT_SUCCESS && newState != BluetoothGatt.STATE_CONNECTED) {
                // A remembered address that no longer answers must not be retried next time.
                if (usingCachedAddress && !linkEstablished) {
                    prefs.edit().remove(PREF_LAST_ADDRESS).apply()
                }
                if (shouldReportWhoopDisconnectError(manualDisconnect)) {
                    failTerminal(
                        context.getString(R.string.wear_hr_whoop_connection_failed, status)
                    )
                }
                return
            }

            when (newState) {
                BluetoothGatt.STATE_CONNECTED -> {
                    linkEstablished = true
                    // Shortest connection interval the strap accepts: less notification latency.
                    try {
                        gatt.requestConnectionPriority(BluetoothGatt.CONNECTION_PRIORITY_HIGH)
                    } catch (exception: SecurityException) {
                        Log.w(TAG, "Bluetooth permission revoked while setting connection priority", exception)
                    }
                    cachedAddressFallback?.let { handler.removeCallbacks(it) }
                    cachedAddressFallback = null
                    val label = gattLabel(gatt)
                    onStateChange(
                        ExternalHeartRateConnectionState.Connected(
                            source = HeartRateSource.WHOOP_BLE,
                            message = context.getString(
                                R.string.wear_hr_connected_label,
                                label
                            ),
                            deviceLabel = label
                        )
                    )
                    discoverServices(gatt)
                }

                BluetoothGatt.STATE_DISCONNECTED -> {
                    clearActiveGatt(gatt)
                    disconnectGattQuietly(gatt)
                    if (shouldReportWhoopDisconnectError(manualDisconnect)) {
                        onStateChange(
                            ExternalHeartRateConnectionState.Error(
                                source = HeartRateSource.WHOOP_BLE,
                                message = context.getString(
                                    R.string.wear_hr_disconnected_label,
                                    gattLabel(gatt)
                                )
                            )
                        )
                    }
                }
            }
        }

        override fun onServicesDiscovered(gatt: BluetoothGatt, status: Int) {
            if (!isCurrentGatt(gatt)) {
                Log.d(TAG, "Ignoring stale GATT services callback: status=$status")
                return
            }
            if (!hasBluetoothConnectPermission()) {
                failTerminal(
                    context.getString(R.string.wear_hr_bluetooth_connect_permission_removed)
                )
                return
            }

            val discoveredServiceUuids = gatt.services.joinToString(prefix = "[", postfix = "]") {
                it.uuid.toString()
            }
            Log.d(
                TAG,
                "WHOOP services discovered: address=${gattAddressOrUnknown(gatt)}, " +
                    "status=$status, services=$discoveredServiceUuids"
            )
            if (status != BluetoothGatt.GATT_SUCCESS) {
                failTerminal(context.getString(R.string.wear_hr_couldnt_discover_services))
                return
            }
            val service: BluetoothGattService? = gatt.getService(HEART_RATE_SERVICE_UUID)
            val characteristic = service?.getCharacteristic(HEART_RATE_MEASUREMENT_UUID)
            if (characteristic == null) {
                failTerminal(context.getString(R.string.wear_hr_service_unavailable))
                return
            }
            enableNotifications(gatt, characteristic)
        }

        override fun onDescriptorWrite(
            gatt: BluetoothGatt,
            descriptor: BluetoothGattDescriptor,
            status: Int,
        ) {
            if (!isCurrentGatt(gatt)) {
                Log.d(TAG, "Ignoring stale GATT descriptor callback: status=$status")
                return
            }
            if (!hasBluetoothConnectPermission()) {
                failTerminal(
                    context.getString(R.string.wear_hr_bluetooth_connect_permission_removed)
                )
                return
            }

            Log.d(
                TAG,
                "WHOOP descriptor write completed: address=${gattAddressOrUnknown(gatt)}, " +
                    "descriptor=${descriptor.uuid}, status=$status"
            )
            if (status != BluetoothGatt.GATT_SUCCESS) {
                failTerminal(context.getString(R.string.wear_hr_couldnt_enable_notifications))
                return
            }
            // Subscribed, but don't claim streaming until the strap actually sends a sample.
            onStateChange(
                ExternalHeartRateConnectionState.Connected(
                    source = HeartRateSource.WHOOP_BLE,
                    message = context.getString(R.string.wear_hr_connected_enable_broadcast),
                    deviceLabel = gattLabel(gatt)
                )
            )
            // One GATT operation at a time, so the battery is read after subscribing.
            gatt.getService(BATTERY_SERVICE_UUID)?.getCharacteristic(BATTERY_LEVEL_UUID)
                ?.let(gatt::readCharacteristic)
        }

        @Suppress("DEPRECATION", "OVERRIDE_DEPRECATION")
        override fun onCharacteristicRead(
            gatt: BluetoothGatt,
            characteristic: BluetoothGattCharacteristic,
            status: Int,
        ) {
            if (!isCurrentGatt(gatt) || status != BluetoothGatt.GATT_SUCCESS) return
            if (characteristic.uuid != BATTERY_LEVEL_UUID) return
            characteristic.value?.firstOrNull()?.let { onBatteryPercent(it.toInt()) }
        }

        @Suppress("DEPRECATION", "OVERRIDE_DEPRECATION")
        override fun onCharacteristicChanged(
            gatt: BluetoothGatt,
            characteristic: BluetoothGattCharacteristic,
        ) {
            if (!isCurrentGatt(gatt)) return
            if (!hasBluetoothConnectPermission()) {
                failTerminal(
                    context.getString(R.string.wear_hr_bluetooth_connect_permission_removed)
                )
                return
            }

            if (characteristic.uuid != HEART_RATE_MEASUREMENT_UUID) return
            val bpm = parseHeartRate(characteristic.value) ?: return
            parseRrIntervals(characteristic.value)
                .takeIf { it.isNotEmpty() }
                ?.let(onRrIntervals)
            if (bpm > 0) {
                if (LOG_HEART_RATE_SAMPLES) {
                    Log.d(
                        TAG,
                        "WHOOP heart-rate notification: address=${gattAddressOrUnknown(gatt)}, bpm=$bpm"
                    )
                }
                flowEmitter?.onNext(bpm)
                onStateChange(
                    ExternalHeartRateConnectionState.Streaming(
                        source = HeartRateSource.WHOOP_BLE,
                        message = context.getString(R.string.wear_hr_streaming_whoop),
                        deviceLabel = gattLabel(gatt)
                    )
                )
            }
        }
    }
}
