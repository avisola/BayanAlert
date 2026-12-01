package com.example.myapplication.core

import android.content.Context
import android.os.Build
import android.provider.Settings
import android.util.Log

/**
 * Core business logic manager for BayanAlert resident client.
 * Handles alert state, latency evaluation, acknowledgement dispatch,
 * token management, phone-number registration, and status polling.
 */
class AlertManager private constructor(context: Context) {

    companion object {
        private const val TAG = "AlertManager"
        private const val PREFS_NAME = "BayanAlertPrefs"
        private const val KEY_SERVER_URL = "server_url"
        private const val KEY_FCM_TOKEN = "fcm_token"
        private const val KEY_LAST_ALERT_ID = "last_alert_id"
        private const val KEY_PHONE_NUMBER = "phone_number"
        private const val KEY_DEVICE_ID = "device_id"
        private const val DEFAULT_SERVER_URL = "http://10.0.2.2:5000"

        @Volatile
        private var instance: AlertManager? = null

        fun getInstance(context: Context): AlertManager {
            return instance ?: synchronized(this) {
                instance ?: AlertManager(context.applicationContext).also { instance = it }
            }
        }
    }

    private val appContext = context.applicationContext
    private val prefs = appContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
    private val apiClient = AlertApiClient(getServerUrl())

    private val alertListeners = mutableListOf<(AlertPayload) -> Unit>()
    private var currentActiveAlert: AlertPayload? = null

    init {
        apiClient.setBaseUrl(getServerUrl())
    }

    // -----------------------------------------------------------------------
    // Server URL
    // -----------------------------------------------------------------------

    fun getServerUrl(): String {
        return prefs.getString(KEY_SERVER_URL, DEFAULT_SERVER_URL) ?: DEFAULT_SERVER_URL
    }

    fun setServerUrl(url: String) {
        val sanitized = url.trim().removeSuffix("/")
        prefs.edit().putString(KEY_SERVER_URL, sanitized).apply()
        apiClient.setBaseUrl(sanitized)
    }

    // -----------------------------------------------------------------------
    // Device ID  — unique per physical device (persisted on first run)
    // -----------------------------------------------------------------------

    /**
     * Returns a device-unique ID.
     * Uses Android SSAID (Settings.Secure.ANDROID_ID) prefixed with manufacturer
     * so the backend can distinguish multiple resident phones.
     * Falls back to a random UUID if SSAID is unavailable.
     */
    @Suppress("HardwareIds")
    fun getDeviceId(): String {
        var id = prefs.getString(KEY_DEVICE_ID, null)
        if (id == null) {
            val ssaid = Settings.Secure.getString(
                appContext.contentResolver,
                Settings.Secure.ANDROID_ID
            ) ?: java.util.UUID.randomUUID().toString().take(12)

            val mfg = Build.MANUFACTURER.lowercase()
                .replace(" ", "_")
                .take(10)
            id = "${mfg}_$ssaid"

            prefs.edit().putString(KEY_DEVICE_ID, id).apply()
            Log.i(TAG, "Generated device ID: $id")
        }
        return id
    }

    // -----------------------------------------------------------------------
    // FCM token
    // -----------------------------------------------------------------------

    fun getStoredToken(): String? {
        return prefs.getString(KEY_FCM_TOKEN, null)
    }

    fun saveToken(token: String) {
        prefs.edit().putString(KEY_FCM_TOKEN, token).apply()
    }

    // -----------------------------------------------------------------------
    // Phone number  (for SMS fallback)
    // -----------------------------------------------------------------------

    fun getStoredPhoneNumber(): String? {
        return prefs.getString(KEY_PHONE_NUMBER, null)
    }

    fun savePhoneNumber(number: String) {
        prefs.edit().putString(KEY_PHONE_NUMBER, number.trim()).apply()
    }

    // -----------------------------------------------------------------------
    // Alert listeners
    // -----------------------------------------------------------------------

    fun getCurrentAlert(): AlertPayload? = currentActiveAlert

    fun addAlertListener(listener: (AlertPayload) -> Unit) {
        synchronized(alertListeners) {
            alertListeners.add(listener)
        }
    }

