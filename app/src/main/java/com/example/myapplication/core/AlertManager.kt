package com.example.myapplication.core

import android.content.Context
import android.os.Build
import android.util.Log

/**
 * Core business logic manager for BayanAlert resident client.
 * Handles alert state, latency evaluation, acknowledgement dispatch, and token management.
 */
class AlertManager private constructor(context: Context) {

    companion object {
        private const val TAG = "AlertManager"
        private const val PREFS_NAME = "BayanAlertPrefs"
        private const val KEY_SERVER_URL = "server_url"
        private const val KEY_FCM_TOKEN = "fcm_token"
        private const val KEY_LAST_ALERT_ID = "last_alert_id"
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

    fun getServerUrl(): String {
        return prefs.getString(KEY_SERVER_URL, DEFAULT_SERVER_URL) ?: DEFAULT_SERVER_URL
    }

    fun setServerUrl(url: String) {
        val sanitized = url.trim().removeSuffix("/")
        prefs.edit().putString(KEY_SERVER_URL, sanitized).apply()
        apiClient.setBaseUrl(sanitized)
    }

    fun getStoredToken(): String? {
        return prefs.getString(KEY_FCM_TOKEN, null)
    }

    fun saveToken(token: String) {
        prefs.edit().putString(KEY_FCM_TOKEN, token).apply()
    }

    fun getCurrentAlert(): AlertPayload? = currentActiveAlert

    /**
     * Subscribes a listener for incoming alerts.
     */
    fun addAlertListener(listener: (AlertPayload) -> Unit) {
        synchronized(alertListeners) {
            alertListeners.add(listener)
        }
    }

    /**
     * Unsubscribes a listener.
     */
    fun removeAlertListener(listener: (AlertPayload) -> Unit) {
        synchronized(alertListeners) {
            alertListeners.remove(listener)
        }
    }

    /**
     * Processes an incoming FCM data map into an AlertPayload.
     * Evaluates flood thresholds and notifies listeners.
     */
    fun processIncomingData(data: Map<String, String>): AlertPayload {
        val alertId = data["alert_id"] ?: "alert_${System.currentTimeMillis()}"
        val waterLevel = data["level"]?.toDoubleOrNull() ?: 0.0
        val levelCode = data["alert_level"] ?: data["status"]
        val floodLevel = if (levelCode != null) FloodLevel.fromCode(levelCode) else FloodLevel.fromWaterLevel(waterLevel)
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

        Log.i(TAG, "New alert processed: ${alert.floodLevel.code} (${alert.waterLevelMeters}m). Latency: ${alert.deliveryLatencyMs}ms")

        // Notify active UI listeners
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

    /**
     * Dispatches acknowledgement to the server for an active alert.
     * This stops the server's 15-second SMS fallback countdown timer.
     */
    fun acknowledgeAlert(
        alertId: String = currentActiveAlert?.alertId ?: "manual_${System.currentTimeMillis()}",
        onResult: (AcknowledgementResult) -> Unit
    ) {
        val deviceId = "resident_android_1"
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

    /**
     * Registers current device token to alert service.
     */
    fun registerDeviceToken(
        token: String,
        onResult: (Boolean, String) -> Unit
    ) {
        saveToken(token)
        val registration = DeviceRegistration(
            token = token,
            deviceId = "resident_android_1",
            deviceModel = "${Build.MANUFACTURER} ${Build.MODEL}"
        )
        apiClient.registerToken(registration, onResult)
    }

    fun pingServer(onResult: (Boolean, String) -> Unit) {
        apiClient.pingServer(onResult)
    }
}
