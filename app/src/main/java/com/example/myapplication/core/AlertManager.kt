package com.example.myapplication.core

import android.content.Context
import android.os.Build
import android.provider.Settings
import android.util.Log
import com.google.firebase.FirebaseApp
import com.google.firebase.messaging.FirebaseMessaging
import org.json.JSONArray
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Core business logic manager for BayanAlert resident client.
 * Handles alert state, latency evaluation, acknowledgement dispatch,
 * token management, resident profile, recent alert history, and status polling.
 */
class AlertManager private constructor(context: Context) {

    companion object {
        private const val TAG = "AlertManager"
        private const val PREFS_NAME = "BayanAlertPrefs"
        private const val KEY_SERVER_URL = "server_url"
        private const val KEY_FCM_TOKEN = "fcm_token"
        private const val KEY_LAST_ALERT_ID = "last_alert_id"
        private const val KEY_PHONE_NUMBER = "phone_number"
        private const val KEY_FULL_NAME = "full_name"
        private const val KEY_BARANGAY = "barangay"
        private const val KEY_SETUP_COMPLETED = "setup_completed"
        private const val KEY_RECENT_ALERTS = "recent_alerts_json"
        private const val KEY_DEVICE_ID = "device_id"
        private const val DEFAULT_SERVER_URL = "http://10.0.2.2:5000"
        private const val MAX_LOCAL_HISTORY = 20

        @Volatile
        private var instance: AlertManager? = null

        fun getInstance(context: Context): AlertManager {
            return instance ?: synchronized(this) {
                instance ?: AlertManager(context.applicationContext).also { instance = it }
            }
        }

        fun formatHistorySummary(floodLevel: FloodLevel, waterLevelMeters: Double): String {
            val formattedMeters = String.format(Locale.US, "%.1f", waterLevelMeters)
            return when (floodLevel) {
                FloodLevel.NORMAL -> "Level back to normal"
                FloodLevel.LEVEL_1 -> "Water at $formattedMeters m, rising"
                FloodLevel.LEVEL_2 -> "Water at $formattedMeters m, evacuate"
                FloodLevel.LEVEL_3 -> "Water at $formattedMeters m, critical"
            }
        }

        fun formatTimestampForDisplay(raw: String?): String {
            if (raw.isNullOrBlank()) {
                return SimpleDateFormat("MMM d · h:mm a", Locale.getDefault()).format(Date())
            }
            val inputFormats = listOf(
                SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.US),
                SimpleDateFormat("HH:mm:ss", Locale.US)
            )
            for (fmt in inputFormats) {
                try {
                    val parsed = fmt.parse(raw) ?: continue
                    val out = if (raw.length <= 8) {
                        val todayPrefix = SimpleDateFormat("MMM d", Locale.getDefault()).format(Date())
                        val timePart = SimpleDateFormat("h:mm a", Locale.getDefault()).format(parsed)
                        "$todayPrefix · $timePart"
                    } else {
                        SimpleDateFormat("MMM d · h:mm a", Locale.getDefault()).format(parsed)
                    }
                    return out
                } catch (_: Exception) {
                }
            }
            return raw
        }