    fun removeAlertListener(listener: (AlertPayload) -> Unit) {
        synchronized(alertListeners) {
            alertListeners.remove(listener)
        }
    }

    // -----------------------------------------------------------------------
    // Incoming alert processing
    // -----------------------------------------------------------------------

    /**
     * Processes an incoming FCM data map into an AlertPayload.
     * Evaluates flood thresholds and notifies listeners.
     */
    fun processIncomingData(data: Map<String, String>): AlertPayload {
        val alertId = data["alert_id"] ?: "alert_${System.currentTimeMillis()}"
        val waterLevel = data["level"]?.toDoubleOrNull() ?: 0.0
        val levelCode = data["alert_level"] ?: data["status"]
        val floodLevel = if (levelCode != null) FloodLevel.fromCode(levelCode)
                         else FloodLevel.fromWaterLevel(waterLevel)
        val title = data["title"] ?: "BayanAlert: ${floodLevel.title}"
        val message = data["message"] ?: floodLevel.defaultAdvice
        val serverTimestamp = data["timestamp"]?.toLongOrNull() ?: System.currentTimeMillis()

        val alert = AlertPayload(
            alertId = alertId,
            floodLevel = floodLevel,
            waterLevelMeters = waterLevel,
            title = title,
            message = message,
            serverTimestamp = serverTimestamp
        )

        currentActiveAlert = alert
        prefs.edit().putString(KEY_LAST_ALERT_ID, alertId).apply()

        Log.i(TAG, "Alert: ${alert.floodLevel.code} (${alert.waterLevelMeters}m) latency=${alert.deliveryLatencyMs}ms")

        synchronized(alertListeners) {
            alertListeners.forEach { listener ->
                try {
                    listener(alert)
                } catch (e: Exception) {
                    Log.e(TAG, "Error in alert listener: ${e.message}")
                }
            }
        }

        return alert
    }

    // -----------------------------------------------------------------------
    // Acknowledgement
    // -----------------------------------------------------------------------

    /**
     * Dispatches ACK to the server. Stops the 15-second SMS countdown.
     */
    fun acknowledgeAlert(
        alertId: String = currentActiveAlert?.alertId ?: "manual_${System.currentTimeMillis()}",
        onResult: (AcknowledgementResult) -> Unit
    ) {
        val deviceId = getDeviceId()
        val payload = AcknowledgementPayload(
            alertId = alertId,
            deviceId = deviceId,
            status = "ACKNOWLEDGED_SAFE"
        )

        apiClient.sendAcknowledgement(payload) { success, msg ->
            val result = AcknowledgementResult(
                alertId = alertId,
                isSuccess = success,
                isOfflineLogged = !success,
                message = if (success) "Acknowledged: $msg" else "Offline ACK recorded: $msg"
            )
            onResult(result)
        }
    }

    // -----------------------------------------------------------------------
    // Token + phone registration
    // -----------------------------------------------------------------------

    /**
     * Registers the FCM token and optional phone number to the backend.
     * Uses the device-unique ID so each physical phone gets its own DB row.
     */
    fun registerDeviceToken(
        token: String,
        phoneNumber: String? = getStoredPhoneNumber(),
        onResult: (Boolean, String) -> Unit
    ) {
        saveToken(token)
        val registration = DeviceRegistration(
            token = token,
            deviceId = getDeviceId(),
            deviceModel = "${Build.MANUFACTURER} ${Build.MODEL}",
            phoneNumber = phoneNumber
        )
        apiClient.registerToken(registration, onResult)
    }

    // -----------------------------------------------------------------------
    // Server polling
    // -----------------------------------------------------------------------

    /**
     * Fetches the current server status.
     * Used by the periodic polling timer in MainActivity to:
     *   - Catch FCM pushes that failed delivery while the phone was offline
     *   - Drive the live ACK countdown display
     *   - Update the sensor node label
     */
    fun fetchServerStatus(onResult: (ServerStatus?) -> Unit) {
        apiClient.fetchStatus(onResult)
    }

    fun pingServer(onResult: (Boolean, String) -> Unit) {
        apiClient.pingServer(onResult)
    }
}
