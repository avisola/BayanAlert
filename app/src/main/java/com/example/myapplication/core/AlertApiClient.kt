package com.example.myapplication.core

import android.util.Log
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

/**
 * Handles all network transmissions between the resident Android app and the alert server.
 *
 * Authentication
 * --------------
 * The backend requires X-API-Key on sensor-facing endpoints (/api/ack).
 * The key must match BAYAN_SENSOR_API_KEY in the server's config.py.
 * Change SENSOR_API_KEY here if you rotate the server key.
 */
class AlertApiClient(
    private var baseUrl: String = "http://10.0.2.2:5000"
) {

    companion object {
        private const val TAG = "AlertApiClient"
        private const val TIMEOUT_MS = 5000

        /**
         * Must match BAYAN_SENSOR_API_KEY in server/config.py.
         * Default value: "bayan-sensor-key-2026"
         */
        const val SENSOR_API_KEY = "bayan-sensor-key-2026"
    }

    fun setBaseUrl(url: String) {
        baseUrl = url.trim().removeSuffix("/")
    }

    fun getBaseUrl(): String = baseUrl

    // -----------------------------------------------------------------------
    // ACK  — requires X-API-Key (SENSOR key)
    // -----------------------------------------------------------------------

    /**
     * Sends resident acknowledgement (ACK) to the backend.
     * Prevents the 15-second SMS fallback countdown from firing.
     *
     * Requires X-API-Key header — fixed in this version.
     */
    fun sendAcknowledgement(
        payload: AcknowledgementPayload,
        onComplete: (Boolean, String) -> Unit
    ) {
        thread {
            try {
                val url = URL("$baseUrl/api/ack")
                val conn = (url.openConnection() as HttpURLConnection).apply {
                    requestMethod = "POST"
                    setRequestProperty("Content-Type", "application/json")
                    setRequestProperty("X-API-Key", SENSOR_API_KEY)   // ← auth header
                    connectTimeout = TIMEOUT_MS
                    readTimeout = TIMEOUT_MS
                    doOutput = true
                }

                val body = JSONObject().apply {
                    put("alert_id",  payload.alertId)
                    put("device_id", payload.deviceId)
                    put("status",    payload.status)
                    put("timestamp", payload.timestamp)
                }

                OutputStreamWriter(conn.outputStream).use { writer ->
                    writer.write(body.toString())
                    writer.flush()
                }

                val responseCode = conn.responseCode
                conn.disconnect()

                if (responseCode in 200..299) {
                    Log.i(TAG, "ACK confirmed by server for alert ${payload.alertId}")
                    onComplete(true, "ACK confirmed by server (HTTP $responseCode)")
                } else {
                    Log.w(TAG, "Server responded HTTP $responseCode to ACK")
                    onComplete(false, "Server error (HTTP $responseCode)")
                }
            } catch (e: Exception) {
                Log.e(TAG, "ACK network error: ${e.message}")
                onComplete(false, "Network error: ${e.localizedMessage ?: "Server unreachable"}")
            }
        }
    }

    // -----------------------------------------------------------------------
    // Token registration  — public, no auth required
    // -----------------------------------------------------------------------

    /**
     * Registers or refreshes the resident's FCM token with the alert server.
     * Now also sends phone_number so the backend can reach residents via SMS
     * fallback when FCM cannot deliver (data off / app killed).
     */
    fun registerToken(
        registration: DeviceRegistration,
        onComplete: (Boolean, String) -> Unit
    ) {
        thread {
            try {
                val url = URL("$baseUrl/api/register_token")
                val conn = (url.openConnection() as HttpURLConnection).apply {
                    requestMethod = "POST"
                    setRequestProperty("Content-Type", "application/json")
                    connectTimeout = TIMEOUT_MS
                    readTimeout = TIMEOUT_MS
                    doOutput = true
                }

                val body = JSONObject().apply {
                    put("token",        registration.token)
                    put("device_id",    registration.deviceId)
                    put("device_model", registration.deviceModel)
                    put("timestamp",    registration.timestamp)
                    // phone_number is optional — omit key entirely if null so the
                    // server doesn't overwrite an existing stored number with blank
                    registration.phoneNumber
                        ?.takeIf { it.isNotBlank() }
                        ?.let { put("phone_number", it) }
                    registration.fullName
                        ?.takeIf { it.isNotBlank() }
                        ?.let { put("full_name", it) }
                    registration.barangay
                        ?.takeIf { it.isNotBlank() }
                        ?.let { put("barangay", it) }
                }

                OutputStreamWriter(conn.outputStream).use { writer ->
                    writer.write(body.toString())
                    writer.flush()
                }

                val responseCode = conn.responseCode
                conn.disconnect()

                if (responseCode in 200..299) {
                    onComplete(true, "Token registered (HTTP $responseCode)")
                } else {
                    onComplete(false, "Registration error (HTTP $responseCode)")
                }
            } catch (e: Exception) {
                onComplete(false, "Offline / unverified (${e.localizedMessage})")
            }
        }
    }

    // -----------------------------------------------------------------------
    // Status polling  — public, no auth required
    // -----------------------------------------------------------------------

    /**
     * Fetches the current server status snapshot from GET /api/status.
     * Used for periodic polling so the app can:
     *   - Catch FCM pushes that were missed while the device was offline
     *   - Display the live ACK countdown (timer_remaining from the server)
     *   - Update the sensor node label (last_node_id)
     *
     * Calls onComplete on the calling thread (wrap in mainHandler.post for UI).
     */
    fun fetchStatus(onComplete: (ServerStatus?) -> Unit) {
        thread {
            try {
                val url = URL("$baseUrl/api/status")
                val conn = (url.openConnection() as HttpURLConnection).apply {
                    requestMethod = "GET"
                    connectTimeout = 3000
                    readTimeout = 3000
                }

                if (conn.responseCode != 200) {
                    conn.disconnect()
                    onComplete(null)
                    return@thread
                }

                val text = BufferedReader(InputStreamReader(conn.inputStream)).use { it.readText() }
                conn.disconnect()

                val json = JSONObject(text)
                val alertJson = json.optJSONObject("active_alert")

                val activeAlert: ActiveAlertStatus? = alertJson?.let {
                    ActiveAlertStatus(
                        alertId          = it.optString("alert_id"),
                        status           = it.optString("status"),
                        level            = it.optDouble("level", 0.0),
                        message          = it.optString("message"),
                        triggeredAt      = it.optString("triggered_at"),
                        acknowledged     = it.optBoolean("acknowledged", false),
                        ackTime          = it.optString("ack_time").takeIf { s -> s.isNotEmpty() },
                        smsFallbackFired = it.optBoolean("sms_fallback_fired", false),
                        timerRemaining   = it.optInt("timer_remaining", 0)
                    )
                }

                val historyList = mutableListOf<AlertHistoryItem>()
                val historyArr = json.optJSONArray("history")
                if (historyArr != null) {
                    for (i in (historyArr.length() - 1) downTo 0) {
                        val item = historyArr.optJSONObject(i) ?: continue
                        val hStatus = item.optString("status", "NORMAL")
                        val hLevel = item.optDouble("level", 0.0)
                        val hTs = item.optString("timestamp", "")
                        val floodLvl = FloodLevel.fromCode(hStatus)
                        historyList.add(
                            AlertHistoryItem(
                                floodLevel = floodLvl,
                                waterLevelMeters = hLevel,
                                summary = AlertManager.formatHistorySummary(floodLvl, hLevel),
                                formattedTime = AlertManager.formatTimestampForDisplay(hTs),
                                rawTimestamp = hTs
                            )
                        )
                    }
                }

                val status = ServerStatus(
                    currentLevel       = json.optDouble("current_level", 0.0),
                    lastNodeId         = json.optString("last_node_id", "unknown"),
                    lastSensorUpdate   = json.optString("last_sensor_update").takeIf { it.isNotEmpty() },
                    currentStatus      = json.optString("current_status", "NORMAL"),
                    activeAlert        = activeAlert,
                    deviceCount        = json.optInt("device_count", 0),
                    smsFallbackCount   = json.optInt("sms_fallback_count", 0),
                    mqttConnected      = json.optBoolean("mqtt_connected", false),
                    history            = historyList
                )

                onComplete(status)

            } catch (e: Exception) {
                Log.w(TAG, "Status poll failed: ${e.message}")
                onComplete(null)
            }
        }
    }

    // -----------------------------------------------------------------------
    // Connectivity check
    // -----------------------------------------------------------------------

    /**
     * Tests connectivity to the backend alert service.
     * Returns the parsed ServerStatus so the UI can display server details.
     */
    fun pingServer(onComplete: (Boolean, String) -> Unit) {
        fetchStatus { status ->
            if (status != null) {
                onComplete(
                    true,
                    "Online | level=${status.currentLevel}m | " +
                    "status=${status.currentStatus} | " +
                    "devices=${status.deviceCount}"
                )
            } else {
                onComplete(false, "Server unreachable")
            }
        }
    }
}
