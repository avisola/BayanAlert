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
 * Handles network transmissions between the Android Resident App and the Alert Service.
 */
class AlertApiClient(
    private var baseUrl: String = "http://10.0.2.2:5000"
) {

    companion object {
        private const val TAG = "AlertApiClient"
        private const val TIMEOUT_MS = 5000
    }

    fun setBaseUrl(url: String) {
        baseUrl = url.trim().removeSuffix("/")
    }

    fun getBaseUrl(): String = baseUrl

    /**
     * Sends resident acknowledgement (ACK) to the backend.
     * Prevents the 15-second SMS fallback countdown on the alert server.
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
                    connectTimeout = TIMEOUT_MS
                    readTimeout = TIMEOUT_MS
                    doOutput = true
                }

                val body = JSONObject().apply {
                    put("alert_id", payload.alertId)
                    put("device_id", payload.deviceId)
                    put("status", payload.status)
                    put("timestamp", payload.timestamp)
                }

                OutputStreamWriter(conn.outputStream).use { writer ->
                    writer.write(body.toString())
                    writer.flush()
                }

                val responseCode = conn.responseCode
                conn.disconnect()

                if (responseCode in 200..299) {
                    Log.i(TAG, "ACK successfully confirmed by server for alert ${payload.alertId}")
                    onComplete(true, "ACK confirmed by server (HTTP $responseCode)")
                } else {
                    Log.w(TAG, "Server responded with HTTP $responseCode to ACK")
                    onComplete(false, "Server error (HTTP $responseCode)")
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed to reach alert server for ACK: ${e.message}")
                onComplete(false, "Network error: ${e.localizedMessage ?: "Server unreachable"}")
            }
        }
    }

    /**
     * Registers or updates the resident's FCM token with the alert server.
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
                    put("token", registration.token)
                    put("device_id", registration.deviceId)
                    put("device_model", registration.deviceModel)
                    put("timestamp", registration.timestamp)
                }

                OutputStreamWriter(conn.outputStream).use { writer ->
                    writer.write(body.toString())
                    writer.flush()
                }

                val responseCode = conn.responseCode
                conn.disconnect()

                if (responseCode in 200..299) {
                    onComplete(true, "Token registered on server (HTTP $responseCode)")
                } else {
                    onComplete(false, "Registration error (HTTP $responseCode)")
                }
            } catch (e: Exception) {
                onComplete(false, "Offline / unverified (${e.localizedMessage})")
            }
        }
    }

    /**
     * Tests connectivity to the backend alert service.
     */
    fun pingServer(onComplete: (Boolean, String) -> Unit) {
        thread {
            try {
                val url = URL("$baseUrl/api/status")
                val conn = (url.openConnection() as HttpURLConnection).apply {
                    requestMethod = "GET"
                    connectTimeout = 3000
                    readTimeout = 3000
                }

                val responseCode = conn.responseCode
                if (responseCode == 200) {
                    val text = BufferedReader(InputStreamReader(conn.inputStream)).use { it.readText() }
                    conn.disconnect()
                    onComplete(true, "Server online: $text")
                } else {
                    conn.disconnect()
                    onComplete(false, "HTTP $responseCode")
                }
            } catch (e: Exception) {
                onComplete(false, e.localizedMessage ?: "Connection failed")
            }
        }
    }
}