        fun formatNodeLabel(rawNodeId: String?): String {
            if (rawNodeId.isNullOrBlank() || rawNodeId == "unknown") {
                return "Node: Pallocan West (Sensor Node 1)"
            }
            if (rawNodeId.equals("node1_pallocan_west", ignoreCase = true)) {
                return "Node: Pallocan West (Sensor Node 1)"
            }
            if (rawNodeId.equals("sim_node", ignoreCase = true)) {
                return "Node: Pallocan West (Simulated)"
            }
            val cleaned = rawNodeId.replace("_", " ").replaceFirstChar { it.uppercase() }
            return "Node: $cleaned"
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

    /**
     * Safely retrieves the FCM token only when Firebase is initialized
     * (prevents IllegalStateException when google-services.json is absent).
     */
    fun fetchFcmTokenIfAvailable(onResult: (String?) -> Unit) {
        try {
            if (FirebaseApp.getApps(appContext).isEmpty()) {
                Log.i(TAG, "Firebase not initialized (missing google-services.json); skipping FCM token.")
                onResult(null)
                return
            }
            FirebaseMessaging.getInstance().token.addOnCompleteListener { task ->
                if (task.isSuccessful) {
                    val token = task.result
                    saveToken(token)
                    onResult(token)
                } else {
                    Log.w(TAG, "Failed to retrieve FCM token", task.exception)
                    onResult(null)
                }
            }
        } catch (e: Exception) {
            Log.w(TAG, "FirebaseMessaging unavailable: ${e.message}")
            onResult(null)
        }
    }

    // -----------------------------------------------------------------------
    // Resident profile & setup state
    // -----------------------------------------------------------------------

    fun isSetupCompleted(): Boolean {
        return prefs.getBoolean(KEY_SETUP_COMPLETED, false)
    }

    fun setSetupCompleted(completed: Boolean) {
        prefs.edit().putBoolean(KEY_SETUP_COMPLETED, completed).apply()
    }

    fun getFullName(): String? {
        return prefs.getString(KEY_FULL_NAME, null)?.takeIf { it.isNotBlank() }
    }

    fun getBarangay(): String? {
        return prefs.getString(KEY_BARANGAY, null)?.takeIf { it.isNotBlank() }
    }

    fun saveResidentProfile(fullName: String, barangay: String, phoneNumber: String) {
        prefs.edit()
            .putString(KEY_FULL_NAME, fullName.trim())
            .putString(KEY_BARANGAY, barangay.trim())
            .putString(KEY_PHONE_NUMBER, phoneNumber.trim())
            .putBoolean(KEY_SETUP_COMPLETED, true)
            .apply()
    }

    fun getStoredPhoneNumber(): String? {
        return prefs.getString(KEY_PHONE_NUMBER, null)?.takeIf { it.isNotBlank() }
    }

    fun savePhoneNumber(number: String) {
        prefs.edit().putString(KEY_PHONE_NUMBER, number.trim()).apply()
    }

    /**
     * Returns a masked phone number such as "09•• ••• 4821" for emergency UI display.
     */
    fun getMaskedPhoneNumber(): String {
        val raw = getStoredPhoneNumber()?.replace("\\s+".toRegex(), "") ?: return "(no number saved)"
        if (raw.length <= 4) return "($raw)"
        val prefix = raw.take(2)
        val suffix = raw.takeLast(4)
        return "($prefix•• ••• $suffix)"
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
        recordRecentAlert(floodLevel, waterLevel)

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
    // Recent alerts cache
    // -----------------------------------------------------------------------

    fun recordRecentAlert(floodLevel: FloodLevel, waterLevelMeters: Double, timestampText: String? = null) {
        val timeDisplay = timestampText
            ?: SimpleDateFormat("MMM d · h:mm a", Locale.getDefault()).format(Date())
        val summary = formatHistorySummary(floodLevel, waterLevelMeters)

        val current = getRecentAlerts().toMutableList()
        val top = current.firstOrNull()
        if (top != null && top.floodLevel == floodLevel && top.summary == summary && top.formattedTime == timeDisplay) {
            return
        }

        current.add(
            0,
            AlertHistoryItem(
                floodLevel = floodLevel,
                waterLevelMeters = waterLevelMeters,
                summary = summary,
                formattedTime = timeDisplay
            )
        )
        val trimmed = current.take(MAX_LOCAL_HISTORY)
        val arr = JSONArray()
        trimmed.forEach { item ->
            arr.put(JSONObject().apply {
                put("code", item.floodLevel.code)
                put("level", item.waterLevelMeters)
                put("summary", item.summary)
                put("time", item.formattedTime)
            })
        }
        prefs.edit().putString(KEY_RECENT_ALERTS, arr.toString()).apply()
    }

    fun getRecentAlerts(): List<AlertHistoryItem> {
        val raw = prefs.getString(KEY_RECENT_ALERTS, null) ?: return emptyList()
        return try {
            val arr = JSONArray(raw)
            val list = mutableListOf<AlertHistoryItem>()
            for (i in 0 until arr.length()) {
                val obj = arr.optJSONObject(i) ?: continue
                val lvl = FloodLevel.fromCode(obj.optString("code"))
                val meters = obj.optDouble("level", 0.0)
                list.add(
                    AlertHistoryItem(
                        floodLevel = lvl,
                        waterLevelMeters = meters,
                        summary = obj.optString("summary", formatHistorySummary(lvl, meters)),
                        formattedTime = obj.optString("time", "")
                    )
                )
            }
            list
        } catch (_: Exception) {
            emptyList()
        }
    }

    // -----------------------------------------------------------------------
    // Acknowledgement
    // -----------------------------------------------------------------------

    /**
     * Dispatches ACK to the server. Stops the 15-second SMS countdown.
     */
    fun acknowledgeAlert(
        alertId: String = currentActiveAlert?.alertId ?: "manual_${System.currentTimeMillis()}",
        ackStatus: String = "ACKNOWLEDGED_SAFE",
        onResult: (AcknowledgementResult) -> Unit
    ) {
        val deviceId = getDeviceId()
        val payload = AcknowledgementPayload(
            alertId = alertId,
            deviceId = deviceId,
            status = ackStatus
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
     * Registers the FCM token and resident metadata to the backend.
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
            phoneNumber = phoneNumber,
            fullName = getFullName(),
            barangay = getBarangay()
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
